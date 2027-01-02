import json
from uuid import UUID

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import QComboBox

from _markdownshelf_core import (
    Asset, Document, LibraryError, LibrarySettings, ListQuery, SortSpec, TagListQuery, Taxonomy,
)

from ..app.config import configuration
from ..i18n import error_text
from ..jobs import JobState, QueueFull
from ..models.shelf import Scope, ShelfModel
from ..ui.components.tag_picker import TagPicker
from ..ui.components.base import Dialog, field, label, menu
from ..ui.pages.shelf import Shelf
from ..ui.components.forms import ask_name, confirm
from .tags import TagController
from .search import SearchController
from .workspace import Workspace
from .settings import Settings
from .transfer import Transfers
from ..ui.theme.tokens import METRICS as M


# 只在工作线程读取导航值，标签按核心的版本游标取全，避免下拉框遗漏后续目标。
def taxonomy_rows(service):
    tags, cursor = [], None
    while True:
        page = service.list_tags(TagListQuery(200, cursor))
        tags.extend(page.items)
        cursor = page.cursor
        if cursor is None:
            return service.list_categories(), tags, page.content_epoch


# 窗口独占书架控制器，所有异步回调在主线程按票据和查询代次交付。
class ShelfController(QObject):
    # 导航数据提交后供管理页刷新。
    taxonomy_changed = Signal()
    # 窗口持有调度器和页面。
    window: object
    # 当前工作区。
    page: Shelf
    # 本库文档摘要和阅读服务。
    docs: Document
    # 分类和标签服务。
    taxonomy: Taxonomy
    # 设置页控制器，视图按首次打开创建。
    preferences: Settings
    # 初始或已明确保存的侧栏字段，避免关闭时覆盖别的窗口的新偏好。
    initial_sides: dict
    # 库级偏好服务。
    settings: LibrarySettings
    # 会话的不变身份。
    library: UUID
    # 全局配置文件，可为空。
    config: object
    # 统一结果模型。
    model: ShelfModel
    # 当前已经请求的范围。
    scope: Scope
    # 上一次已发布的范围，失败或取消时恢复。
    displayed: Scope
    # 递增的文档请求序号。
    generation: int
    # 递增的导航请求序号。
    nav_generation: int
    # 最新文档请求票据。
    reading: object
    # 仍待交付的主线程成功和失败处理。
    pending: dict
    # 虚拟范围临时排序，只在当前实例生效。
    temporary: dict
    # 供前进后退使用的范围。
    history: list
    # 进入独立标签结果前的浏览位置，按点击顺序返回。
    sources: list
    # 请求全选时冻结范围与内容版本，不能自动扩大到新版本。
    selecting: tuple | None
    # 最近一次写入的反馈，在书架刷新后显示。
    feedback: str
    # 当前历史位置。
    position: int
    # 已确认的分类行。
    categories: dict
    # 已确认的全部标签行。
    tags: dict
    # 最后接受的导航数据版本。
    epoch: int
    # 首次书架查询前恢复的范围和锚点。
    initial: dict
    # 两栏最后可见宽度，单位为逻辑像素。
    widths: list
    # 关闭后忽略任何结果。
    closed: bool
    # 标签管理页和写入命令由专用控制器持有。
    tag_manager: TagController
    # 独立搜索请求、筛选及来源位置。
    search: SearchController
    # 当前库的编辑页签和已确认缓冲。
    workspace: Workspace
    # 底部显示文档数。
    count: object
    # 本库共享的图片服务，后台任务按编辑会话持有文件。
    assets: Asset
    # 本窗口的导入导出控制器。
    transfers: Transfers

    # 构造时绑定一份库会话，读完导航值再校正已失效的分类和标签。
    def __init__(self, window, session, themes, library_button):
        super().__init__(window)
        self.window, self.library, self.config = window, UUID(session.info.library_uuid), themes.file
        self.docs, self.taxonomy, self.settings = Document(session), Taxonomy(session), LibrarySettings(session)
        self.assets = Asset(session)
        self.model = ShelfModel(self)
        self.page = page = Shelf(self.model, library_button, themes)
        self.scope = self.displayed = Scope()
        self.generation = self.nav_generation = self.position = 0
        self.epoch = -1
        self.reading, self.closed = None, False
        self.selecting = None
        self.pending, self.temporary, self.categories, self.tags = {}, {}, {}, {}
        self.history, self.sources, self.feedback = [], [], ""
        page.history[0].setEnabled(False)
        page.history[1].setEnabled(False)
        window.setCentralWidget(page)
        self.count = label("", "muted")
        window.statusBar().addPermanentWidget(self.count)
        window.jobs.updated.connect(self._completed)
        window.closing.connect(self.close)
        page.nav.chosen.connect(self.choose_scope)
        page.view.tag_activated.connect(self.tag)
        page.details.tag_activated.connect(self.tag)
        page.details.edit_tags.connect(lambda item: self.edit_tags([item]))
        page.filter_requested.connect(self.filter_tags)
        page.nav.tree.command.connect(self.category)
        page.home.connect(self.home)
        page.history[0].clicked.connect(lambda: self.go(-1))
        page.history[1].clicked.connect(lambda: self.go(1))
        page.view.selectionModel().selectionChanged.connect(self.selection)
        page.view.verticalScrollBar().valueChanged.connect(self.more)
        page.view.cleared.connect(self.cancel_selection)
        page.multiple.clicked.connect(self.multi)
        page.commands["clear"].clicked.connect(page.view.reset_selection)
        page.commands["all"].clicked.connect(self.select_all)
        for command in ("move", "favorite", "tags", "export"):
            page.commands[command].clicked.connect(lambda _, key=command: self.batch(key))
        page.view.opened.connect(self.open_document)
        page.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        page.view.customContextMenuRequested.connect(self.document_menu)
        page.details.opened.connect(self.open_document)
        page.details.favorite.connect(self.favorite)
        page.create_requested.connect(self.create)
        page.sort_requested.connect(self.sort)
        window.restore_window(themes)
        self._restore(themes.preferences)
        self.tag_manager = TagController(self)
        self.search = SearchController(self, session, themes)
        self.workspace = Workspace(self, themes)
        self.preferences = Settings(self, themes, session.info)
        self.transfers = Transfers(self, session)
        page.import_requested.connect(self.transfers.show_import)
        page.export_requested.connect(lambda: self.transfers.show_export("all"))
        window.commands.attach(self)
        self.refresh_navigation()

    # 状态只接受有界尺寸、枚举及有效实体，配置损坏不影响业务内容。
    def _restore(self, data):
        page = self.page
        try:
            self.initial = json.loads(self.settings.get_shelf_state())
        except (LibraryError, ValueError, RecursionError):
            self.initial = {}
            self.window.statusBar().showMessage(self.tr("无法读取书架偏好，已使用默认值。"))
        page.set_grid(self.initial.get("view", data.get("default_view")) != "list")
        self.widths = []
        for i, (side, default, pane, split) in enumerate((
            ("left", M["leftWidth"], page.nav, page.outer),
            ("right", M["rightWidth"], page.details, page.inner),
        )):
            value = data.get(side + "_width", default)
            width = value if type(value) is int and 180 <= value <= 600 else default
            self.widths.append(width)
            rest = max(M["cardWidth"], self.window.width() - sum(self.widths))
            split.setSizes([width, rest] if i == 0 else [rest, width])
            pane.setVisible(data.get(side + "_visible", i == 0) is True)
            split.splitterMoved.connect(lambda *args: self._remember_widths())
        self.initial_sides = self._sides()

    # 只采集布局状态，不把隐藏时的零宽度或临时窗口尺寸写入全局配置。
    def _sides(self):
        return dict(left_width=self.widths[0], right_width=self.widths[1],
                    left_visible=not self.page.nav.isHidden(), right_visible=not self.page.details.isHidden())

    # 隐藏时不把宽度覆盖为零。
    def _remember_widths(self):
        for i, pane in enumerate((self.page.nav, self.page.details)):
            if pane.isVisible() and pane.width() > 0:
                self.widths[i] = max(180, min(pane.width(), 600))

    # 关窗时保存已发布的状态，保留其他窗口同时写入的配置和分类排序。
    def close(self):
        if self.closed:
            return
        self.closed = True
        self.workspace.shutdown()
        self.pending.clear()
        self._remember_widths()
        state = self.snapshot()
        try:
            if self.model.epoch >= 0:
                self.settings.set_shelf_state(json.dumps(state))
            changed = {key: value for key, value in self._sides().items() if value != self.initial_sides[key]}
            if self.config and changed:
                configuration(self.config, **changed)
        except (LibraryError, OSError):
            self.window.statusBar().showMessage(self.tr("书架布局保存失败。"))

    # 由后台调用纯值操作，写任务在不可撤销界限前允许取消，回调留在主线程表内。
    def submit(self, title, action, done, *, write=False, failed=None):
        try:
            ticket = self.window.jobs.submit(self.library, title,
                lambda ctx: ctx.publish(action) if write else action(), write=write)
        except QueueFull:
            self.window.statusBar().showMessage(self.tr("任务队列已满，请稍后重试。"))
            if failed:
                failed(None)
            return None
        self.pending[ticket] = (done, failed)
        return ticket

    # 只消费本窗口本库的终态，失败不应用乐观修改。
    def _completed(self, update):
        if self.closed or update.ticket not in self.pending:
            return
        if update.state not in (JobState.COMPLETED, JobState.CANCELLED, JobState.FAILED):
            return
        done, failed = self.pending.pop(update.ticket)
        if update.state == JobState.COMPLETED:
            done(update.value)
        elif failed:
            failed(update.error)

    # 按导航序号拒绝旧分类或旧计数，重新查询时清理不存在的实体。
    def refresh_navigation(self, failed=None):
        self.nav_generation += 1
        number, service = self.nav_generation, self.taxonomy

        # 校正删除后的历史和首次进入的范围，避免失效 UUID 送入核心。
        def accept(result):
            categories, tags, epoch = result
            if number != self.nav_generation or epoch < self.epoch:
                return
            self.epoch = epoch
            self.categories = {c.uuid: c for c in categories}
            self.tags = {t.uuid: t for t in tags}
            self.page.nav.populate(categories, tags)
            if not self.history:
                kind, key = self.initial.get("scope"), self.initial.get("uuid")
                if isinstance(kind, str) and (isinstance(key, str) or key is None):
                    self.scope = self.decode(self.initial)
                self.history = [self.scope]
            self.history = [self.valid_scope(s) for s in self.history]
            self.scope = self.valid_scope(self.scope)
            if self.page.pages.currentWidget() == self.page.inner:
                self.navigate(self.scope, remember=False)
            else:
                self.page.nav.select(None)
                self.page.nav.manage_button.setChecked(self.page.pages.currentWidget() == self.tag_manager.page)
            self.taxonomy_changed.emit()

        # 快速连续变更可能使标签翻页游标失效，只重试最新的导航请求。
        def unavailable(error):
            if number != self.nav_generation:
                return
            if error and error.message_key == "tag.stale_cursor":
                self.refresh_navigation(failed)
            elif failed:
                failed(error)

        self.submit(self.tr("加载导航"), lambda: taxonomy_rows(service), accept, failed=unavailable)

    # 失效实体不会送入核心，分类删除后回到首页。
    def valid_scope(self, scope):
        if scope.kind == "category" and scope.uuid not in self.categories:
            return Scope()
        if scope.kind not in ("category", "tag") and Scope(scope.kind, scope.uuid) not in self.page.nav.buttons:
            return Scope()
        return scope.with_tags(key for key in scope.tags if key in self.tags)

    # 对旧版未携带叠加条件的书架状态也能正常解码。
    def decode(self, state):
        filters = state.get("filters", ())
        filters = tuple(k for k in filters if isinstance(k, str)) if isinstance(filters, (list, tuple)) else ()
        return self.valid_scope(Scope(state["scope"], state.get("uuid"), filters))

    # 保存当前可见文档相对视口的偏移，选中项独立记录，避免返回时自动选中卡片。
    def snapshot(self):
        view = self.page.view
        selected = view.currentIndex().data(Qt.ItemDataRole.UserRole)
        anchor = view.currentIndex()
        if not anchor.isValid() or not view.visualRect(anchor).intersects(view.viewport().rect()):
            anchor = view.indexAt(view.viewport().rect().topLeft())
        item = anchor.data(Qt.ItemDataRole.UserRole)
        scope = self.displayed
        return dict(version=1, view="grid" if view.grid else "list", scope=scope.kind, uuid=scope.uuid,
                    filters=scope.filters, anchor=item.uuid if item else None,
                    selected=selected.uuid if selected else None, offset=view.visualRect(anchor).top(),
                    scroll=view.verticalScrollBar().value(), order=self.temporary.get(scope))

    # 仅虚拟范围恢复临时排序，实际分类始终重读核心偏好。
    def restore(self, state):
        scope = self.decode(state)
        self.page.set_grid(state["view"] == "grid")
        if scope.kind != "category":
            if state.get("order"):
                self.temporary[scope] = state["order"]
            else:
                self.temporary.pop(scope, None)
        self.navigate(scope, location=state)

    # 左栏标签复用卡片命令，其余导航离开标签路径。
    def choose_scope(self, scope):
        if scope.kind == "tag":
            self.tag(scope.uuid)
        else:
            self.sources.clear()
            self.navigate(scope)

    # 首次按全库查询，在标签结果继续点击时按 UUID 取交集。
    def tag(self, key):
        if key not in self.tags:
            return
        keys = self.scope.tags if self.scope.kind == "tag" else ()
        if key in keys:
            return
        self.sources.append(self.snapshot())
        self.navigate(Scope("tag", key).with_tags((*keys, key)))

    # 显式筛选允许在分类或收藏内组合多个标签，不改变该分类的排序偏好。
    def filter_tags(self):
        popup = menu(self.page, self.tr("筛选标签"))
        clear = popup.addAction(self.tr("清除标签筛选"))
        for tag in self.tags.values():
            action = popup.addAction(tag.name.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(tag.uuid in self.scope.tags)
            action.setData(tag.uuid)
        button = self.page.filters
        choice = popup.exec(button.mapToGlobal(button.rect().bottomLeft()))
        if choice:
            key = choice.data()
            keys = list(self.scope.tags)
            if choice == clear:
                keys.clear()
            elif key in keys:
                keys.remove(key)
            else:
                keys.append(key)
            if not keys and self.scope.kind == "tag":
                self.home()
            else:
                self.navigate(self.scope.with_tags(keys))
        popup.deleteLater()

    # 标签合并和删除按已提交的结果修订所有仍可能返回的范围。
    def remap(self, removed, target):
        # 一次性替换并去重，避免已带目标的组合筛选重复。
        def convert(scope):
            return scope.with_tags(target if k == removed else k for k in scope.tags if k != removed or target)

        self.search.remap(removed, target)
        self.generation += 1
        self.reading = None
        self.history = [convert(item) for item in self.history]
        self.temporary = {convert(scope): value for scope, value in self.temporary.items()
                          if target or scope != Scope("tag", removed)}
        for state in self.sources:
            updated = convert(self.decode(state))
            state.update(scope=updated.kind, uuid=updated.uuid, filters=updated.filters)
        previous = self.scope
        self.scope, self.displayed = convert(previous), convert(self.displayed)
        if previous.kind == "tag" and self.scope.kind != "tag" and self.sources:
            self.initial = self.sources.pop()
            self.scope = self.decode(self.initial)
            self.page.set_grid(self.initial["view"] == "grid")
        if not target:
            self.feedback = self.tr("已删除标签并清除相关筛选")

    # 标签结果优先恢复最近来源，不依赖之前的分页游标。
    def home(self):
        if self.page.pages.currentWidget() != self.page.inner:
            self.navigate(self.scope, location=self.initial or self.snapshot())
        elif self.scope.kind == "tag" and self.sources:
            self.restore(self.sources.pop())
        else:
            self.navigate(Scope())

    # 按当前窗口内的浏览历史后退或前进。
    def go(self, delta):
        index = self.position + delta
        if 0 <= index < len(self.history):
            self.position = index
            self.navigate(self.history[index], remember=False)

    # 每次切换重新读取分类有效排序，虚拟范围仅查询其临时值。
    def navigate(self, scope, remember=True, location=None):
        if not self.workspace.leave():
            return
        if remember or self.page.pages.currentWidget() != self.page.inner:
            self.workspace.invalidate()
        if remember:
            self.initial = location or {}
        self.count.show()
        self.page.pages.setCurrentWidget(self.page.inner)
        self.page.switches[1].setEnabled(True)
        if remember and (not self.history or self.history[self.position] != scope):
            self.history = self.history[:self.position + 1] + [scope]
            self.position = len(self.history) - 1
        self.page.history[0].setEnabled(self.position > 0)
        self.page.history[1].setEnabled(self.position + 1 < len(self.history))
        self.scope = scope
        self.page.nav.select(scope)
        self._load()

    # 按滚动位置请求后续页，同一时间只取一页。
    def more(self, *args):
        scroll = self.page.view.verticalScrollBar()
        if (not self.closed and self.reading is None and self.model.cursor
                and scroll.maximum() - scroll.value() < M["cardHeight"]):
            self._load(self.model.cursor)

    # 捕获范围、游标及请求号，调用核心期间不借用 Qt 控件。
    def _load(self, cursor=None):
        self.generation += 1
        number, scope = self.generation, self.scope
        if self.reading:
            self.window.jobs.cancel(self.reading)
        docs, settings = self.docs, self.settings
        temp = self.temporary.get(scope)
        if scope.kind == "recent" and temp is None:
            temp = ("last_read_at", "desc")
        if not cursor:
            self.selecting = None
            self.page.view.reset_selection()
            self.page.order.setEnabled(False)

        # 分类继承关系由核心解析，虚拟范围不带真实分类 UUID。
        def fetch():
            category = scope.uuid if scope.kind == "category" else None
            tags = list(scope.tags)
            order = SortSpec(*temp) if temp else settings.get_shelf_sort(category)
            query = ListQuery("all" if scope.kind == "tag" else scope.kind, category, tags, order, 60, cursor)
            return (order.field, order.direction), docs.list(query)

        # 只接纳当前请求，模型层额外防止游标或 epoch 不匹配。
        def accept(result):
            if number != self.generation or scope != self.scope:
                return
            sort, page = result
            if page.content_epoch < self.epoch or not self.model.publish(page, cursor):
                self._load()
                return
            self.displayed = scope
            self.page.sort = sort
            self.page.order.setText(self.page.fields[sort[0]] + (" ↑" if sort[1] == "asc" else " ↓"))
            self.page.order.setEnabled(True)
            if scope.kind == "category":
                title = self.categories[scope.uuid].name
            elif scope.kind == "tag":
                title = ""
            else:
                title = self.page.nav.buttons[Scope(scope.kind)].accessibleName()
            if scope.tags:
                title = (title + "  " if title else "") + " + ".join("# " + self.tags[k].name for k in scope.tags)
            self.page.title.setText(title)
            self.page.back.setVisible(scope.kind == "tag")
            self.page.filters.setChecked(bool(scope.tags))
            self.page.empty.setVisible(not self.model.items)
            self.page.view.setVisible(bool(self.model.items))
            self.count.setText(self.tr("{} 篇文档").format(str(len(self.model.items)) + ("+" if page.cursor else "")))
            if not cursor:
                self.page.view.scrollToTop()
                self.selection()
            self.reading = None
            if self.selecting:
                self.select_all()
            elif self.initial:
                self._restore_anchor()
            if self.page.pages.currentWidget() == self.page.inner:
                self.window.statusBar().showMessage(self.feedback or self.tr("已就绪"))
            self.feedback = ""

        # 版本漂移时回到新首屏，不再使用过期游标；显式取消不自动重试。
        def failed(error):
            if number != self.generation:
                return
            self.reading = None
            self.page.order.setEnabled(True)
            if self.selecting:
                self.page.view.reset_selection()
                self.feedback = self.tr("全选已取消，请刷新后重试。")
            if cursor and error and error.message_key == "document.stale_cursor":
                self._load()
                return
            self.scope = self.displayed
            self.page.nav.select(self.displayed)
            if self.history:
                self.history[self.position] = self.displayed

        self.reading = self.submit(self.tr("读取书架"), fetch, accept, failed=failed)

    # 仅在需要恢复时继续请求后续页，取到可见区和锚点后停止。
    def _restore_anchor(self):
        key = self.initial.get("anchor")
        scroll = self.initial.get("scroll", 0)
        scroll = scroll if type(scroll) is int and 0 <= scroll < 2**31 else 0
        if not isinstance(key, str) or len(key) != 36:
            key = None
        view = self.page.view
        view.doItemsLayout()
        row = next((i for i, item in enumerate(self.model.items) if item.uuid == key), None)
        if self.model.cursor and ((key and row is None) or scroll > view.verticalScrollBar().maximum()):
            QTimer.singleShot(0, self, lambda: self._load(self.model.cursor)
                              if self.initial and not self.closed and not self.reading else None)
            return
        state, self.initial = self.initial, {}
        selected = state.get("selected", key)
        selected_row = next((i for i, item in enumerate(self.model.items) if item.uuid == selected), None)
        if selected_row is not None:
            view.setCurrentIndex(self.model.index(selected_row))
        offset = state.get("offset")
        bar = view.verticalScrollBar()
        if row is not None and type(offset) is int and abs(offset) < 100000:
            scroll = bar.value() + view.visualRect(self.model.index(row)).top() - offset
        elif key and row is None:
            scroll = 0
        bar.setValue(scroll)

    # 只写用户改动时捕获的真实分类；失败时保留旧控件值，切换后不覆盖新范围。
    def sort(self, key, direction):
        scope = self.scope
        if scope.kind != "category":
            self.temporary[scope] = (key, direction)
            self._load()
            return
        service = self.settings
        self.page.order.setEnabled(False)

        # 写入完成只影响仍在本分类中的查询。
        def saved(result):
            if self.scope == scope:
                self._load()

        self.submit(self.tr("保存分类排序"), lambda: service.set_category_sort(scope.uuid, SortSpec(key, direction)),
                    saved, write=True, failed=lambda _: self.page.order.setEnabled(True))

    # 进入多选时允许保留已有单项并将键盘焦点交还书架。
    def multi(self):
        self.page.view.multi = True
        self.page.view.setFocus()
        self.page.view.viewport().update()
        self.selection()

    # 清除连选锚点后不得由下一页回包重新选中。
    def cancel_selection(self):
        self.selecting = None
        self.selection()

    # 分页沿同一核心游标前进，末页到达再一次选中整个模型。
    def select_all(self):
        if self.displayed != self.scope or not self.model.items:
            return
        marker = self.scope, self.model.epoch
        if self.selecting and self.selecting != marker:
            self.page.view.reset_selection()
            return
        self.selecting = marker
        self.multi()
        if self.model.cursor:
            if not self.reading:
                self._load(self.model.cursor)
            return
        self.selecting = None
        self.page.view.selectAll()
        self.selection()

    # 多选不展示任意一篇的属性。混合收藏时提供统一设置和显式取消。
    def selection(self, *args):
        page = self.page
        rows = page.view.selectedIndexes()
        count = len(rows)
        if count > 1:
            page.view.multi = True
        page.actions.setVisible(not page.view.multi)
        page.batch.setVisible(page.view.multi)
        page.selected.setText(self.tr("正在全选…") if self.selecting else self.tr("已选 {} 篇").format(count))
        for key in ("move", "tags", "favorite", "export"):
            page.commands[key].setEnabled(bool(count) and not self.selecting)
        favorites = sum(self.model.items[r.row()].favorite for r in rows)
        page.commands["favorite"].setText(self.tr("取消收藏") if favorites == count else
                                          self.tr("收藏选项") if favorites else self.tr("加入收藏"))
        page.details.show_item(rows[0].data(Qt.ItemDataRole.UserRole) if count == 1 else None)

    # 冻结文档和版本后再打开表单，提交只读取纯值。写事务同时校验全选版本。
    def batch(self, action):
        page = self.page
        if self.selecting or self.displayed != self.scope:
            return
        items = [self.model.items[r.row()] for r in page.view.selectedIndexes()]
        if not items:
            return
        epoch = self.model.epoch
        if action == "tags":
            self.edit_tags(items, epoch)
            return
        ids = [item.uuid for item in items]
        if action == "export":
            self.transfers.show_export("selected", ids, epoch=epoch)
            return
        docs, category, value = self.docs, None, None
        if action == "move":
            dialog = Dialog(self.window, self.tr("移动 {} 篇文档").format(len(ids)), self.tr("移动"))
            box = self.category_box()
            dialog.body.addWidget(box)
            accepted = dialog.exec()
            category = box.currentData()
            dialog.deleteLater()
            if not accepted:
                return
        else:
            value = not all(item.favorite for item in items)
            if value and any(item.favorite for item in items):
                button = page.commands[action]
                popup = menu(button, self.tr("收藏选项"))
                add = popup.addAction(self.tr("全部加入收藏"))
                popup.addAction(self.tr("全部取消收藏"))
                choice = popup.exec(button.mapToGlobal(button.rect().bottomLeft()))
                popup.deleteLater()
                if not choice:
                    return
                value = choice == add

        # 预检拒绝是普通返回值，须和异常回滚一样保留选择并展示原因。
        def saved(result):
            if result.error:
                self.rejected(len(ids), result.error)
                return
            self.feedback = self.tr("已更改 {} 篇，{} 篇无需更改").format(
                len(result.changed_uuids), len(result.unchanged_uuids))
            self._load()

        self.submit(self.tr("批量管理"), lambda: docs.mutate_batch(ids, action, value, epoch, category),
                    saved, write=True, failed=lambda error: self.rejected(len(ids), error))

    # 上下文菜单可在右栏关闭时直接设置收藏。
    def document_menu(self, point):
        view = self.page.view
        item = view.indexAt(point).data(Qt.ItemDataRole.UserRole)
        if not item:
            return
        popup = menu(view, item.title)
        popup.addAction(self.tr("编辑标签"), lambda: self.edit_tags([item]))
        popup.addAction(self.tr("打开文档"), lambda: self.open_document(item.uuid))
        popup.addAction(self.tr("导出文档"), lambda: self.transfers.show_export("single", [item.uuid]))
        popup.addAction(self.tr("取消收藏") if item.favorite else self.tr("加入收藏"),
                        lambda: self.favorite(item.uuid, not item.favorite))
        popup.exec(view.viewport().mapToGlobal(point))
        popup.deleteLater()

    # 单篇收藏采用显式值，服务返回失败清单时保留当前展示。
    def favorite(self, key, value):
        docs = self.docs

        # 批量接口的业务拒绝是值返回，不能只判断是否抛异常。
        def saved(result):
            if result.error:
                self.window.statusBar().showMessage(error_text(result.error.code))
                return
            if self.workspace.active():
                self.workspace.epoch = max(self.workspace.epoch, result.content_epoch)
                self.workspace.refresh_items()
                return
            self.initial = dict(anchor=key if self.scope.kind != "favorites" else None,
                                scroll=self.page.view.verticalScrollBar().value())
            self._load()

        self.submit(self.tr("更新收藏"), lambda: docs.mutate_batch([key], "favorite", value), saved, write=True)

    # 书架和搜索按同一 UUID 激活文档，失效提示由调用入口决定。
    def open_document(self, key, failed=None):
        self.workspace.open(key, failed)

    # 对话框期间冻结选择与版本，失败保留原摘要和计数。
    def edit_tags(self, items, epoch=None):
        if not items:
            return
        epoch = self.model.epoch if epoch is None else epoch
        ids = [item.uuid for item in items]
        dialog = Dialog(self.window, self.tr("编辑标签 · {} 篇").format(len(ids)), self.tr("应用"))
        picker = TagPicker(self.tags.values(), items)
        dialog.body.addWidget(picker)
        dialog.confirm.setEnabled(False)
        picker.changed.connect(dialog.confirm.setEnabled)
        if dialog.exec():
            add, remove, docs = picker.add, picker.remove, self.docs

            # 核心返回去重后的实际数量，之后重新读取导航，避免本地增减推算。
            def saved(result):
                self.feedback = self.tr("已更新 {} 篇，新增 {} 条关联，移除 {} 条关联").format(
                    result.active_documents, result.added_links, result.removed_links)
                if len(ids) == 1:
                    self.initial = self.snapshot()
                self.refresh_navigation()

            self.submit(self.tr("编辑标签"), lambda: docs.change_tags(ids, add, remove, epoch),
                        saved, write=True, failed=lambda error: self.rejected(len(ids), error))
        dialog.deleteLater()

    # 整批事务失败或被拒绝时明确未改变的篇数。
    def rejected(self, count, error):
        reason = error_text(error.code) if error else self.tr("操作未执行")
        if error and error.message_key == "content.stale_selection":
            reason = self.tr("文档库已更改，请刷新并重新选择")
        self.window.statusBar().showMessage(self.tr("{} 篇未更改，{}").format(count, reason))

    # 新建和批量移动按同一分类路径选择，空项代表未分类。
    def category_box(self):
        category = QComboBox()
        category.setAccessibleName(self.tr("分类"))
        category.addItem(self.tr("未分类"), None)
        paths = {}
        for item in self.categories.values():
            paths[item.uuid] = paths.get(item.parent_uuid, "") + item.name + " / "
            category.addItem(paths[item.uuid][:-3], item.uuid)
        category.setCurrentIndex(max(0, category.findData(self.scope.uuid)))
        return category

    # 新建同时传入可选分类与标签，避免创建后第二次写入失败。
    def create(self):
        dialog = Dialog(self.window, self.tr("新建文档"), self.tr("创建文档"))
        title = field(self.tr("文档标题"))
        dialog.body.addWidget(title)
        category = self.category_box()
        dialog.body.addWidget(category)
        picker = TagPicker(self.tags.values())
        dialog.body.addWidget(picker)
        dialog.confirm.setEnabled(False)
        title.textChanged.connect(lambda value: dialog.confirm.setEnabled(bool(value.strip())))
        title.setFocus()
        if dialog.exec():
            text, key, docs = title.text(), category.currentData(), self.docs
            tags = picker.add

            # 新建带标签的文档后刷新侧栏计数并打开。
            def created(item):
                self.refresh_navigation()
                self.open_document(item.uuid)

            self.submit(self.tr("新建文档"), lambda: docs.create(text, key, tags), created, write=True)
        dialog.deleteLater()

    # 拖放只发目标层及最终位置，改名、删除不自行改 Qt 行或链接。
    def category(self, action, key=None, parent=None, position=0):
        if action == "export":
            self.transfers.show_export("category", category=key)
            return
        service = self.taxonomy
        if action == "delete":
            self.submit(self.tr("检查分类"), lambda: service.preview_delete_category(key), self._delete)
            return
        if action == "move":
            self.submit(self.tr("移动分类"), lambda: service.move_category(key, parent, position),
                        lambda _: self.refresh_navigation(), write=True)
            return
        title = {"create": self.tr("新建分类"), "child": self.tr("新建子分类"),
                 "rename": self.tr("重命名")}[action]
        name = ask_name(self.window, title, self.tr("分类名称"),
                        self.categories[key].name if action == "rename" else "")
        if name:
            self.submit(title, lambda: service.rename_category(key, name) if action == "rename"
                        else service.create_category(name, key), lambda _: self.refresh_navigation(), write=True)

    # 预览同级重名和受影响数量；最终写入仍由核心重新检查并整体提交。
    def _delete(self, preview):
        if preview.conflicts:
            self.window.statusBar().showMessage(self.tr("提升后分类重名，请先修改名称。") + "、".join(preview.conflicts))
            return
        message = self.tr("删除“{}”后，{} 篇直接文档移入未分类，提升 {} 个子分类，共影响 {} 篇。保留所有文档和链接。")
        if confirm(self.window, self.tr("删除分类"), message.format(
                self.categories[preview.uuid].name, preview.direct_documents, preview.promoted_children,
                preview.affected_documents), self.tr("删除")):
            service = self.taxonomy
            self.submit(self.tr("删除分类"), lambda: service.delete_category(preview.uuid),
                        lambda _: self.refresh_navigation(), write=True)
