from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QKeySequence
from PySide6.QtWidgets import QLabel, QMainWindow, QPushButton, QToolButton, QVBoxLayout, QWidget

from ..app.diagnostics import EventLogger
from ..jobs import JobDispatcher, JobState, JobUpdate, Phase


# 主线程拥有的顶层窗口。子控件由 Qt 对象树回收，窗口不访问文档库。
class MainWindow(QMainWindow):
    # 保存本进程共享的日志服务，目录不可用时为空。
    logger: EventLogger | None
    # 窗口唯一的后台调度器，随关闭事件停止。
    jobs: JobDispatcher
    # 操作最早一项在途任务，空闲时隐藏。
    cancel_job: QToolButton
    # 有其它任务仍在运行时单独保留最近一次失败提示。
    job_failure: QLabel
    # 显示当前库的纯文本名称或尚未开库的提示。
    library_label: QLabel

    # 初始化空工作区、键盘可用的关闭入口及状态提示。
    def __init__(self, logger: EventLogger | None) -> None:
        super().__init__()
        self.logger = logger
        self.setWindowTitle("MarkdownShelf")
        self.resize(960, 640)
        pane = QWidget(self)
        self.setCentralWidget(pane)
        layout = QVBoxLayout(pane)
        layout.addStretch()
        title = QLabel("MarkdownShelf")
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 2)
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title, alignment=Qt.AlignmentFlag.AlignCenter)
        self.library_label = QLabel(self.tr("尚未打开文档库"))
        self.library_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.library_label, alignment=Qt.AlignmentFlag.AlignCenter)
        close_button = QPushButton(self.tr("退出"))
        close_button.setShortcut(QKeySequence.StandardKey.Quit)
        close_button.clicked.connect(self.close)
        layout.addWidget(close_button, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addStretch()
        self.statusBar().showMessage(self.tr("已就绪"))
        self.jobs = JobDispatcher(self)
        self.jobs.updated.connect(self._show_job)
        self.job_failure = QLabel(self)
        self.job_failure.setTextFormat(Qt.TextFormat.PlainText)
        self.statusBar().addPermanentWidget(self.job_failure)
        self.job_failure.hide()
        self.cancel_job = QToolButton(self)
        self.cancel_job.setText(self.tr("取消任务"))
        self.cancel_job.clicked.connect(self._cancel_first)
        self.statusBar().addPermanentWidget(self.cancel_job)
        self.cancel_job.hide()

    # 样机从状态栏切换主题，不注册额外全局键位。
    def add_theme_action(self, themes) -> None:
        button = QToolButton(self)
        button.setText(self.tr("切换主题"))
        button.clicked.connect(themes.toggle)
        self.statusBar().addPermanentWidget(button)

    # 恢复最小化的已有窗口，保留原最大化状态并向系统请求前台焦点。
    def activate_library(self) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    # 按当前票据取消，连续点击不会转交给已离开的任务。
    def _cancel_first(self) -> None:
        current = self.jobs.first()
        if current:
            self.jobs.cancel(current.ticket)

    # 进度与按钮始终指向同一项。失败原因仅使用稳定错误码映射的中文说明。
    def _show_job(self, update: JobUpdate) -> None:
        current = self.jobs.first()
        self.cancel_job.setVisible(current is not None)
        if current:
            self.cancel_job.setEnabled(current.state in (JobState.QUEUED, JobState.RUNNING))
        if update.error:
            reason = {
                "InvalidInput": self.tr("输入无效"),
                "LibraryBusy": self.tr("文档库正被占用"),
                "RevisionConflict": self.tr("文档已被修改，请核对最新版本"),
                "NotFound": self.tr("目标已不存在"),
                "IoError": self.tr("无法读写文件"),
                "UnsupportedFormat": self.tr("文档库格式不受支持"),
                "SchemaTooNew": self.tr("文档库版本过新"),
                "IntegrityFailed": self.tr("完整性校验失败"),
            }.get(update.error.code, self.tr("请检查任务设置"))
            failure = self.tr("{}失败，{}。").format(update.ticket.scope, reason)
            if not current:
                self.statusBar().showMessage(failure)
                return
            self.job_failure.setText(failure)
            self.job_failure.show()
        if update.state is JobState.QUEUED and current is update:
            self.job_failure.hide()
        active = current or update
        state = {
            JobState.QUEUED: self.tr("准备中，等待执行"),
            JobState.RUNNING: self.tr("运行中"),
            JobState.CANCELLING: self.tr("取消中"),
            JobState.FINISHING: self.tr("正在安全收尾"),
            JobState.COMPLETED: self.tr("已完成"),
            JobState.CANCELLED: self.tr("已取消"),
        }[active.state]
        progress = active.progress
        if active.state is JobState.RUNNING:
            phase = {
                Phase.PREPARE: self.tr("准备"),
                Phase.PROCESS: self.tr("处理"),
                Phase.VERIFY: self.tr("校验"),
                Phase.PUBLISH: self.tr("发布"),
            }[progress.phase]
            count = str(progress.done)
            if progress.total is not None:
                count += f"/{progress.total}"
            state = f"{state} · {phase} {count}"
        self.statusBar().showMessage(f"{active.ticket.scope} · {state}")

    # 先切断结果投递，避免等待后台文件操作而阻塞事件循环。
    def closeEvent(self, event: QCloseEvent) -> None:
        self.jobs.close()
        super().closeEvent(event)

    # 避免在窗口中展示原始系统异常，提示用户检查可写位置。
    def show_log_warning(self) -> None:
        self.statusBar().showMessage(self.tr("无法写入本地日志，请检查目录权限或移至可写位置。"))
