from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QFileDialog, QTableView, QAbstractItemView, QPlainTextEdit

from ...models.imports import Candidates
from ..components.base import Dialog, Button, label, bar, menu
from ..theme.tokens import METRICS as M


# 主线程的传输表单，取消后等待后台清理，避免窗口关闭时丢失已经提交的范围。
class TransferDialog(Dialog):
    # 当前操作的取消入口，空闲时允许直接关闭。
    stop = None
    # 最终报告，仅显示纯文本。
    report = None
    # 共用的阶段与错误反馈。
    status: object
    # 运行时禁止改动预览选项。
    controls: object

    # 拒绝、Esc 和系统关闭统一经过当前作业的取消边界。
    def reject(self):
        if self.stop:
            self.stop()
        else:
            super().reject()

    # 报告按行列出源路径、问题和每项终态，私密地址不送入日志。
    def show_report(self, summary, lines):
        self.controls.hide()
        self.confirm.hide()
        self.status.setText(summary)
        self.report = QPlainTextEdit()
        self.report.setAccessibleName(self.tr("处理详情"))
        self.report.setReadOnly(True)
        self.report.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.report.setPlainText("\n".join(lines))
        self.body.addWidget(self.report, 1)
        self.actions.itemAt(self.actions.count() - 2).widget().setText(self.tr("关闭"))


