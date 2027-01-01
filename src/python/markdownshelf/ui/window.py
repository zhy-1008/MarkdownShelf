from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton, QToolButton, QVBoxLayout, QWidget

from ..app.commands import Commands
from ..app.config import configuration
from ..app.diagnostics import EventLogger
from ..i18n import error_text
from ..jobs import JobDispatcher, JobState, JobUpdate, Phase


# 保留交叠面积最大的可用屏，原显示器消失时回到主屏。坐标可为负值。
def visible_geometry(saved, screens):
    original = QRect(*saved)

    # QRect 的空交集不计入候选面积。
    def overlap(screen):
        part = original.intersected(screen)
        return 0 if part.isEmpty() else part.width() * part.height()

    screen = max(screens, key=overlap)
    width = min(screen.width(), max(960, original.width()))
    height = min(screen.height(), max(640, original.height()))
    if not overlap(screen):
        original.moveCenter(screen.center())
    x = max(screen.left(), min(original.left(), screen.right() - width + 1))
    y = max(screen.top(), min(original.top(), screen.bottom() - height + 1))
    return QRect(x, y, width, height)


# 主线程拥有的顶层窗口。子控件由 Qt 对象树回收，窗口不访问文档库。
class MainWindow(QMainWindow):
    # 关闭时只写入本窗口的常规矩形，运行中不跟随其他窗口移动。
    geometry_file = None
    # 与本窗口同寿命的固定命令路由。
    commands: Commands
    # 编辑工作区关窗前的最终检查，未打开文档库时为空。
    close_guard = None
    # 销毁控件前通知当前工作区保存视图。
    closing = Signal()
    # 保存本进程共享的日志服务，目录不可用时为空。
    logger: EventLogger | None
    # 窗口唯一的后台调度器，随关闭事件停止。
    jobs: JobDispatcher
    # 操作最早一项在途任务，空闲时隐藏。
    cancel_job: QToolButton
    # 有其它任务仍在运行时单独保留最近一次失败提示。
    job_failure: QLabel
    # 编辑器有独立状态栏，空闲时让出全局任务行。
    _editing = False
    # 仅合并调度器发出的进度和成功提示，独立反馈与错误应立即展示。
    _job_message = None
    # 快速草稿写入时避免编辑区域反复改变高度，单位为毫秒。
    _progress_delay: QTimer
    # 显示当前库的纯文本名称或尚未开库的提示。
    library_label: QLabel

    # 初始化空工作区、键盘可用的关闭入口及状态提示。
    def __init__(self, logger: EventLogger | None) -> None:
        super().__init__()
        self.logger = logger
        self.commands = Commands(self)
        self.setWindowTitle("MarkdownShelf")
        self.resize(960, 640)
        pane = QWidget(self)
        self.setCentralWidget(pane)
        layout = QVBoxLayout(pane)
        layout.addStretch()
        title = QLabel("MarkdownShelf")
        font = title.font()
        if font.pixelSize() > 0:
            font.setPixelSize(font.pixelSize() * 2)
        else:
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
        self._progress_delay = QTimer(self, interval=120, singleShot=True)
        self._progress_delay.timeout.connect(self.statusBar().show)
        self.statusBar().messageChanged.connect(self._sync_status)

    # 首次绑定才读取窗口偏好。为原生标题栏与边框留出可操作空间。
    def restore_window(self, themes):
        if self.geometry_file or not themes.file:
            return
        self.geometry_file = themes.file
        saved = themes.preferences.get("window")
        if saved:
            screens = [QApplication.primaryScreen(), *QApplication.screens()]
            margin = self.style().pixelMetric(self.style().PixelMetric.PM_TitleBarHeight)
            areas = [s.availableGeometry().adjusted(0, margin, 0, 0) for s in screens if s]
            if areas:
                self.setGeometry(visible_geometry(saved, areas))

    # 编辑页与其它页面共用任务通道，离开时立即恢复书架计数与全局提示。
    def set_editing(self, active: bool) -> None:
        self._editing = active
        self._sync_status()

    # 快速成功的任务不挤占正文。失败、取消和单独的反馈仍可见。
    def _sync_status(self) -> None:
        bar = self.statusBar()
        if self._editing and self.job_failure.isHidden() and bar.currentMessage() == self._job_message:
            if not self.jobs.first():
                self._progress_delay.stop()
                bar.hide()
                return
            if bar.isHidden():
                if not self._progress_delay.isActive():
                    self._progress_delay.start()
                return
        self._progress_delay.stop()
        bar.show()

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
            reason = error_text(update.error.code)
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
        message = f"{active.ticket.scope} · {state}"
        compact = (JobState.QUEUED, JobState.RUNNING, JobState.FINISHING, JobState.COMPLETED)
        self._job_message = message if active.state in compact else None
        self.statusBar().showMessage(message)

    # 先切断结果投递，避免等待后台文件操作而阻塞事件循环。
    def closeEvent(self, event: QCloseEvent) -> None:
        if self.close_guard and not self.close_guard():
            event.ignore()
            return
        if self.geometry_file and self.isVisible():
            normal = self.normalGeometry()
            if normal.isValid():
                try:
                    configuration(self.geometry_file, window=list(normal.getRect()))
                except OSError:
                    self.statusBar().showMessage(self.tr("无法保存窗口位置和尺寸。"))
        self.closing.emit()
        self.jobs.close()
        super().closeEvent(event)

    # 避免在窗口中展示原始系统异常，提示用户检查可写位置。
    def show_log_warning(self) -> None:
        self.statusBar().showMessage(self.tr("无法写入本地日志，请检查目录权限或移至可写位置。"))
