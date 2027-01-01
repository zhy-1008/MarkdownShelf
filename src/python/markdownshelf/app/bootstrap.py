import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from ..controllers.libraries import Libraries
from .registry import LibraryRegistry
from .diagnostics import Event, EventLogger, new_operation_id
from .log_files import LogResult, log_directory
from ..i18n import install_language
from ..ui.theme import ThemeManager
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
    probe = "--editor-probe" in sys.argv
    from ..editor.resources import register_schemes
    from ..editor.view import EditorView

    register_schemes()
    app = QApplication(sys.argv)
    app.setApplicationName("MarkdownShelf")
    install_language(app)
    op_id = new_operation_id()
    executable = Path(sys.executable).resolve()
    try:
        config = LibraryRegistry(executable).file.with_name("config.json")
    except OSError:
        config = None
    window = create_window(executable, op_id)
    themes = ThemeManager(app, config, window.logger)
    themes.warning.connect(lambda: window.statusBar().showMessage(window.tr("全局设置不可用，请检查配置和目录权限。")))
    smoke = "--smoke-test" in sys.argv
    navigation = Libraries(window, executable, themes) if not probe else None
    if navigation:
        window.resize(1280, 800)
        if not smoke:
            window.restore_window(themes)
        navigation.start(sys.argv)
        if navigation.forwarded:
            if window.logger:
                window.logger.record(Event.APP_STOPPED, op_id=op_id)
            return 0
    if probe:
        try:
            window.add_theme_action(themes)
            editor = EditorView(window, logger=window.logger, themes=themes)
            window.setCentralWidget(editor)
            window.setWindowTitle(window.tr("MarkdownShelf · 离线编辑器样机"))
            app.aboutToQuit.connect(editor.shutdown)
            if smoke:
                # 等到真实页面确认初始主题，超时以非零状态退出。
                def check_editor() -> None:
                    if editor.bridge.theme_applied:
                        window.close()
                    else:
                        QTimer.singleShot(50, window, check_editor)

                QTimer.singleShot(50, window, check_editor)
                QTimer.singleShot(20_000, window, lambda: app.exit(1))
        except (OSError, ValueError, RuntimeError):
            window.statusBar().showMessage(window.tr("本地编辑器资源载入失败，请检查安装文件。"))
            if smoke:
                QTimer.singleShot(0, lambda: app.exit(1))
    window.show()
    if smoke and not probe:
        QTimer.singleShot(0, window.close)
    try:
        code = app.exec()
        return 1 if smoke and navigation and navigation.failed else code
    finally:
        window.jobs.close()
        if navigation:
            navigation.close()
        if window.logger is not None:
            window.logger.record(Event.APP_STOPPED, op_id=op_id)
