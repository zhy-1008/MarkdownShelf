import json
from dataclasses import dataclass, field
from uuid import UUID

from PySide6.QtCore import QEventLoop, QObject, QSignalBlocker, QTimer
from PySide6.QtGui import QGuiApplication

from _markdownshelf_core import EditToken, LibraryError, ListQuery

from ..editor.bridge import valid_view
from ..editor.segments import Segments
from ..editor.view import EditorView
from ..ui.pages.workspace import WorkspacePage, ask_save
from ..ui.components.links import DocumentPicker, ExternalLink
from ..ui.theme.tokens import METRICS as M
from .saving import SaveSession
from .images import Images
from .recovery import Recovery


# 一个页签的展示快照。主线程持有，恢复但尚未激活的页签没有渲染器。
@dataclass
class Tab:
    # 最新的标题、分类和标签，不用于覆盖已编辑的正文。
    item: object
    # 首次激活前暂存的模式和位置。
    position: dict
    # 仅在按需加载成功后存在，实际生命周期由 Qt 页面栈管理。
    view: EditorView | None = None
    # 首次装入正文后创建，与该编辑器同时释放。
    save: SaveSession | None = None
    # 按此文档的标题序号记录折叠分支，独立于其他标签页。
    collapsed: set[int] = field(default_factory=set)
    # 仅在内存中保存最近一次有效内部跳转的来源，关闭来源后清除。
    origin: str | None = None


# 旧工作区仅可提供规范 UUID 和视口，不接受正文或任意构造参数。
def decode_workspace(raw, defaults=None):
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("tabs", []), list):
        raise ValueError("workspace.invalid")
    tabs = {}
    for row in data.get("tabs", []):
        if not isinstance(row, dict) or not isinstance(row.get("uuid"), str):
            continue
        key = row["uuid"]
        try:
            if str(UUID(key)) != key:
                continue
        except ValueError:
            continue
        folded = row.get("collapsed", [])
        collapsed = {i for i in folded if type(i) is int and 0 <= i < 4096} if isinstance(folded, list) else set()
        tabs.setdefault(key, (row.get("viewport"), collapsed))
    active = data.get("active")
    defaults = defaults or {}
    width = data.get("right_width", defaults.get("right_width"))
    if type(width) is not int or not M["leftWidth"] <= width <= 600:
        width = M["leftWidth"]
    visible = data.get("right_visible", defaults.get("right_visible", True))
    side = (data.get("details") is True, visible is not False, width)
    return tabs, active if isinstance(active, str) else None, side


