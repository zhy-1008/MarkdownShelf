from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget

from ..app.diagnostics import EventLogger


# 主线程拥有的顶层窗口。子控件由 Qt 对象树回收，窗口不访问文档库。
class MainWindow(QMainWindow):
    # 保存本进程共享的日志服务，目录不可用时为空。
    logger: EventLogger | None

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
        layout.addWidget(QLabel(self.tr("尚未打开文档库")), alignment=Qt.AlignmentFlag.AlignCenter)
        close_button = QPushButton(self.tr("退出"))
        close_button.setShortcut(QKeySequence.StandardKey.Quit)
        close_button.clicked.connect(self.close)
        layout.addWidget(close_button, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addStretch()
        self.statusBar().showMessage(self.tr("已就绪"))

    # 避免在窗口中展示原始系统异常，提示用户检查可写位置。
    def show_log_warning(self) -> None:
        self.statusBar().showMessage(self.tr("无法写入本地日志，请检查目录权限或移至可写位置。"))
