import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTimer, QTranslator
from PySide6.QtWidgets import QApplication

from .diagnostics import Event, EventLogger, new_operation_id
from .log_files import LogResult, log_directory
from ..ui.window import MainWindow


# 在主线程初始化窗口。日志不可用时仍保留可操作的窗口并显示本地提示。
def create_window(executable: Path, op_id: str) -> MainWindow:
    try:
        logger = EventLogger(log_directory(executable))
    except OSError:
        logger = None
    window = MainWindow(logger)
    if logger is None or logger.record(Event.APP_STARTED, op_id=op_id) != LogResult.WRITTEN:
        window.show_log_warning()
    return window


# 模块入口只创建一个应用对象，在事件循环结束前持有窗口和翻译器，返回 Qt 退出码。
def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("MarkdownShelf")
    QLocale.setDefault(QLocale("zh_CN"))
    translator = QTranslator(app)
    translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load("qtbase_zh_CN", translations):
        app.installTranslator(translator)
    op_id = new_operation_id()
    window = create_window(Path(sys.executable).resolve(), op_id)
    window.show()
    if "--smoke-test" in sys.argv:
        QTimer.singleShot(0, window.close)
    try:
        return app.exec()
    finally:
        window.jobs.close()
        if window.logger is not None:
            window.logger.record(Event.APP_STOPPED, op_id=op_id)
