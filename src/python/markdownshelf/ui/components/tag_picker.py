from collections import Counter

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from .base import Button, field, label
from ..theme.tokens import METRICS as M


# 只读标签独占鼠标与键盘事件，父视图不接收文档选择或打开意图。
class TagLink(Button):
    # 标签定义的稳定标识。
    key: str
    # 激活时只向所属页面发送 UUID。
    tag_activated = Signal(str)

    # 完整名称用于辅助技术和悬浮提示，窄卡片可单独省略按钮文字。
    def __init__(self, tag):
        super().__init__(tag.name, "chip")
        self.key = tag.uuid
        self.setToolTip(tag.name)
        self.setAutoDefault(False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self.clicked.connect(lambda: self.tag_activated.emit(self.key))

    # 只接受第一次释放，避免双击第二次按下传给父卡片。
    def mouseDoubleClickEvent(self, event):
        event.accept()

    # 空格交给原生按钮，回车与鼠标使用同一路径。
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)


# 主线程的标签选择器，可嵌入新建表单或单篇和批量属性对话框。
class TagPicker(QWidget):
    # 预览有实际增删时才允许提交。
    changed = Signal(bool)
    # 当前选择的关系基数。
    total: int
    # 标签到原始关联数，部分关联可恢复原状。
    counts: Counter
    # 按 UUID 保存所有选项，不因文字搜索丢失勾选。
    rows: dict
    # 预览显示实际关系增删数。
    preview: object
    # 用户显式加入的标签。
    add: list
    # 用户显式移除的标签。
    remove: list

    # 空文档集用于新建，视为一篇尚未附加任何标签的文档。
    def __init__(self, tags, items=()):
        super().__init__()
        self.total = len(items) or 1
        self.counts = Counter(tag.uuid for doc in items for tag in doc.tags)
        self.rows = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        search = field(self.tr("搜索标签"))
        layout.addWidget(search)
        options = QListWidget()
        options.setAccessibleName(self.tr("选择标签"))
        options.setMaximumHeight(M["row"] * 5)
        layout.addWidget(options)
        for tag in tags:
            count = self.counts[tag.uuid]
            row = QListWidgetItem(tag.name, options)
            self.rows[tag.uuid] = row
            if 0 < count < self.total:
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserTristate)
                row.setCheckState(Qt.CheckState.PartiallyChecked)
            else:
                row.setCheckState(Qt.CheckState.Checked if count else Qt.CheckState.Unchecked)
            if items:
                row.setText(self.tr("{}    ·    {}/{} 篇").format(tag.name, count, self.total))
            row.setData(Qt.ItemDataRole.UserRole, tag.name)
        self.preview = label("", "muted")
        layout.addWidget(self.preview)
        search.textChanged.connect(self._filter)
        options.itemChanged.connect(self._preview)
        self._preview()

    # 搜索仅改变可见性，按原标签显示名定位。
    def _filter(self, value):
        for row in self.rows.values():
            row.setHidden(value.casefold() not in row.data(Qt.ItemDataRole.UserRole).casefold())

    # 只把显式选择的全有或全无转为差集，保留其余文档各自的原始关系。
    def _preview(self):
        self.add, self.remove = [], []
        for key, row in self.rows.items():
            if row.checkState() == Qt.CheckState.Checked and self.counts[key] < self.total:
                self.add.append(key)
            elif row.checkState() == Qt.CheckState.Unchecked and self.counts[key]:
                self.remove.append(key)
        self.preview.setText(self.tr("新增 {} 条关联，移除 {} 条关联").format(
            sum(self.total - self.counts[k] for k in self.add), sum(self.counts[k] for k in self.remove)))
        self.changed.emit(bool(self.add or self.remove))
