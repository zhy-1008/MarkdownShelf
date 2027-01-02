from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from ...models.shelf import Scope
from ..theme.tokens import METRICS as M
from .base import Button, bar, icon, label, menu
from .books import brand


# 分类树只传递 UUID 和目标最终位置，核心成功后才重建可见层级。
class Categories(QTreeWidget):
    # 动作、分类 UUID、目标父级及位置。
    command = Signal(str, object, object, int)
    # 请求切换到实际分类。
    chosen = Signal(str)

    # 不调用默认 dropEvent，避免核心拒绝环路时已经修改 Qt 树。
    def __init__(self):
        super().__init__()
        self.setAccessibleName(self.tr("分类"))
        self.setHeaderHidden(True)
        self.setIndentation(M["pad"])
        self.setDragDropMode(self.DragDropMode.InternalMove)
        self.itemClicked.connect(self._choose)
        self.itemActivated.connect(self._choose)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._popup)

    # 提取行标识，避免把可变的树节点传到控制器。
    def _choose(self, item, column):
        self.chosen.emit(item.data(0, Qt.ItemDataRole.UserRole))

    # 菜单操作只针对命中行，点空白不误删上次选中的分类。
    def _popup(self, point):
        item = self.itemAt(point)
        if not item:
            return
        key = item.data(0, Qt.ItemDataRole.UserRole)
        popup = menu(self, item.text(0))
        for action, title in (("child", self.tr("新建子分类")), ("rename", self.tr("重命名")),
                              ("export", self.tr("导出分类及子分类")), ("delete", self.tr("删除分类"))):
            popup.addAction(title).triggered.connect(
                lambda _, a=action: self.command.emit(a, key, None, 0))
        popup.exec(self.viewport().mapToGlobal(point))
        popup.deleteLater()

    # 同级向后拖放时扣除原节点占用的位置，空白区域表示顶层末尾。
    def dropEvent(self, event):
        source = self.currentItem()
        if event.source() is not self or not source:
            event.ignore()
            return
        hit = self.itemAt(event.position().toPoint())
        mode = self.dropIndicatorPosition()
        root = self.invisibleRootItem()
        if hit and mode in (self.DropIndicatorPosition.AboveItem, self.DropIndicatorPosition.BelowItem):
            parent = hit.parent() or root
            index = parent.indexOfChild(hit) + int(mode == self.DropIndicatorPosition.BelowItem)
        else:
            parent = hit or root
            index = parent.childCount()
        old = parent.indexOfChild(source)
        if 0 <= old < index:
            index -= 1
        event.ignore()
        self.command.emit("move", source.data(0, Qt.ItemDataRole.UserRole),
                          parent.data(0, Qt.ItemDataRole.UserRole), index)


