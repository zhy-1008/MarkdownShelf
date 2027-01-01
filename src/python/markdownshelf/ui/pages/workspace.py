from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QSplitter, QStackedWidget, QTabBar, QVBoxLayout, QWidget

from ..components.base import Button, Dialog, bar, icon, label, menu
from ..components.outline import Outline
from ..components.find import FindBar
from ..theme.tokens import METRICS as M
from .shelf import Details


# 一次列明全部受影响文档，窗口关闭、Esc 和取消均不释放编辑器。
def ask_save(parent, titles):
    dialog = Dialog(parent, parent.tr("要保存对文档的修改吗？"), parent.tr("保存"))
    dialog.setMinimumWidth(M["cardWidth"] + M["gutter"] * 3)
    message = label(parent.tr("《{}》尚未保存。").format("》《".join(titles)))
    message.setWordWrap(True)
    dialog.body.addWidget(message)
    dialog.body.addWidget(label(parent.tr("放弃后将丢失这次编辑，也会清除对应草稿。"), "muted"))
    discard = Button(parent.tr("放弃"), "discard")
    discard.clicked.connect(lambda: dialog.done(2))
    dialog.actions.insertWidget(0, discard)
    for i in range(dialog.actions.count()):
        button = dialog.actions.itemAt(i).widget()
        if button:
            button.setMinimumWidth(M["gutter"] * 2)
    result = dialog.exec()
    dialog.deleteLater()
    return {1: "save", 2: "discard"}.get(result, "cancel")


