from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtWidgets import QFrame, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from .base import Button, bar, label
from ..theme.tokens import METRICS as M


# 右侧大纲树只展示当前文档快照；主线程按序号发出跳转，折叠状态由所属标签保存。
class Outline(QFrame):
    # 点击或键盘激活指定的标题。
    jump = Signal(int)
    # 打开原有的文档属性面板。
    properties = Signal()
    # 一级到六级标题树。
    tree: QTreeWidget
    # 无有效标题时显示空态。
    empty: object
    # 超出导航范围时单独提示。
    limit: object
    # 当前文档标识，切页时相同内容也需要恢复独立的折叠状态。
    key: str | None = None
    # 上一次完成建树的不可变条目。
    rows: tuple = ()
    # 以标题在源码中的顺序定位树项。
    items: list
    # 借用当前页签的折叠序号集合。
    collapsed: set
    # 右上角的属性切换按钮。
    more: Button

    # 使用天蓝书架的右栏留白、标题和选中态。鼠标单击和回车走同一命令。
    def __init__(self):
        super().__init__()
        self.items, self.collapsed = [], set()
        self.setMinimumWidth(M["leftWidth"])
        self.setProperty("panel", "page")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(M["gap"], M["sm"], M["gap"], M["pad"])
        layout.setSpacing(M["gap"])
        top = bar(self.tr("文档大纲"))
        top.layout().addWidget(label(self.tr("文档大纲"), "subtitle"))
        top.layout().addStretch()
        self.more = Button(self.tr("文档属性"), "flat", "more", compact=True)
        self.more.clicked.connect(self.properties)
        top.layout().addWidget(self.more)
        layout.addWidget(top)
        self.empty = label(self.tr("本文档没有标题"), "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.empty, 1)
        self.tree = QTreeWidget()
        self.tree.setAccessibleName(self.tr("文档大纲"))
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(M["pad"])
        self.tree.setUniformRowHeights(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.itemClicked.connect(self._jump)
        self.tree.itemActivated.connect(self._jump)
        self.tree.itemCollapsed.connect(self._collapse)
        self.tree.itemExpanded.connect(self._expand)
        layout.addWidget(self.tree, 1)
        self.limit = label(self.tr("仅显示前 4096 个标题"), "muted")
        layout.addWidget(self.limit)
        self.limit.hide()
        self.tree.hide()

    # 展开和折叠只改变本篇的布局，不生成编辑记录。
    def _collapse(self, item):
        self.collapsed.add(item.data(0, Qt.ItemDataRole.UserRole))

    # 删除对应序号，其他分支的折叠状态不变。
    def _expand(self, item):
        self.collapsed.discard(item.data(0, Qt.ItemDataRole.UserRole))

    # 每个树项携带唯一序号，同名节点不会跳到第一处。
    def _jump(self, item, column):
        self.jump.emit(item.data(0, Qt.ItemDataRole.UserRole))

    # 栈顶保留最近的较浅祖先；只改变阅读位置时不重建树，也不强制展开折叠项。
    def sync(self, key, bridge, collapsed):
        with QSignalBlocker(self.tree):
            if self.key != key or self.rows != bridge.headings or self.collapsed is not collapsed:
                self.key, self.rows, self.collapsed = key, bridge.headings, collapsed
                self.tree.clear()
                self.items.clear()
                parents = []
                for index, heading in enumerate(self.rows):
                    while parents and parents[-1][0] >= heading.level:
                        parents.pop()
                    parent = parents[-1][1] if parents else self.tree
                    item = QTreeWidgetItem(parent, [heading.title])
                    item.setData(0, Qt.ItemDataRole.UserRole, index)
                    item.setToolTip(0, f"H{heading.level}  {heading.title}")
                    item.setExpanded(index not in collapsed)
                    self.items.append(item)
                    parents.append((heading.level, item))
                self.tree.setVisible(bool(self.rows))
                self.empty.setVisible(not self.rows)
            pending = bridge.segments and bridge.segments.protected and bridge.outline_seq < 0
            self.empty.setText(self.tr("点击「加载大纲」查看章节") if pending else self.tr("本文档没有标题"))
            self.limit.setVisible(bridge.outline_truncated)
            index = bridge.current_heading
            if index is None:
                self.tree.setCurrentItem(None)
                self.tree.clearSelection()
                return
            current = self.items[index]
            ancestor = current.parent()
            while ancestor:
                if not ancestor.isExpanded():
                    current = ancestor
                ancestor = ancestor.parent()
            self.tree.setCurrentItem(current)
            self.tree.scrollToItem(current)