# 按窗口持有侧栏，分类和标签仅展示核心返回的当前库值。
class Navigation(QFrame):
    # 范围切换意图。
    chosen = Signal(object)
    # 打开独立标签管理页。
    manage = Signal()
    # 当前分类树，处理拖放和上下文操作。
    tree: Categories
    # 分类标识对应的临时行，仅在一轮刷新内有效。
    nodes: dict
    # 虚拟范围及标签按钮。
    buttons: dict
    # 标签行所在的可替换区域。
    tags: QScrollArea
    # 由当前库窗口打开设置页面。
    settings: Button
    # 管理入口由标签管理功能接入。
    manage_button: Button
    # 当前主题服务用于图标着色。
    themes: object

    # 上方固定库入口和虚拟范围，中部两个区域独立滚动。
    def __init__(self, library_button, themes):
        super().__init__()
        self.themes = themes
        self.setProperty("panel", "side")
        self.setMinimumWidth(M["leftWidth"] - M["section"])
        self.nodes, self.buttons = {}, {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*([M["gap"]] * 4))
        layout.setSpacing(M["xs"])
        layout.addWidget(brand())
        layout.addSpacing(M["gap"])
        library_button.setProperty("kind", "normal")
        library_button.setMinimumHeight(M["tabs"])
        layout.addWidget(library_button)
        layout.addSpacing(M["gap"])
        for scope, title, glyph in (("all", self.tr("全部文档"), "grid"),
                                    ("favorites", self.tr("收藏"), "star"),
                                    ("recent", self.tr("最近阅读"), "clock"),
                                    ("uncategorized", self.tr("未分类"), "inbox")):
            layout.addWidget(self._entry(Scope(scope), title, glyph))
        self.tree = Categories()
        self.tree.chosen.connect(lambda key: self.chosen.emit(Scope("category", key)))
        add = Button(self.tr("新建分类"), "flat", "plus", compact=True)
        add.clicked.connect(lambda: self.tree.command.emit("create", None, None, 0))
        layout.addWidget(self._header(self.tr("分类"), add))
        layout.addWidget(self.tree, 3)
        self.manage_button = Button(self.tr("管理标签"), "link")
        self.manage_button.clicked.connect(self.manage)
        self.manage_button.setCheckable(True)
        layout.addWidget(self._header(self.tr("标签"), self.manage_button))
        self.tags = QScrollArea()
        self.tags.setWidgetResizable(True)
        self.tags.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.tags, 2)
        trash = Button(self.tr("回收站"), "nav")
        trash.setEnabled(False)
        layout.addWidget(trash)
        self.settings = Button(self.tr("设置"), "nav", "settings")
        layout.addWidget(self.settings)
        themes.theme_changed.connect(self._icons)

    # 新增导航项只发送不可变的查询范围。
    def _entry(self, scope, title, glyph):
        button = Button(title, "nav", glyph)
        button.setCheckable(True)
        button.clicked.connect(lambda: self.chosen.emit(scope))
        self.buttons[scope] = button
        return button

    # 分组标题与末端操作共享横栏。
    def _header(self, title, action):
        line = bar(title)
        line.setProperty("panel", "group")
        line.layout().addWidget(label(title, "muted"))
        line.layout().addStretch()
        line.layout().addWidget(action)
        return line

    # 分类图标来自本地主题，切换时不重新访问库。
    def _icons(self, theme):
        for item in self.nodes.values():
            item.setIcon(0, icon("folder", theme.tokens["muted"]))

    # 还原父级优先的分类行，并保留用户已展开的节点。
    def populate(self, categories, tags):
        expanded = {key for key, node in self.nodes.items() if node.isExpanded()}
        first = not self.nodes
        self.tree.clear()
        self.nodes.clear()
        for category in categories:
            node = QTreeWidgetItem(self.nodes.get(category.parent_uuid, self.tree), [category.name])
            node.setData(0, Qt.ItemDataRole.UserRole, category.uuid)
            node.setExpanded(first or category.uuid in expanded)
            self.nodes[category.uuid] = node
        self._icons(self.themes.current)
        self.buttons = {s: b for s, b in self.buttons.items() if s.kind != "tag"}
        rows = bar(self.tr("标签"), True)
        rows.setProperty("panel", "side")
        for tag in tags:
            button = self._entry(Scope("tag", tag.uuid), tag.name, "tag")
            button.setToolTip(tag.name)
            button.setAccessibleName(self.tr("{}，{} 篇关联文档").format(tag.name, tag.active_documents))
            count = label(str(tag.active_documents), "muted")
            count.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            line = QHBoxLayout(button)
            line.setContentsMargins(0, 0, M["gap"], 0)
            line.addStretch()
            line.addWidget(count)
            limit = M["leftWidth"] - 2 * M["gutter"] - M["section"] - count.sizeHint().width()
            title = button.fontMetrics().elidedText(tag.name, Qt.TextElideMode.ElideRight, limit)
            button.setText(title.replace("&", "&&"))
            rows.layout().addWidget(button)
        rows.layout().addStretch()
        self.tags.setWidget(rows)

    # 当前导航状态仅由控制器确认；切换虚拟范围清除树的旧选中。
    def select(self, scope):
        self.manage_button.setChecked(scope is None)
        for key, button in self.buttons.items():
            button.setChecked(bool(scope) and (key.uuid in scope.tags if key.kind == "tag" else
                              key == Scope(scope.kind, scope.uuid)))
        node = self.nodes.get(scope.uuid) if scope and scope.kind == "category" else None
        self.tree.setCurrentItem(node)
        if node:
            self.tree.scrollToItem(node)
