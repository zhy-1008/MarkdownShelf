from PySide6.QtCore import QDateTime
from PySide6.QtWidgets import QComboBox, QPlainTextEdit

from .base import Button, Dialog, bar, label
from ..theme.tokens import METRICS as M


# 单库窗口持有的阻塞交互、异步读写对话框，只展示纯文本，不解释草稿标记。
class RecoveryDialog(Dialog):
    # 切换预览时保留目标 UUID，允许标题重名。
    choices: QComboBox
    # 正式正文和草稿的只读文本控件。
    previews: list
    # 版本冲突和失败说明。
    notice: object
    # 显式保留为新文档。
    copy: Button
    # 只放弃当前一份草稿。
    discard: Button
    # 处理写事务时禁止关闭。
    busy = False

    # 默认先选中最新一篇。实际操作由控制器在读到有效预览后启用。
    def __init__(self, parent):
        super().__init__(parent, parent.tr("恢复未保存的草稿"), parent.tr("恢复"))
        self.resize(M["cardWidth"] * 2 + M["gutter"], M["cardHeight"] * 2 + M["bar"])
        self.choices = QComboBox()
        self.choices.setAccessibleName(self.tr("待恢复文档"))
        self.body.addWidget(self.choices)
        self.notice = label("", "muted")
        self.notice.setWordWrap(True)
        self.body.addWidget(self.notice)
        columns = bar(self.tr("草稿预览"))
        columns.layout().setSpacing(M["pad"])
        self.previews = []
        for title in (self.tr("当前正文"), self.tr("草稿")):
            col = bar(title, vertical=True)
            col.layout().addWidget(label(title, "subtitle"))
            area = QPlainTextEdit()
            area.setReadOnly(True)
            area.setAccessibleName(title)
            col.layout().addWidget(area)
            columns.layout().addWidget(col)
            self.previews.append(area)
        self.body.addWidget(columns, 1)
        self.copy = Button(self.tr("另存为新文档"))
        self.discard = Button(self.tr("放弃草稿"), "discard")
        self.actions.insertWidget(0, self.discard)
        self.actions.insertWidget(self.actions.count() - 1, self.copy)
        self.confirm.clicked.disconnect()
        self.confirm.setDefault(False)

    # 在切换预览前先禁用有副作用的操作，防止上一份正文被误用。
    def enable_actions(self, enabled):
        for button in (self.copy, self.discard, self.confirm):
            button.setEnabled(enabled)

    # 选择器用本地时间和标题标明目标，不将时间用作写入条件。
    def populate(self, items, key):
        self.choices.clear()
        for row in items:
            time = QDateTime.fromMSecsSinceEpoch(row.updated_at).toString("yyyy-MM-dd HH:mm")
            self.choices.addItem(f"{row.title}    ·    {time}", row.uuid)
        self.choices.setCurrentIndex(max(0, self.choices.findData(key)))

    # 点击取消或关闭窗口只推迟决定，正在写入时等待结果。
    def reject(self):
        if not self.busy:
            super().reject()