# 标签栏只保存文档标识，关闭、激活和批量关闭意图均按 UUID 发给所属控制器。
class DocumentTabs(QTabBar):
    # 请求显示某篇文档。
    chosen = Signal(str)
    # 请求关闭一组文档，按当前显示顺序传递 UUID。
    closing = Signal(list)

    # 同名文档通过页签数据区分，长名称使用提示和省略。
    def __init__(self):
        super().__init__()
        self.setAccessibleName(self.tr("编辑器标签页"))
        self.setElideMode(Qt.TextElideMode.ElideRight)
        self.setUsesScrollButtons(True)
        self.setExpanding(False)
        self.setTabsClosable(True)
        self.setDocumentMode(True)
        self.setDrawBase(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.currentChanged.connect(self._select)
        self.tabBarClicked.connect(self._repeat)
        self.tabCloseRequested.connect(lambda i: self.closing.emit([self.tabData(i)]))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.hide()

    # Qt 先发送点击再切换索引，点击当前页签也可从书架重新激活。
    def _repeat(self, index):
        if index >= 0 and index == self.currentIndex():
            self.chosen.emit(self.tabData(index))

    # 支持键盘在标签间移动。
    def _select(self, index):
        if index >= 0:
            self.chosen.emit(self.tabData(index))

    # 插入时阻断 Qt 自动选择，等待实际文档加载成功。
    def add(self, item):
        with QSignalBlocker(self):
            index = self.addTab("")
            self.setTabData(index, item.uuid)
            self.describe(index, item.title, False)
        self.show()

    # 脏标记放到标题前端，省略长标题时仍能看见，并提供完整朗读文案。
    def describe(self, index, title, dirty, failure=""):
        marker = "⚠  " if failure else "●  " if dirty else ""
        self.setTabText(index, marker + title.replace("&", "&&"))
        accessible = title + (self.tr("，未保存") if dirty else "")
        if failure:
            accessible += "，" + failure
        self.setAccessibleTabName(index, accessible)
        self.setTabToolTip(index, accessible)

    # 右键目标不要求先成为当前页，菜单弹出前就确定操作对象。
    def _menu(self, point):
        index = self.tabAt(point)
        if index < 0:
            return
        keys = [self.tabData(i) for i in range(self.count())]
        popup = menu(self, self.tr("标签页操作"))
        for title, group in ((self.tr("关闭当前标签页"), [keys[index]]),
                             (self.tr("关闭其他标签页"), keys[:index] + keys[index + 1:]),
                             (self.tr("关闭右侧标签页"), keys[index + 1:])):
            action = popup.addAction(title)
            action.setEnabled(bool(group))
            action.triggered.connect(lambda _, ids=group: self.closing.emit(ids))
        popup.exec(self.mapToGlobal(point))
        popup.deleteLater()


# 编辑页面只组合按需创建的 Web 视图和独立文档属性，正文由各页自己持有。
class WorkspacePage(QWidget):
    # 正文与大纲之间的分隔器，状态栏跨越两栏，侧栏显隐不会改变它的宽度。
    splitter: QSplitter
    # 原页面上方的独立进度行，大文档确认可编辑前始终可取消。
    loading: QWidget
    # 说明读取阶段与已确认的分段数。
    progress: object
    # 取消当前文档的打开，不影响其它后台任务。
    cancel_open: Button
    # 当前页的查找输入与计数。
    find: FindBar
    # Qt 页面栈保留后台编辑器及撤销历史。
    views: QStackedWidget
    # 当前篇的属性、标签导航与收藏。
    details: Details
    # 大纲和属性共用的独立右侧栏。
    sidebar: QStackedWidget
    # 当前篇的标题树与阅读位置。
    outline: Outline
    # 位于全局工具栏下的文档页签。
    tabs: DocumentTabs
    # 当前文档状态行，失败时使用天蓝书架的错误底色。
    strip: object
    # 由当前页写入结果驱动的可访问文本。
    state: object
    # 左侧图标冗余表达状态，不依赖颜色区分是否落盘。
    indicator: object
    # 活动文档的字、字符、行三项统计。
    counts: object
    # 以实际载入模式驱动，点击时请求切换。
    mode: Button
    # 重试当前篇的失败写入。
    retry: Button
    # 跨窗口共享的正式自动保存开关。
    autosave: Button

    # 使用天蓝书架的共享标签栏，为书架和搜索保留固定入口。
    def __init__(self, shell):
        super().__init__()
        self.splitter = QSplitter()
        self.splitter.setHandleWidth(M["border"])
        self.splitter.setChildrenCollapsible(False)
        self.views, self.details = QStackedWidget(), Details(editing=True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.find = FindBar(self.views)
        layout.addWidget(self.splitter, 1)
        self.strip = bar(self.tr("编辑状态栏"))
        self.strip.setObjectName("editorStatus")
        self.strip.setMinimumHeight(M["control"])
        row = self.strip.layout()
        row.setContentsMargins(M["pad"], 0, M["sm"], 0)
        self.indicator = label("")
        self.indicator.setFixedSize(M["icon"], M["icon"])
        row.addWidget(self.indicator)
        self.state = label("", "muted")
        self.state.setWordWrap(True)
        row.addWidget(self.state)
        self.retry = Button(self.tr("重试"), "danger")
        row.addWidget(self.retry)
        row.addStretch()
        self.autosave = Button(self.tr("自动保存"), "chip")
        self.autosave.setCheckable(True)
        row.addWidget(self.autosave)
        row.addSpacing(M["gap"])
        self.counts = label("", "muted")
        self.counts.setToolTip(self.tr("按 Markdown 原文统计。汉字逐字计，其他连续字母和数字按词计。"
                                       "字符包含空格和换行，末尾换行另计一行。"))
        row.addWidget(self.counts)
        row.addSpacing(M["sm"])
        self.mode = Button("", "flat", "down")
        self.mode.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.mode.setObjectName("editorMode")
        self.mode.setToolTip(self.tr("切换编辑模式"))
        row.addWidget(self.mode)
        layout.addWidget(self.strip)
        self.splitter.addWidget(self.views)
        self.sidebar, self.outline = QStackedWidget(), Outline()
        self.sidebar.addWidget(self.outline)
        self.sidebar.addWidget(self.details)
        self.splitter.addWidget(self.sidebar)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setSizes([M["cardWidth"] * 2, M["leftWidth"]])
        self.outline.properties.connect(lambda: self.sidebar.setCurrentWidget(self.details))
        self.details.dismissed.connect(lambda: self.sidebar.setCurrentWidget(self.outline))
        self.tabs = DocumentTabs()
        row = shell.tabs.layout()
        row.insertWidget(2, self.tabs)
        new = Button(self.tr("新建文档"), "flat", "plus", compact=True)
        new.clicked.connect(shell.create_requested)
        row.insertWidget(3, new)
        shell.editor_page, shell.editor_details = self, self.sidebar
        shell.pages.addWidget(self)
        self.loading = bar(self.tr("打开文档"))
        self.loading.setProperty("panel", "side")
        self.progress = label("", "muted")
        self.cancel_open = Button(self.tr("取消打开"), "flat", "close")
        self.loading.layout().addWidget(self.progress, 1)
        self.loading.layout().addWidget(self.cancel_open)
        stack = shell.pages.parentWidget().layout()
        stack.insertWidget(stack.indexOf(shell.pages), self.loading)
        self.loading.hide()

    # 仅更新当前页显示，不用全局任务的临时状态推断是否已经落盘。
    def status(self, text, failed, bridge, tokens, busy):
        self.state.setText(text)
        self.state.setAccessibleName(text)
        glyph = "warning" if failed else "clock" if busy else "pending" if bridge.dirty else "saved"
        color = tokens["error" if failed else "link"]
        self.indicator.setPixmap(icon(glyph, color).pixmap(M["icon"], M["icon"]))
        stats = self.tr("{} 字     {} 字符     {} 行").format(*bridge.counts) if bridge.counts else self.tr("统计中…")
        self.counts.setText(stats)
        self.counts.setAccessibleName(stats)
        mode = self.tr("即时渲染") if bridge.mode == "ir" else self.tr("Markdown 源码")
        if bridge.mode == "source" and bridge.segments and bridge.segments.protected:
            mode = self.tr("受保护源码")
        self.mode.setText(mode if bridge.loaded else self.tr("载入中…"))
        self.mode.setAccessibleName(self.tr("当前模式，{}，点击切换").format(self.mode.text()))
        self.mode.setEnabled(bridge.loaded)
        self.retry.setVisible(failed)
        for widget, key, value in ((self.strip, "panel", "failure" if failed else "normal"),
                                   (self.state, "role", "error" if failed else "muted")):
            if widget.property(key) != value:
                widget.setProperty(key, value)
                widget.style().unpolish(widget)
                widget.style().polish(widget)
                widget.update()