# 主线程的导入表单。只维护选择和编辑，扫描与持久化由控制器调度。
class ImportDialog(TransferDialog):
    # 多选文件和目录按次累加。
    sources: list
    # 无 BOM 文件的解码选项。
    encoding: QComboBox
    # 本地图片读取清单。
    images: QPlainTextEdit
    # 统一分类选择器。
    category: QComboBox
    # 批次标签复选菜单。
    tags: object
    # 可编辑的候选模型。
    model: Candidates
    # 当前选择和未提交的行编辑器。
    table: QTableView
    # 单行已有目标选择器。
    target: QComboBox
    # 表单确认入口。
    submit: object
    # 重新扫描按钮。
    scan: Button

    # 复用天蓝基础控件，窗口宽度不足时保留表格横向滚动。
    def __init__(self, parent, category, tags):
        super().__init__(parent, self.tr("批量导入"), self.tr("开始导入"))
        self.resize(M["welcomeWidth"] * 2, M["bar"] * 10)
        self.sources = []
        self.controls = bar(self.tr("导入选项"), True)
        self.body.addWidget(self.controls)
        top = bar(self.tr("来源与分类"))
        self.controls.layout().addWidget(top)
        files = Button(self.tr("添加文件"), "flat", "plus")
        folder = Button(self.tr("添加文件夹"), "flat", "folder")
        self.encoding = QComboBox()
        self.encoding.setAccessibleName(self.tr("无 BOM 文件编码"))
        self.encoding.addItems(["UTF-8", "GB18030", "Big5"])
        self.category = category
        category.setCurrentIndex(0)
        picker = Button(self.tr("批次标签"), "flat", "tag")
        self.tags = menu(picker, self.tr("批次标签"))
        for tag in tags:
            action = self.tags.addAction(tag.name)
            action.setData(tag.uuid)
            action.setCheckable(True)
        picker.setMenu(self.tags)
        picker.setEnabled(bool(self.tags.actions()))
        self.images = QPlainTextEdit()
        self.images.setAccessibleName(self.tr("可能读取的本地图片"))
        self.images.setReadOnly(True)
        self.images.setMaximumHeight(M["control"] * 2)
        self.images.hide()
        self.confirm.setEnabled(False)
        self.scan = Button(self.tr("重新预览"), "flat")
        self.scan.clicked.connect(self.rescan)
        self.scan.setEnabled(False)
        for widget in (files, folder, self.encoding, category, picker, self.scan):
            top.layout().addWidget(widget)
        self.table = QTableView()
        self.model = Candidates(self)
        self.table.setModel(self.model)
        self.table.setAccessibleName(self.tr("导入预览"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setShowGrid(False)
        self.table.horizontalHeader().setDefaultSectionSize(M["pad"] * 10)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setDefaultSectionSize(M["control"])
        self.controls.layout().addWidget(self.table, 1)
        decisions = bar(self.tr("处理所选文档"))
        self.controls.layout().addWidget(decisions)
        decisions.layout().addWidget(label(self.tr("对所选项"), "muted"))
        for key, text in (("skip", self.tr("跳过")), ("create", self.tr("新建")), ("update", self.tr("更新现有"))):
            button = Button(text, "flat")
            button.clicked.connect(lambda _, k=key: self.decide(k))
            decisions.layout().addWidget(button)
        self.target = QComboBox()
        self.target.setAccessibleName(self.tr("匹配的已有文档"))
        self.target.setMinimumContentsLength(8)
        self.target.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.target.activated.connect(self.choose_target)
        self.controls.layout().addWidget(self.images)
        decisions.layout().addWidget(self.target, 1)
        self.status = label(self.tr("添加 Markdown 或 TXT 文件。文件夹会自动扫描子目录，原文件不会改动。"), "muted")
        self.status.setWordWrap(True)
        self.body.addWidget(self.status)
        files.clicked.connect(lambda: self.include(QFileDialog.getOpenFileNames(
            self, self.tr("添加文件"), "", self.tr("文档 (*.md *.markdown *.txt)"))[0]))
        folder.clicked.connect(lambda: self.include([QFileDialog.getExistingDirectory(self, self.tr("添加文件夹"))]))
        self.encoding.activated.connect(lambda: self.scan.click())
        self.table.selectionModel().selectionChanged.connect(self.matches)
        self.matches()

    # 添加后立即扫描，重复的文件别名在核心去重。
    def include(self, paths):
        if any(paths):
            self.sources.extend(p for p in paths if p)
            self.scan.setEnabled(True)
            self.scan.click()

    # 只在单行时列出已有匹配，允许跳过但明确指定已有链接目标。
    def matches(self):
        self.target.clear()
        self.target.addItem(self.tr("不映射已有文档"))
        selected = self.table.selectionModel().selectedRows()
        if len(selected) == 1:
            item = self.model.rows[selected[0].row()]
            current = self.model.targets.get(item.candidate_id)
            for match in item.matches:
                self.target.addItem(f"{match.title} · {match.uuid}", match)
                if current and current.uuid == match.uuid:
                    self.target.setCurrentIndex(self.target.count() - 1)
        self.target.setEnabled(self.target.count() > 1)

    # 手动选择已有目标不会自动执行覆盖。
    def choose_target(self):
        index = self.table.selectionModel().selectedRows()[0]
        item = self.model.rows[index.row()]
        self.model.targets[item.candidate_id] = self.target.currentData()
        self.model.changed(index.row())

    # 批量动作逐行采用各自的唯一匹配，歧义留给用户逐项选择。
    def decide(self, action):
        for index in self.table.selectionModel().selectedRows():
            item = self.model.rows[index.row()]
            self.model.decide(index.row(), action, self.model.targets.get(item.candidate_id))
        self.matches()

    # 点击按钮或键盘触发均先让表格编辑器交出当前输入。
    def accept(self):
        if not self.stop and not self.report and self.confirm.isEnabled():
            self.table.setFocus(Qt.FocusReason.OtherFocusReason)
            self.submit()

    # 重算时同样必须接收最后一行输入。
    def rescan(self):
        self.table.setFocus(Qt.FocusReason.OtherFocusReason)
        self.request_scan()

    # 控制器在显示前绑定扫描入口。
    request_scan: object


# 主线程的导出预览，只展示实际选择范围的最终文件名。
class ExportDialog(TransferDialog):
    # 接收目标目录并重新生成计划的控制器入口。
    preview: object
    # 执行最后一次成功预览的控制器入口。
    submit: object
    # 只读路径清单。
    listing: QPlainTextEdit
    # 目录选择器，允许重选和刷新预览。
    change: Button

    # 默认禁用发布，只有有效且非空的预览能启用。
    def __init__(self, parent, title):
        super().__init__(parent, title, self.tr("确认导出"))
        self.resize(M["cardWidth"] * 2, M["bar"] * 8)
        self.controls = bar(self.tr("导出预览"), True)
        self.body.addWidget(self.controls)
        info = label(self.tr("仅导出已保存的 Markdown 和引用的图片。将新建独立子目录，重名自动编号。"), "muted")
        info.setWordWrap(True)
        self.controls.layout().addWidget(info)
        self.change = Button(self.tr("选择目标文件夹"), "flat", "folder")
        self.change.clicked.connect(self.choose)
        self.controls.layout().addWidget(self.change, alignment=Qt.AlignmentFlag.AlignLeft)
        self.listing = QPlainTextEdit()
        self.listing.setAccessibleName(self.tr("将要写出的文件"))
        self.listing.setReadOnly(True)
        self.listing.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.controls.layout().addWidget(self.listing, 1)
        self.status = label("", "muted")
        self.status.setWordWrap(True)
        self.body.addWidget(self.status)
        self.confirm.setEnabled(False)

    # 原生选择器取消不创建任何目录，首次取消时直接退出。
    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, self.tr("选择导出位置"))
        if folder:
            self.preview(folder)
        elif not self.confirm.isEnabled() and not self.status.text():
            self.reject()

    # 回车和按钮都要遵守预览与运行状态。
    def accept(self):
        if self.confirm.isEnabled() and not self.stop and not self.report:
            self.submit()
