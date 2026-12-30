from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ..components.base import Button, Dialog, bar, label
from ..theme.tokens import METRICS as M


# 为指定来源构造目标选择器；下拉项存 UUID，取消时不生成预览或提交。
def choose_target(parent, source, tags):
    dialog = Dialog(parent, parent.tr("合并标签"), parent.tr("预览合并"))
    dialog.body.addWidget(label(parent.tr("来源标签　{}").format(source.name)))
    targets = QComboBox()
    targets.setAccessibleName(parent.tr("目标标签"))
    for tag in tags:
        if tag.uuid != source.uuid:
            targets.addItem(tag.name, tag.uuid)
    dialog.body.addWidget(targets)
    dialog.confirm.setEnabled(targets.count() > 0)
    targets.setFocus()
    result = targets.currentData() if dialog.exec() else None
    dialog.deleteLater()
    return result


# 与书架共用导航和顶部工具栏的独立管理页。只接收已确认的标签值，不持有库。
class TagsPage(QWidget):
    # 名称和计数共用的筛选信号。
    activated = Signal(str)
    # 发送操作名与目标 UUID，新建时 UUID 为空。
    requested = Signal(str, str)
    # 顶部新建按钮。
    create: Button
    # 固定表头下的可滚动行区。
    scroll: QScrollArea
    # 动作结果与错误提示，不展示服务异常原文。
    notice: object
    # 每行五个操作控件，按 UUID 检索并恢复焦点。
    rows: dict

    # 使用天蓝稿第 31、76 页列顺序与分隔样式，底部注明计数范围。
    def __init__(self):
        super().__init__()
        self.setAccessibleName(self.tr("管理标签"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(M["gutter"], M["section"], M["gutter"], M["gap"])
        layout.setSpacing(0)
        actions = bar(self.tr("标签管理操作"))
        actions.layout().addWidget(label(self.tr("管理标签"), "heading"))
        actions.layout().addStretch()
        self.create = Button(self.tr("创建标签"), glyph="plus")
        self.create.clicked.connect(lambda: self.requested.emit("create", ""))
        actions.layout().addWidget(self.create)
        layout.addWidget(actions)
        layout.addSpacing(M["section"])
        header = self._line(self.tr("标签管理表头"), "side")
        for name, share in ((self.tr("标签名称"), 43), (self.tr("关联文档"), 32), (self.tr("操作"), 25)):
            header.layout().addWidget(label(name, "muted"), share)
        layout.addWidget(header)
        self.rows = {}
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 1)
        self.notice = label(self.tr("仅统计未移入回收站的文档"), "muted")
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)

    # 标题和行共享比例，内容不足时保持可滚动和可点击。
    def _line(self, name, panel):
        row = bar(name)
        row.setProperty("panel", panel)
        row.setFixedHeight(M["tabs"] if panel == "side" else M["row"])
        row.layout().setContentsMargins(M["pad"], 0, M["pad"], 0)
        return row

    # 刷新只发生在事务确认后的实际列表读取，保留可见滚动位置。
    def populate(self, tags):
        offset = self.scroll.verticalScrollBar().value()
        rows = bar(self.tr("标签列表"), True)
        rows.layout().setSpacing(0)
        self.rows = {}
        for tag in tags:
            row = self._line(tag.name, "tagRow")
            row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            name = Button(tag.name, "nav", "tag")
            name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            name.setMinimumWidth(M["bookWidth"])
            name.setToolTip(tag.name)
            count = Button(self.tr("{} 篇").format(tag.active_documents), "link")
            count.setAccessibleName(self.tr("{}，{} 篇关联文档").format(tag.name, tag.active_documents))
            count.setProperty("align", "left")
            name.clicked.connect(lambda _, key=tag.uuid: self.activated.emit(key))
            count.clicked.connect(lambda _, key=tag.uuid: self.activated.emit(key))
            row.layout().addWidget(name, 43)
            row.layout().addWidget(count, 32)
            actions = bar(self.tr("操作"))
            controls = {"name": name, "count": count}
            for kind, title in (("rename", self.tr("重命名")), ("merge", self.tr("合并")),
                                ("delete", self.tr("删除"))):
                button = Button(title, "danger" if kind == "delete" else "link")
                button.setAccessibleName(title + " " + tag.name)
                if kind == "merge" and len(tags) < 2:
                    button.setEnabled(False)
                    button.setToolTip(self.tr("请先创建另一个标签"))
                button.clicked.connect(lambda _, k=kind, key=tag.uuid: self.requested.emit(k, key))
                actions.layout().addWidget(button, 1)
                controls[kind] = button
            row.layout().addWidget(actions, 25)
            self.rows[tag.uuid] = controls
            rows.layout().addWidget(row)
        if not self.rows:
            rows.layout().addSpacing(M["gutter"])
            rows.layout().addWidget(label(self.tr("还没有标签"), "subtitle"),
                                    alignment=Qt.AlignmentFlag.AlignCenter)
        rows.layout().addStretch()
        self.scroll.setWidget(rows)
        self.scroll.verticalScrollBar().setValue(offset)

    # 使用统一的错误样式，成功或取消时恢复正常提示色。
    def message(self, value, *, error=False):
        self.notice.setProperty("role", "error" if error else "muted")
        self.notice.setText(value)
        self.notice.style().unpolish(self.notice)
        self.notice.style().polish(self.notice)