# 单库工作区管理标签、延迟载入和正常关闭；编辑区在真正关闭前始终保留。
class Workspace(QObject):
    # 同一窗口的书架控制器和任务队列。
    shelf: object
    # 主工作区的编辑器页面。
    page: WorkspacePage
    # 共享天蓝主题源。
    themes: object
    # 按打开顺序保存，一份 UUID 至多有一个标签。
    tabs: dict[str, Tab]
    # 最近激活的文档，暂回书架时仍保留身份。
    current: str | None
    # 只接受最后一次打开请求的激活意图。
    intent: int
    # 当前后台读取票据，文档到达后取消权转交给准备中的页面。
    opening = None
    # 大文档未确认前暂存的隐藏视图，不进入标签和最近阅读。
    preparing = None
    # 防止本地渲染器异常后进度条无限等待。
    deadline: QTimer
    # 每次新建 Web 页面时递增，关闭重开不得重用。
    generation: int
    # 属性刷新与导航更新独立版本化。
    metadata: int
    # 初始布局读取是否已经完成，避免启动即关闭时覆盖旧状态。
    restored: bool
    # 已开始恢复，后续导航更新只刷新元数据。
    started: bool
    # 刷新期间不允许重入切换或关窗。
    waiting: bool
    # 已加载元数据对应的最后一次选择版本。
    epoch: int
    # 是否在防抖到期或离开页面时提交正式正文。
    autosave: bool
    # 在按旧布局激活文档前优先处理异常退出时保留的草稿。
    recovery: Recovery
    # 按页签编辑会话管理图片读写和关闭清理。
    images: Images
    # 启动草稿查询期间只保留最后一次打开意图。
    deferred = None
    # 隐藏编辑右栏时保留的最后有效宽度，单位为逻辑像素。
    side_width = M["leftWidth"]

    # 连接页签和编辑页属性操作，启动后等首次导航查询交付。
    def __init__(self, shelf, themes):
        super().__init__(shelf)
        self.shelf, self.themes = shelf, themes
        self.page = WorkspacePage(shelf.page)
        self.tabs, self.current = {}, None
        self.page.cancel_open.clicked.connect(self.cancel_open)
        self.deadline = QTimer(self, singleShot=True, interval=30000)
        self.deadline.timeout.connect(self.load_failed)
        self.intent = self.generation = self.metadata = 0
        self.restored = self.started = self.waiting = False
        self.epoch = -1
        self.recovery = Recovery(self)
        self.images = Images(self)
        self.autosave = themes.autosave
        self.page.autosave.setChecked(self.autosave)
        self.page.autosave.clicked.connect(self.set_autosave)
        self.page.mode.clicked.connect(self.toggle_mode)
        themes.theme_changed.connect(self.refresh_status)
        shelf.page.pages.currentChanged.connect(self.page_changed)
        themes.autosave_changed.connect(self._policy)
        themes.preferences_changed.connect(self._interval)
        self.page.retry.clicked.connect(lambda: self.manual(retry=True))
        self.page.outline.jump.connect(self.jump)
        self.page.splitter.splitterMoved.connect(self._width)
        self.page.tabs.chosen.connect(self.open)
        self.page.tabs.closing.connect(self.remove)
        self.page.details.tag_activated.connect(shelf.tag)
        self.page.details.edit_tags.connect(lambda item: shelf.edit_tags([item], self.epoch))
        self.page.details.favorite.connect(shelf.favorite)
        shelf.taxonomy_changed.connect(self.refresh)
        shelf.window.close_guard = self.can_close

    # 主题改变时只更新活动页的图标和文案，连接寿命随工作区。
    def refresh_status(self):
        self.describe(self.current)

    # 仅在编辑器可见时收起已完成的全局任务提示。
    def page_changed(self):
        self.shelf.window.set_editing(self.active())

    # 右下角切换按钮与 Web 工具栏共享编辑器内部的输入法和往返检查。
    def toggle_mode(self):
        if self.current in self.tabs and self.active() and not self.waiting:
            self.tabs[self.current].view.bridge.toggle_mode()

    # 仅在当前编辑器接管文档内查找，忽略后台页的迟到命令。
    def find(self, view=None):
        if self.active() and self.current in self.tabs:
            current = self.tabs[self.current].view
            if current and (not view or current is view):
                self.page.find.begin(current)

    # 编辑页是否为当前可见页面；切至搜索或书架后不借用其焦点。
    def active(self):
        return self.shelf.page.pages.currentWidget() == self.page

    # 读取布局与有效标题，失效项直接跳过；不为后台标签页创建编辑器。
    def refresh(self):
        shelf = self.shelf
        self.epoch = max(self.epoch, shelf.epoch)
        if self.started:
            self.refresh_items()
            return
        self.started = True
        docs, settings, number = shelf.docs, shelf.settings, self.intent
        defaults = self.themes.preferences

        # 恢复仅按 UUID 批量读摘要，正文在真正激活时读取。
        def read():
            drafts = docs.list_drafts()
            try:
                positions, active, details = decode_workspace(settings.get_workspace_state(), defaults)
            except (ValueError, LibraryError, RecursionError):
                positions, active, details = decode_workspace("{}")
            return docs.summaries(list(positions)), positions, active, details, drafts

        # 恢复结果不抢占已经发生的用户导航。
        def apply(result):
            items, positions, active, details, drafts = result
            if drafts:
                self.recovery.start(drafts, lambda: restore(items, positions, active, details))
            else:
                restore(items, positions, active, details)

        # 布局只提供位置，恢复后的正文始终重新向核心读取。
        def restore(items, positions, active, details):
            self.restored = True
            for item in items:
                if item.uuid not in self.tabs:
                    position, collapsed = positions[item.uuid]
                    self.tabs[item.uuid] = Tab(item, position, collapsed=collapsed)
                    self.page.tabs.add(item)
            properties, visible, self.side_width = details
            self.page.sidebar.setCurrentWidget(self.page.details if properties else self.page.outline)
            self.page.splitter.setSizes([M["cardWidth"] * 2, self.side_width])
            self.page.sidebar.setVisible(visible)
            if self.deferred:
                request, self.deferred = self.deferred, None
                self.open(*request)
                return
            if number != self.intent:
                return
            if self.recovery.target:
                self.open(self.recovery.target)
            elif (active and active not in self.recovery.pending and self.tabs
                  and shelf.page.pages.currentWidget() == shelf.page.inner):
                self.open(active if active in self.tabs else next(iter(self.tabs)))

        # 启动读取失败时允许由下一次打开重试，不能跳过待处理草稿。
        def failed(_):
            self.started = False
            shelf.window.statusBar().showMessage(self.tr("未能检查草稿，请重新打开文档。"))

        shelf.submit(self.tr("恢复编辑工作区"), read, apply, failed=failed)

    # 保留分隔器最后的有效右栏宽度，书架属性栏单独保存。
    def _width(self):
        if self.page.sidebar.isVisible():
            self.side_width = min(600, max(M["leftWidth"], self.page.sidebar.width()))

    # 只有原视图仍是当前文档时才将大纲投递到可见树。
    def outline(self, key, view):
        tab = self.tabs.get(key)
        if tab and tab.view is view and self.current == key and self.active():
            self.page.outline.sync(key, view.bridge, tab.collapsed)

    # 过期树不发送跳转命令，待防抖后的新目录就绪再操作。
    def jump(self, index):
        if not self.active() or self.current not in self.tabs:
            return
        view = self.tabs[self.current].view
        if view.bridge.goto_heading(index):
            view.setFocus()
        else:
            self.shelf.window.statusBar().showMessage(self.tr("大纲正在更新，请稍后重试。"))

    # 只更新标题、标签、收藏和分类，永远不把磁盘正文写回已有缓冲。
    def refresh_items(self):
        if not self.tabs:
            return
        self.metadata += 1
        number, docs, keys = self.metadata, self.shelf.docs, list(self.tabs)

        # 关闭期间已移除的页签不因刷新回包重新出现。
        def apply(items):
            if number != self.metadata:
                return
            for item in items:
                if item.uuid in self.tabs:
                    self.tabs[item.uuid].item = item
                    self.describe(item.uuid)
                    if self.current == item.uuid:
                        self.page.details.show_item(item)

        self.shelf.submit(self.tr("刷新文档属性"), lambda: docs.summaries(keys), apply)

    # 键盘按可见标签顺序循环；没有页签时保持当前页面。
    def cycle(self, delta):
        keys = list(self.tabs)
        if keys:
            index = keys.index(self.current) if self.current in keys else (-1 if delta > 0 else 0)
            self.open(keys[(index + delta) % len(keys)])

    # 保持标签栏选中项与实际已激活编辑器一致。
    def sync(self):
        if self.current in self.tabs:
            with QSignalBlocker(self.page.tabs):
                self.page.tabs.setCurrentIndex(list(self.tabs).index(self.current))

    # 编辑信号与页面焦点无关，后台页也要保留可访问的未保存说明。
    def describe(self, key):
        tab = self.tabs.get(key)
        if tab:
            save = tab.save
            dirty = bool(save and save.bridge.dirty)
            failure = (save.failure or save.draft_error) if save else ""
            self.page.tabs.describe(list(self.tabs).index(key), tab.item.title, dirty, failure)
            if self.current == key and save:
                text = self.tr("未保存") if dirty else self.tr("已保存")
                if not save.bridge.loaded:
                    text = self.tr("正在载入…")
                elif save.writing == save.bridge.edit_seq:
                    text = self.tr("正在保存…")
                busy = not save.bridge.loaded or save.writing == save.bridge.edit_seq
                self.page.status(failure or text, bool(failure), save.bridge, self.themes.current.tokens, busy)

    # 按字段原子合并设置，失败时还原开关，避免界面显示与实际策略分离。
    def set_autosave(self, enabled):
        try:
            if self.shelf.config:
                self.themes.update(autosave=enabled)
                return
        except OSError:
            self.page.autosave.setChecked(self.autosave)
            self.shelf.window.statusBar().showMessage(self.tr("无法修改自动保存设置，已保留原设置。"))
            return
        self.themes.autosave = enabled
        self._policy(enabled)

    # 只在实际间隔变化时重设活动计时器，草稿周期不受正式保存设置影响。
    def _interval(self, data):
        interval = data.get("autosave_seconds", 10) * 1000
        for tab in self.tabs.values():
            if tab.save and tab.save.timer.interval() != interval:
                tab.save.timer.setInterval(interval)

    # 本窗口与跨进程通知都只调整将来的自动任务，不打断已进入提交点的写入。
    def _policy(self, enabled):
        self.autosave = enabled
        self.page.autosave.setChecked(enabled)
        for tab in self.tabs.values():
            if tab.save and tab.view.bridge.dirty:
                if enabled:
                    tab.save.timer.start()
                else:
                    tab.save.timer.stop()

    # 只有真实写入才使书架摘要和游标失效；搜索按调度器通知独立刷新。
    def saved(self, result):
        self.epoch = max(self.epoch, result.content_epoch)
        shelf = self.shelf
        if shelf.page.pages.currentWidget() == shelf.page.inner:
            shelf.initial = shelf.snapshot()
            shelf._load()
        self.refresh_items()

    # Ctrl+S 和失败重试共享即时刷新，不依赖自动保存开关。
    def manual(self, retry=False):
        if self.active() and self.current in self.tabs and not self.waiting:
            save = self.tabs[self.current].save
            if save and self.collect(save):
                if retry and save.draft_error and not save.failure:
                    save.draft()
                else:
                    save.commit("manual")

    # 在 Qt 事件循环下一轮弹出表单，避免在 WebChannel 消息处理过程中阻塞页面。
    def external(self, tab, title, uri, position):
        if not tab.view.isVisible() or self.waiting:
            return
        seq = tab.view.bridge.edit_seq

        # 取消时不修改正文或撤销历史，关闭或切页后的旧表单结果不再投递。
        def edit():
            if self.tabs.get(self.current) is not tab or not self.active():
                return
            dialog = ExternalLink(self.shelf.window, title, uri)
            accepted = dialog.exec()
            if self.tabs.get(self.current) is tab and self.active():
                if accepted and not tab.view.bridge.apply_external(
                        seq, position, dialog.caption.text().strip(), dialog.address.text().strip()):
                    self.shelf.window.statusBar().showMessage(self.tr("无法应用链接，请重新选择文字。"))
                tab.view.setFocus()
            dialog.deleteLater()

        QTimer.singleShot(0, edit)

    # 在工作线程分批读取全部活跃标题。选择器仅持有显示字段，不复制正文。
    def choose_document(self, tab):
        if not tab.view.isVisible() or self.waiting:
            return
        docs, seq = self.shelf.docs, tab.view.bridge.edit_seq

        # 分页游标自带版本，变化时拒绝组装不一致的清单。
        def read():
            rows, cursor = [], None
            while True:
                page = docs.list(ListQuery(page_size=200, cursor=cursor))
                rows.extend((d.uuid, d.title, d.category.name if d.category else "") for d in page.items)
                cursor = page.cursor
                if not cursor:
                    return rows

        # 选择期间变更过的页签不能接收旧目标。
        def choose(items):
            if self.tabs.get(tab.item.uuid) is not tab or not tab.view.isVisible():
                return
            dialog = DocumentPicker(self.shelf.window, items)
            result = dialog.selected() if dialog.exec() else None
            dialog.deleteLater()
            if result and self.tabs.get(tab.item.uuid) is tab and tab.view.isVisible():
                bridge = tab.view.bridge
                if bridge.edit_seq != seq or not bridge.insert_document(*result):
                    self.shelf.window.statusBar().showMessage(self.tr("内容已更新，请重新插入链接。"))
            if self.tabs.get(tab.item.uuid) is tab:
                tab.view.setFocus()

        self.shelf.submit(self.tr("读取文档标题"), read, choose, failed=lambda _:
            self.shelf.window.statusBar().showMessage(self.tr("标题列表已变化或无法读取，请重试。")))

    # 仅接受当前页面的内部链接，失效或已回收目标不能激活旧缓存。
    def follow(self, tab, target):
        if self.active() and self.tabs.get(self.current) is tab and not self.waiting:
            self.open(target, self.invalid_link, origin=self.current)

    # 无效协议和不存在的目标均保留原页，不显示原始地址。
    def invalid_link(self, error=None):
        self.shelf.window.statusBar().showMessage(self.tr("链接已失效，目标不存在或不可用。"))

    # 先使旧回调失效，再释放尚未发布的视图，保留原页、选择和未保存缓冲。
    def invalidate(self):
        self.intent += 1
        self.deadline.stop()
        if self.opening:
            self.shelf.window.jobs.cancel(self.opening)
            self.opening = None
        if self.preparing:
            view, self.preparing = self.preparing, None
            view.shutdown()
            view.deleteLater()
        self.page.loading.hide()

    # 取消仅作用于正在准备的这一次打开。
    def cancel_open(self):
        self.invalidate()
        self.sync()
        self.shelf.window.statusBar().showMessage(self.tr("已取消打开，原页面已保留。"))

    # 加载失败不能把空白编辑器当作已经读出的正文。
    def load_failed(self):
        self.invalidate()
        self.sync()
        self.shelf.window.statusBar().showMessage(self.tr("编辑器未能载入，原页面已保留。请重试。"))

    # 所有入口使用同一文档标识。先核对有效文档，再决定复用或新建。
    def open(self, key, failed=None, *, origin=None):
        if not key or self.waiting or self.shelf.closed:
            return
        if not self.restored:
            self.deferred = (key, failed)
            if not self.started:
                self.refresh()
            return
        if key in self.recovery.pending:
            self.recovery.revisit(key)
            return
        self.sync()
        self.invalidate()
        number, docs = self.intent, self.shelf.docs
        existing = self.tabs.get(key)
        if existing and existing.view and not failed:
            self.activate(key)
            return

        self.page.progress.setText(self.tr("正在读取文档…"))
        self.page.loading.show()

        # 后台完成跨绑定取值、UTF-8 计量及分段。重复打开已有编辑器只核对身份。
        def read():
            item = docs.get(key)
            text = item.body_md if not existing or not existing.view else ""
            return item, text, Segments.prepare(text)

        # 只有当前意图可创建新页面，校验恢复的选区，越界时保留模式。
        def show(result):
            if number != self.intent:
                return
            self.opening = None
            self.page.loading.hide()
            if self.waiting:
                return
            item, text, segments = result
            if origin and (origin != self.current or not self.active()):
                return
            if existing and existing.view:
                self.activate(key, origin)
                return
            position = self.recovery.positions.get(key, existing.position if existing else {})
            if not valid_view(position, text):
                mode = "source" if isinstance(position, dict) and position.get("mode") == "source" else "ir"
                position = dict(mode=mode, selection=None, scroll=0)
            if segments and segments.protected and position["mode"] != "source":
                position = dict(mode="source", selection=None, scroll=0)
            self.generation += 1
            try:
                view = EditorView(self.page.views, text, doc_uuid=UUID(key), generation=self.generation,
                                  logger=self.shelf.window.logger, themes=self.themes, managed=True,
                                  segments=segments, **position)
            except (OSError, RuntimeError, ValueError):
                self.load_failed()
                return
            if not segments:
                publish(item, position, view)
                return
            self.preparing = view
            view.hide()
            self.page.loading.show()
            self.deadline.start()
            mode = self.tr("受保护源码") if segments.protected else self.tr("分段编辑")

            # 每次仅在上一段已进渲染进程后推进计数。
            def progress(done, total):
                if self.preparing is view:
                    self.deadline.start()
                    self.page.progress.setText(self.tr("正在加载大文档 · {:.2f} MiB · {} · {}/{} 段").format(
                        segments.size / 1048576, mode, done, total))

            # 退出 WebChannel 回调后再刷新旧页，防止嵌套刷新阻塞就绪消息。
            def ready():
                view.bridge.mode_changed.disconnect(ready)
                QTimer.singleShot(0, lambda: publish(item, position, view) if self.preparing is view else None)

            progress(0, len(segments.parts))
            view.bridge.progress.connect(progress)
            view.bridge.mode_changed.connect(ready)

        # 首次视口确认后才切页和记录阅读。切换屏障失败仍销毁临时页面。
        def publish(item, position, view):
            self.deadline.stop()
            self.preparing = None
            self.page.loading.hide()
            if not self.leave() or number != self.intent or self.shelf.closed:
                view.shutdown()
                view.deleteLater()
                self.sync()
                return
            self.recovery.positions.pop(key, None)
            self.page.views.addWidget(view)
            self.tabs[key] = Tab(item, position, view, SaveSession(self, view.bridge, item),
                                 existing.collapsed if existing else set())
            view.bridge.outline_changed.connect(lambda: self.outline(key, view))
            view.bridge.open_find.connect(lambda: self.shelf.window.commands.invoke("find") if view.isVisible() else None)
            view.bridge.mode_changed.connect(lambda: self.describe(key))
            view.bridge.counted.connect(lambda: self.describe(key))
            tab = self.tabs[key]
            view.bridge.edit_external.connect(lambda title, uri, pos: self.external(tab, title, uri, pos))
            view.bridge.choose_document.connect(lambda: self.choose_document(tab))
            view.bridge.document_requested.connect(lambda target: self.follow(tab, target))
            view.bridge.invalid_link.connect(self.invalid_link)
            view.bridge.choose_image.connect(lambda: self.images.choose(tab))
            view.image_input.connect(lambda source: self.images.insert(tab, source))
            view._handler.image_requested.connect(lambda uid, job: self.images.load(tab, uid, job))
            if not existing:
                self.page.tabs.add(item)
            self.display(key, origin)

        # 搜索页面可按原请求号决定是否刷新无效目标。
        def rejected(error):
            if number == self.intent:
                self.opening = None
                self.page.loading.hide()
                self.sync()
                if failed:
                    failed(error)

        self.opening = self.shelf.submit(self.tr("打开文档"), read, show, failed=rejected)

    # 同一标签重新聚焦时复用页面和未保存缓冲。
    def activate(self, key, origin=None):
        if key == self.current or self.leave():
            self.display(key, origin)
        else:
            self.sync()

    # 确认工作区已切换后再更新阅读时间，属性浏览和后台恢复都不计入。
    def display(self, key, origin=None):
        shelf, tab = self.shelf, self.tabs[key]
        if origin and origin != key and origin in self.tabs:
            tab.origin = origin
        if self.current != key:
            self.page.find.detach()
        self.current = key
        self.describe(key)
        self.sync()
        self.page.views.setCurrentWidget(tab.view)
        shelf.page.pages.setCurrentWidget(self.page)
        self.outline(key, tab.view)
        shelf.page.switches[1].setEnabled(True)
        self.page.details.show_item(tab.item)
        shelf.page.nav.select(shelf.scope)
        shelf.count.hide()
        tab.view.setFocus()
        docs = shelf.docs

        # 刚记录阅读时书架快照可能仍在返回途中，仅刷新已显示的书架。
        def read(result):
            self.epoch = max(self.epoch, result.content_epoch)
            if shelf.page.pages.currentWidget() == shelf.page.inner:
                shelf.initial = shelf.snapshot()
                shelf._load()

        shelf.submit(self.tr("记录阅读"), lambda: docs.mark_read(key), read, write=True)

    # 要离开时刷新一次当前序号。等待有上限，组字或无响应时原页继续可用。
    def leave(self):
        if self.waiting:
            return False
        if not self.active() or self.current not in self.tabs:
            return True
        save = self.tabs[self.current].save
        if not self.collect(save):
            return False
        if save.bridge.dirty:
            if self.autosave:
                save.commit("auto")
            else:
                save.draft()
        return True

    # 刷新只确认视图和缓冲，关页时尚未获得保存或放弃的决定。
    def collect(self, save):
        bridge = save.bridge
        if not bridge.loaded:
            return True
        self.waiting = True
        QGuiApplication.inputMethod().commit()
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        bridge.confirmed.connect(loop.quit)
        # 输入法末次提交可能晚于刷新请求，按新序号补发一次。
        bridge.edited.connect(loop.quit)
        try:
            for _ in range(2):
                seq = bridge.edit_seq
                request = bridge.flush()
                timer.start(1200)
                loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
                timer.stop()
                if bridge.flushed and bridge.flushed[:2] == (request, bridge.edit_seq):
                    if save.failure and not bridge.dirty:
                        save.failure = ""
                        self.describe(save.key)
                    return True
                if seq == bridge.edit_seq:
                    break
        finally:
            bridge.confirmed.disconnect(loop.quit)
            bridge.edited.disconnect(loop.quit)
            self.waiting = False
        save.failure = self.tr("无法确认编辑内容，已保留原页。请完成输入后重试。")
        self.describe(save.key)
        self.shelf.window.statusBar().showMessage(save.failure)
        return False

    # 确认放弃后等待核心删除整组同源草稿。失败或被取消时页面仍然可用。
    def discard(self, dirty):
        items = [(s.key, EditToken(s.identity, s.bridge.edit_seq)) for s in dirty]
        docs = self.shelf.docs
        loop = QEventLoop()
        result = []

        # 只有写队列返回成功才允许销毁缓冲。
        def complete(value):
            result.append(True)
            loop.quit()

        ticket = self.shelf.submit(self.tr("放弃草稿"), lambda: docs.discard_drafts(items),
                                   complete, write=True, failed=lambda _: loop.quit())
        if ticket:
            loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        return bool(result)

    # 先收集输入再做统一决策，逐篇等待最终结果，有失败则整组留在窗口中。
    def protect(self, keys):
        if self.waiting:
            return False
        saves = [self.tabs[k].save for k in keys if self.tabs[k].save]
        if self.current in keys and self.active() and not self.collect(self.tabs[self.current].save):
            return False
        self.waiting = True
        try:
            if not all(save.drain() for save in saves):
                self.shelf.window.statusBar().showMessage(self.tr("仍在等待保存，已保留页面。"))
                return False
            dirty = [save for save in saves if save.bridge.dirty]
            if not dirty:
                return True
            confirmed = [save.bridge.edit_seq for save in saves]
            decision = ask_save(self.shelf.window, [self.tabs[s.key].item.title for s in dirty])
            if confirmed != [save.bridge.edit_seq for save in saves]:
                self.shelf.window.statusBar().showMessage(self.tr("编辑内容已经更新，请重新确认。"))
                return False
            if decision == "discard":
                return self.discard(dirty)
            if decision != "save":
                return False
            for save in dirty:
                save.commit("close")
            results = [save.drain() and not save.bridge.dirty for save in dirty]
            if not all(results):
                self.shelf.window.statusBar().showMessage(
                    self.tr("已保存 {} / {} 篇，请查看未保存的标签页。").format(sum(results), len(results)))
            return all(results)
        finally:
            self.waiting = False

    # 批量关闭先统一确认，再按逆序移除；当前项被关闭时优先选择右侧相邻项。
    def remove(self, keys):
        keys = [key for key in self.tabs if key in keys]
        if not keys or self.waiting:
            return
        visible = self.active()
        if not self.protect(keys):
            return
        self.invalidate()
        previous = list(self.tabs)
        origin = self.tabs[self.current].origin if self.current in keys else None
        for tab in self.tabs.values():
            if tab.origin in keys:
                tab.origin = None
        index = previous.index(self.current) if self.current in previous else 0
        with QSignalBlocker(self.page.tabs):
            for key in reversed(keys):
                tab = self.tabs.pop(key)
                self.page.tabs.removeTab(previous.index(key))
                if tab.view:
                    self.images.release(tab)
                    if self.page.find.view is tab.view:
                        self.page.find.detach()
                    tab.view.shutdown()
                    self.page.views.removeWidget(tab.view)
                    tab.view.deleteLater()
        self.page.tabs.setVisible(bool(self.tabs))
        if self.current in keys:
            self.current = None
            if visible:
                neighbors = previous[index + 1:] + previous[:index][::-1]
                # 来源可能在打开后失效。重新读取确认它仍活跃，否则回退到普通相邻页。
                def fallback(error=None):
                    replacement = next((k for k in neighbors if k in self.tabs and k != origin), None)
                    if replacement:
                        self.open(replacement)
                    else:
                        self.shelf.home()

                if origin in self.tabs:
                    self.open(origin, fallback)
                else:
                    fallback()
        self.sync()

    # 关窗时先追平在途输入，再检查所有后台标签。
    def can_close(self):
        if self.recovery.resolving or not self.protect(list(self.tabs)):
            return False
        jobs = [tab.save.identity for tab in self.tabs.values() if tab.save and tab.save.images_used]
        if jobs:
            # 在窗口停止队列之前交付释放任务，若超时则由下一次独占开库完成清理。
            loop = QEventLoop()
            timer = QTimer(singleShot=True, interval=10000)
            timer.timeout.connect(loop.quit)
            service = self.shelf.assets
            self.waiting = True
            try:
                ticket = self.shelf.submit(self.tr("清理暂存图片"),
                    lambda: [service.release_job(job) for job in jobs], lambda _: loop.quit(),
                    write=True, failed=lambda _: loop.quit())
                if ticket:
                    timer.start()
                    loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
                    timer.stop()
            finally:
                self.waiting = False
        return True

    # 只持久化布局与身份；释放前关闭信道，拒收离开后的任何编辑回包。
    def shutdown(self):
        self.invalidate()
        self.page.find.detach()
        states = []
        for key, tab in self.tabs.items():
            position = self.recovery.positions.get(key, tab.position)
            if tab.view:
                position = tab.view.bridge.viewport
                tab.view.shutdown()
            states.append(dict(uuid=key, viewport=position, collapsed=sorted(tab.collapsed)))
        self.shelf.window.close_guard = None
        if self.restored:
            data = dict(version=1, tabs=states, active=self.current if self.active() else None,
                        details=self.page.sidebar.currentWidget() == self.page.details,
                        right_visible=not self.page.sidebar.isHidden(), right_width=self.side_width)
            try:
                self.shelf.settings.set_workspace_state(json.dumps(data))
            except LibraryError:
                self.shelf.window.statusBar().showMessage(self.tr("工作区布局保存失败，原有布局已保留。"))
