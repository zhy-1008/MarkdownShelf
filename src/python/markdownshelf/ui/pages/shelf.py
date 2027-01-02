from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QScrollArea, QSplitter, QStackedWidget, QVBoxLayout, QWidget,
)

from ..components.base import Button, bar, field, icon, label, menu
from ..components.books import cover
from ..components.tag_picker import TagLink
from ..components.documents import Documents, columns, cover_key, text
from ..components.navigation import Navigation
from ..theme.tokens import METRICS as M
from .welcome import ThemeButton, local_time


# 按文档行的实际列宽绘制列表标题，随主题和视口同步更新。
class Header(QFrame):
    # 读取列表宽度和当前主题的主线程视图。
    view: Documents

    # 表头独立于滚动区域。
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.setFixedHeight(M["tabs"])

    # 标题和时间列在不同缩放下仍与正文对齐。
    def paintEvent(self, event):
        p = QPainter(self)
        t = self.view.themes.current.tokens
        width = self.view.viewport().width()
        p.fillRect(self.rect(), self.palette().alternateBase())
        starts = (*columns(width), width)
        for i, name in enumerate((self.tr("标题"), self.tr("分类"), self.tr("标签"), self.tr("最近修改"))):
            text(p, QRect(starts[i], 0, starts[i + 1] - starts[i] - M["pad"], self.height()),
                 name, t["muted"], t["nav"], True, i == 3)
        p.end()


# 可独立关闭的右侧属性栏。单击仅更新摘要，打开和收藏使用各自的信号。
class Details(QScrollArea):
    # 属性标签和编辑入口使用独立的信号。
    tag_activated = Signal(str)
    # 传递当前可见的文档摘要。
    edit_tags = Signal(object)
    # 关闭右侧栏。
    dismissed = Signal()
    # 打开当前 UUID。
    opened = Signal(str)
    # 显式设置收藏的目标状态。
    favorite = Signal(str, bool)

    # 编辑区已展示文档，无需重复提供打开按钮。
    editing: bool

    # 内容高度不足时允许滚动。
    def __init__(self, editing=False):
        super().__init__()
        self.editing = editing
        self.setMinimumWidth(M["leftWidth"])
        self.setWidgetResizable(True)
        self.show_item(None)

    # 用只读摘要填充属性，不加载正文也不写最近阅读。
    def show_item(self, item):
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(*([M["section"]] * 4))
        layout.setSpacing(M["pad"])
        head = bar(self.tr("文档属性"))
        head.layout().addWidget(label(self.tr("文档属性"), "subtitle"))
        head.layout().addStretch()
        close = Button(self.tr("关闭属性"), "flat", "close", compact=True)
        close.clicked.connect(self.dismissed)
        head.layout().addWidget(close)
        layout.addWidget(head)
        if item is None:
            layout.addWidget(label(self.tr("选择文档查看属性"), "muted"))
        else:
            book = QLabel()
            book.setPixmap(cover(*cover_key(item)))
            center = Qt.AlignmentFlag.AlignHCenter
            layout.addWidget(book, alignment=center)
            title = label(item.title, "subtitle")
            title.setWordWrap(True)
            layout.addWidget(title, alignment=center)
            if not self.editing:
                read = Button(self.tr("打开文档"), "primary", "document")
                read.clicked.connect(lambda: self.opened.emit(item.uuid))
                layout.addWidget(read, alignment=center)
            for name, value in (
                (self.tr("分类"), item.category.name if item.category else self.tr("未分类")),
                (self.tr("最近修改"), local_time(item.modified_at)),
            ):
                row = bar(name)
                row.layout().addWidget(label(name, "muted"))
                row.layout().addSpacing(M["pad"])
                value_label = label(value)
                value_label.setWordWrap(True)
                row.layout().addWidget(value_label, 1)
                layout.addWidget(row)
            tags = bar(self.tr("标签"))
            tags.layout().addWidget(label(self.tr("标签"), "muted"))
            tags.layout().addStretch()
            edit = Button(self.tr("编辑标签"), "link")
            edit.clicked.connect(lambda: self.edit_tags.emit(item))
            tags.layout().addWidget(edit)
            layout.addWidget(tags)
            for tag in item.tags:
                link = TagLink(tag)
                link.tag_activated.connect(self.tag_activated)
                layout.addWidget(link, alignment=Qt.AlignmentFlag.AlignLeft)
            star = Button(self.tr("取消收藏") if item.favorite else self.tr("加入收藏"), "link", "star")
            star.clicked.connect(lambda: self.favorite.emit(item.uuid, not item.favorite))
            layout.addWidget(star)
            layout.addWidget(label(self.tr("正文摘要"), "muted"))
            summary = label(item.summary or self.tr("暂无正文"))
            summary.setWordWrap(True)
            layout.addWidget(summary)
        layout.addStretch()
        self.setWidget(body)


