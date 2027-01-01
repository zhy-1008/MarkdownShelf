from PySide6.QtCore import QEvent, QObject, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QShortcut

from _markdownshelf_core import SearchQuery, SortSpec

from ..i18n import error_text
from ..jobs import JobState, QueueFull
from ..jobs.search import query_index
from ..models.shelf import ShelfModel
from ..ui.components.base import Button
from ..ui.pages.search import SearchPage


# 每窗口持有一个搜索上下文，查询工作只捕获核心会话和不可变请求。
class SearchController(QObject):
    # 同库的书架、队列和页面栈。
    shelf: object
    # 只在本次开库期间有效的核心会话。
    session: object
    # 共享顶栏中的搜索框。
    edit: object
    # 搜索标签入口。
    tab: Button
    # 独立结果模型。
    model: ShelfModel
    # 搜索条件和命中展示。
    page: SearchPage
    # 可撤销的单次输入防抖。
    timer: QTimer
    # 当前查询代次。
    generation: int
    # 正在执行或排队的读票据。
    ticket: object
    # 最新读请求对应的序号。
    ticket_generation: int
    # 仅用于核对本次追加，不跨查询使用。
    cursor: object
    # 首次搜索前的书架位置，不含用户搜索词。
    source: dict | None
    # 上次输入是否包含关键词，用于区别空页浏览和删除查询。
    typed: bool
    # 已知提交的最新内容版本。
    epoch: int
    # 需要在查询结束时保留的用户提示。
    warning: str

    # 切页、关闭与每次输入都立即撤销旧意图。
    def __init__(self, shelf, session, themes):
        super().__init__(shelf)
        self.shelf, self.session, self.edit = shelf, session, shelf.page.search
        self.generation, self.epoch, self.typed = 0, -1, False
        self.ticket, self.source, self.warning = None, None, ""
        self.model = ShelfModel(self)
        self.page = page = SearchPage(self.model, themes)
        self.tab = Button(self.tr("全局搜索"), "normal", "search")
        shelf.page.tabs.layout().insertWidget(1, self.tab)
        self.tab.hide()
        shelf.page.pages.addWidget(page)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.request)
        self.tab.clicked.connect(self.show)
        self.edit.installEventFilter(self)
        self.edit.textChanged.connect(self.input)
        self.edit.returnPressed.connect(self.request)
        QShortcut("Ctrl+Shift+F", shelf.page, activated=self.show)
        page.changed.connect(self.request)
        page.clear.clicked.connect(self.clear)
        page.more.clicked.connect(lambda: self.request(self.model.cursor))
        page.results.activated.connect(self.open)
        shelf.taxonomy_changed.connect(self.populate)
        shelf.page.pages.currentChanged.connect(self.switched)
        shelf.window.closing.connect(self.cancel)
        shelf.window.jobs.updated.connect(self.update)

    # 鼠标进入搜索时保留原生光标定位，普通 Tab 焦点不改变当前文档。
    def eventFilter(self, obj, event):
        if obj == self.edit and event.type() == QEvent.Type.MouseButtonPress and not self.active():
            self.show()
        return False

    # 只有当前工作区和有效库会话能够交付。
    def active(self):
        return not self.shelf.closed and self.shelf.page.pages.currentWidget() == self.page

    # 切出结果页保留筛选条件，但停止所有后台查询。
    def switched(self, index):
        if not self.active():
            self.cancel()

    # 进入空页允许按关系浏览，返回结果时重新检查版本。
    def show(self):
        if not self.active():
            if not self.shelf.workspace.leave():
                return
            self.shelf.workspace.invalidate()
            shell = self.shelf.page
            if self.source is None or shell.pages.currentWidget() == shell.inner:
                self.source = self.shelf.snapshot()
            self.tab.show()
            shell.pages.setCurrentWidget(self.page)
            shell.nav.select(None)
            shell.nav.manage_button.setChecked(False)
            shell.switches[1].setEnabled(False)
            self.shelf.count.hide()
            self.request()
        self.edit.setFocus()
        self.edit.selectAll()

    # 删除和合并同时修订隐藏的搜索页以及待返回的书架范围。
    def remap(self, removed, target):
        keys = self.page.keys()
        if removed in keys:
            if not target:
                self.warning = self.tr("已移除失效的标签筛选。")
            for action in self.page.tags.menu().actions():
                if action.data() == target:
                    action.setChecked(True)
        if self.source:
            scope = self.shelf.decode(self.source)
            scope = scope.with_tags(target if k == removed else k for k in scope.tags if k != removed or target)
            self.source.update(scope=scope.kind, uuid=scope.uuid, filters=scope.filters)

    # 填回分类与标签时阻断写回，只发送一次完整的新请求。
    def populate(self):
        page = self.page
        current, keys = page.category.currentData(), page.keys()
        with QSignalBlocker(page.category):
            page.category.clear()
            page.category.addItem(self.tr("全部分类"), None)
            page.category.addItem(self.tr("未分类"), "uncategorized")
            paths = {}
            for item in self.shelf.categories.values():
                paths[item.uuid] = paths.get(item.parent_uuid, "") + item.name + " / "
                page.category.addItem(paths[item.uuid][:-3], item.uuid)
            page.category.setCurrentIndex(max(0, page.category.findData(current)))
        popup = page.tags.menu()
        popup.clear()
        for tag in self.shelf.tags.values():
            action = popup.addAction(tag.name.replace("&", "&&"))
            action.setData(tag.uuid)
            action.setCheckable(True)
            action.setChecked(tag.uuid in keys)
            action.triggered.connect(page.changed)
        if self.active():
            self.request()

    # 明确清空或由非空删到空白时退出，原先空白页上的过滤不会触发此路径。
    def clear(self):
        self.cancel()
        self.tab.hide()
        self.page.results.setEnabled(False)
        self.model.clear()
        self.typed, self.warning = False, ""
        with QSignalBlocker(self.edit), QSignalBlocker(self.page.category), QSignalBlocker(self.page.order):
            self.edit.clear()
            self.page.category.setCurrentIndex(0)
            self.page.order.setCurrentIndex(0)
        for action in self.page.tags.menu().actions():
            action.setChecked(False)
        state, self.source = self.source, None
        if state:
            self.shelf.restore(state)
            self.shelf.page.view.setFocus()

    # 首先使上一请求失效，即使取消通知同步送达也不会碰到新条件。
    def cancel(self):
        self.timer.stop()
        self.generation += 1
        ticket, self.ticket = self.ticket, None
        if ticket:
            self.shelf.window.jobs.cancel(ticket)

    # 只有键入使用防抖，筛选、排序和回车均直接查询。
    def input(self, value):
        if self.typed and not value.strip():
            self.clear()
            return
        self.typed = bool(value.strip())
        if not self.active():
            self.show()
            self.edit.deselect()
        self.cancel()
        self.page.results.setEnabled(False)
        self.page.more.hide()
        self.page.notice.setText(self.tr("等待搜索…"))
        self.timer.start()

    # 快照包含排序、游标和筛选，不从工作线程引用 Qt 控件。
    def request(self, cursor=None):
        if not self.active():
            return
        self.cancel()
        page = self.page
        category, keys, sort = page.category.currentData(), page.keys(), page.order.currentData()
        scope = "category" if category else "all"
        if category == "uncategorized":
            scope, category = category, None
        page.tags.setText(self.tr("已选 {} 个标签").format(len(keys)) if keys else self.tr("全部标签"))
        page.tags.setToolTip("、".join(self.shelf.tags[k].name for k in keys if k in self.shelf.tags))
        page.order.setItemText(0, self.tr("相关度") if self.typed else self.tr("默认排序"))
        query = SearchQuery(self.edit.text(), scope, category, keys, SortSpec(*sort) if sort else None, 30, cursor)
        page.results.setEnabled(False)
        page.more.hide()
        page.notice.setText(self.tr("正在搜索…"))
        try:
            self.ticket = self.shelf.window.jobs.submit(self.shelf.library, self.tr("全局搜索"),
                                                        query_index(self.session, query))
        except QueueFull:
            page.notice.setText(self.tr("队列繁忙，请按回车重试。"))
            return
        self.ticket_generation = self.generation
        self.cursor = cursor

    # 活跃槽发布和其他写命令使旧快照过期，失败不自动扩大条件。
    def update(self, update):
        if self.shelf.closed or update.ticket.library_uuid != self.shelf.library:
            return
        if update.ticket != self.ticket:
            if update.state == JobState.COMPLETED and (update.ticket.write or hasattr(update.value, "active_slot")):
                self.epoch = max(self.epoch, getattr(update.value, "content_epoch", -1))
                if self.active() and not self.timer.isActive():
                    self.request()
            return
        if not self.active() or self.ticket_generation != self.generation:
            return
        if update.state not in (JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED):
            return
        page = self.page
        self.ticket = None
        if update.state != JobState.COMPLETED:
            error = update.error
            if error and error.message_key == "search.stale_cursor":
                self.request()
                return
            if error and error.message_key == "search.index_required":
                page.notice.setText(self.tr("正在等待搜索索引，索引就绪后将重新搜索。"))
            else:
                page.notice.setText(error_text(error.code) if error else self.tr("搜索已取消，按回车重试。"))
            return
        result = update.value
        if (result.content_epoch < max(self.epoch, self.shelf.epoch, self.shelf.model.epoch, self.model.epoch)
                or not self.model.publish(result, self.cursor)):
            self.request()
            return
        page.results.setEnabled(True)
        page.more.setVisible(bool(result.cursor))
        if not self.cursor:
            page.results.scrollToTop()
        message = self.tr("找到 {} 篇文档").format(str(len(self.model.items)) + ("+" if result.cursor else ""))
        page.notice.setText(self.warning + (message if self.model.items else self.tr("没有匹配的文档")))
        self.warning = ""

    # 激活时重新按 UUID 取活跃文档，失效目标只提示和刷新。
    def open(self, index):
        if not self.active() or not index.isValid() or not self.page.results.isEnabled():
            return
        number = self.generation

        # 迟到的打开失败不覆盖下一次搜索提示。
        def missing(error):
            if number == self.generation and self.active():
                self.warning = self.tr("目标文档已失效，已刷新结果。") if error and error.code == "NotFound" else self.tr("无法打开文档。")
                self.request()

        self.shelf.open_document(index.data(Qt.ItemDataRole.UserRole).uuid, failed=missing)