# 书架页面组合导航、工具栏和两个可调整区域，所有库写操作由控制器处理。
class Shelf(QWidget):
    # 用户主动选择排序字段和方向。
    sort_requested = Signal(str, str)
    # 新建单篇文档。
    create_requested = Signal()
    # 工具栏和空书架共享批量导入入口。
    import_requested = Signal()
    # 用户请求将整库正式文档导出到新目录。
    export_requested = Signal()
    # 在原分类或收藏中增减合取标签。
    filter_requested = Signal()
    # 组合筛选菜单入口。
    filters: Button
    # 请求返回书架主页。
    home = Signal()
    # 左栏导航。
    nav: Navigation
    # 中部网格或列表。
    view: Documents
    # 右侧文档摘要。
    details: Details
    # 左栏与主体之间的宽度调节器。
    outer: QSplitter
    # 内容与右栏之间的宽度调节器。
    inner: QSplitter
    # 书架、标签管理共用的顶部区域下方页面栈。
    pages: QStackedWidget
    # 主书架页。
    shelf: QWidget
    # 标签结果的独立返回入口。
    back: Button
    # 正常工具栏与多选操作栏互斥。
    actions: QWidget
    # 多选状态和命令只在书架显示。
    batch: QWidget
    # 显示实际选择数。
    selected: QLabel
    # 按命令名保存批量按钮。
    commands: dict
    # 显示多选操作栏。
    multiple: Button
    # 当前范围名称。
    title: QLabel
    # 列表表头。
    header: Header
    # 空结果提示。
    empty: QWidget
    # 视图选择按钮。
    modes: list
    # 排序及方向菜单。
    order: Button
    # 仅用于显示已生效的排序。
    sort: tuple
    # 前进与后退导航。
    history: list
    # 当前编辑器专用的属性栏，书架属性与其分别保持可见状态。
    editor_details = None
    # 只有页面栈展示编辑器时切换编辑器的右栏。
    editor_page = None
    # 独立栏开关。
    switches: list
    # 由核心字段映射到菜单名称。
    fields: dict
    # 顶栏搜索框跨页面保留输入法与原生选择行为。
    search: object
    # 搜索结果与文档标签页共用的工作区栏。
    tabs: QWidget
    # 顶部书架入口。
    tab: Button

    # 顶栏不随属性栏变窄；未交付的操作保留不可用状态。
    def __init__(self, model, library_button, themes):
        super().__init__()
        self.fields = {"modified_at": self.tr("最近修改"), "last_read_at": self.tr("最近阅读"),
                       "created_at": self.tr("创建时间"), "title": self.tr("标题")}
        self.sort = ("modified_at", "desc")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.outer, self.inner = QSplitter(), QSplitter()
        for split in (self.outer, self.inner):
            split.setChildrenCollapsible(False)
            split.setHandleWidth(M["border"])
        layout.addWidget(self.outer)
        self.nav = Navigation(library_button, themes)
        self.outer.addWidget(self.nav)
        center = QWidget()
        self.outer.addWidget(center)
        self.outer.setStretchFactor(1, 1)
        stack = QVBoxLayout(center)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        self.switches = [Button(title, "flat", glyph, compact=True) for title, glyph in (
            (self.tr("切换左侧栏"), "left"), (self.tr("切换右侧栏"), "right"))]
        self.history = [Button(title, "flat", glyph, compact=True) for title, glyph in (
            (self.tr("后退"), "back"), (self.tr("前进"), "forward"))]
        self.details = Details()
        self.details.dismissed.connect(lambda: self.toggle(1))
        for i, button in enumerate(self.switches):
            button.clicked.connect(lambda _, n=i: self.toggle(n))
        stack.addWidget(self._toolbar(themes))
        self.tabs = tabs = bar(self.tr("工作区"))
        tabs.setFixedHeight(M["tabs"])
        tabs.setProperty("panel", "side")
        self.tab = Button(self.tr("书架"), "normal", "library")
        self.tab.clicked.connect(self.home)
        tabs.layout().addWidget(self.tab)
        tabs.layout().addStretch()
        tabs.layout().addWidget(self.switches[1])
        stack.addWidget(tabs)
        self.pages = QStackedWidget()
        stack.addWidget(self.pages)
        self.pages.addWidget(self.inner)
        self.shelf = QWidget()
        self.inner.addWidget(self.shelf)
        self.inner.addWidget(self.details)
        self.inner.setStretchFactor(0, 1)
        main = QVBoxLayout(self.shelf)
        main.setContentsMargins(M["section"], M["section"], M["section"], 0)
        self.title = label(self.tr("全部文档"), "heading")
        self.title.setMinimumWidth(0)
        self.order = Button(self.tr("最近修改"), "flat", "sort")
        self.modes = [Button(title, "flat", glyph, compact=True) for title, glyph in (
            (self.tr("网格"), "grid"), (self.tr("列表"), "list"))]
        self.actions = self._actions()
        main.addWidget(self.actions)
        self.batch = bar(self.tr("批量操作"))
        self.batch.setProperty("panel", "selection")
        self.selected = label("", "subtitle")
        self.commands = {}
        for key, title in (("clear", self.tr("取消多选")), ("all", self.tr("全选")),
                           ("move", self.tr("移动分类")), ("tags", self.tr("编辑标签")),
                           ("favorite", self.tr("加入收藏")), ("export", self.tr("导出"))):
            button = Button(title, "flat", "close", compact=True) if key == "clear" else Button(title, "flat")
            self.commands[key] = button
            self.batch.layout().addWidget(button)
            if key == "clear":
                self.batch.layout().addWidget(self.selected, 1)
        main.addWidget(self.batch)
        self.batch.hide()
        self.view = Documents(model, themes)
        self.header = Header(self.view)
        main.addWidget(self.header)
        main.addWidget(self.view, 1)
        self.empty = bar(self.tr("空书架"), True)
        self.empty.layout().addStretch()
        self.empty.layout().addWidget(label(self.tr("还没有该范围的文档"), "subtitle"),
                                      alignment=Qt.AlignmentFlag.AlignCenter)
        actions = bar(self.tr("添加文档"))
        add = Button(self.tr("导入文档"), "flat", "import")
        add.clicked.connect(self.import_requested)
        actions.layout().addWidget(add)
        actions.layout().addWidget(self._new_button())
        self.empty.layout().addWidget(actions, alignment=Qt.AlignmentFlag.AlignCenter)
        self.empty.layout().addStretch()
        main.addWidget(self.empty, 1)
        self.empty.hide()
        self.set_grid(True)

    # 新建命令由顶部和空态共用。
    def _new_button(self):
        button = Button(self.tr("新建文档"), "primary", "plus")
        button.clicked.connect(self.create_requested)
        return button

    # 书架工具栏与快捷键使用同一套业务入口。
    def _toolbar(self, themes):
        top = bar(self.tr("书架工具栏"))
        top.setFixedHeight(M["bar"])
        line = top.layout()
        line.setContentsMargins(M["sm"], 0, M["pad"], 0)
        for button in [self.switches[0], *self.history]:
            line.addWidget(button)
        self.search = search = field(self.tr("搜索标题、正文、分类或标签"))
        search.setToolTip(self.tr("全局搜索  Ctrl + Shift + F"))
        glyph = search.addAction(icon("search", themes.current.tokens["muted"]), search.ActionPosition.LeadingPosition)
        themes.theme_changed.connect(lambda theme: glyph.setIcon(icon("search", theme.tokens["muted"])))
        search.setMaximumWidth(M["cardWidth"])
        line.addWidget(search, 1)
        line.addStretch()
        transfer = Button(self.tr("导入"), "flat", "import")
        transfer.clicked.connect(self.import_requested)
        line.addWidget(transfer)
        export = Button(self.tr("导出整库"), "flat")
        export.clicked.connect(self.export_requested)
        line.addWidget(export)
        line.addWidget(self._new_button())
        line.addWidget(ThemeButton(themes))
        return top

    # 排序控件只由用户激活触发写入，回填使用纯文本和勾选状态。
    def _actions(self):
        actions = bar(self.tr("书架视图"))
        line = actions.layout()
        self.back = Button(self.tr("返回书架"), "flat", "back", compact=True)
        self.back.hide()
        self.back.clicked.connect(self.home)
        line.addWidget(self.back)
        line.addWidget(self.title, 1)
        order = menu(self.order, self.tr("排序"))
        self.order.setMenu(order)

        # 展开时读取有效排序，更新勾选不触发业务动作。
        def populate():
            order.clear()
            for key, title in self.fields.items():
                action = order.addAction(title)
                action.setCheckable(True)
                action.setChecked(key == self.sort[0])
                action.triggered.connect(lambda _, k=key: self.sort_requested.emit(k, self.sort[1]))
            order.addSeparator()
            for key, title in (("asc", self.tr("升序")), ("desc", self.tr("降序"))):
                action = order.addAction(title)
                action.setCheckable(True)
                action.setChecked(key == self.sort[1])
                action.triggered.connect(lambda _, k=key: self.sort_requested.emit(self.sort[0], k))

        order.aboutToShow.connect(populate)
        self.filters = Button(self.tr("筛选标签"), "flat", "tag", compact=True)
        self.filters.setCheckable(True)
        self.filters.clicked.connect(lambda: self.filters.toggle())
        self.filters.clicked.connect(self.filter_requested)
        self.multiple = Button(self.tr("多选"), "flat")
        line.addWidget(self.multiple)
        line.addWidget(self.filters)
        line.addWidget(self.order)
        for i, button in enumerate(self.modes):
            button.setCheckable(True)
            button.clicked.connect(lambda _, grid=i == 0: self.set_grid(grid))
            line.addWidget(button)
        return actions

    # 同一模型内调整布局和列宽，保留选择。
    def set_grid(self, grid):
        self.header.setVisible(not grid)
        self.view.layout_view(grid)
        for i, button in enumerate(self.modes):
            button.setChecked(grid == (i == 0))

    # 独立切换左右栏，Qt 分隔器保留隐藏前的宽度。
    def toggle(self, index):
        detail = self.editor_details if self.pages.currentWidget() == self.editor_page else self.details
        pane = (self.nav, detail)[index]
        pane.setVisible(pane.isHidden())
