import sys
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QLibraryInfo, QLocale, QTimer, QTranslator
from PySide6.QtWidgets import QApplication
from _markdownshelf_core import LibraryError

from .instance import LibraryInstance
from .registry import IdentityConflict, LibraryRegistry
from .diagnostics import Event, EventLogger, new_operation_id
from .log_files import LogResult, log_directory
from ..ui.theme import ThemeManager
from ..ui.window import MainWindow
from ..jobs.search import maintain_index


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
    if probe:
        from ..editor.resources import register_schemes
        from ..editor.view import EditorView

        register_schemes()
    app = QApplication(sys.argv)
    app.setApplicationName("MarkdownShelf")
    QLocale.setDefault(QLocale("zh_CN"))
    translator = QTranslator(app)
    translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load("qtbase_zh_CN", translations):
        app.installTranslator(translator)
    op_id = new_operation_id()
    executable = Path(sys.executable).resolve()
    try:
        config = LibraryRegistry(executable).file.with_name("config.json")
    except OSError:
        config = None
    window = create_window(executable, op_id)
    themes = ThemeManager(app, config, window.logger)
    themes.warning.connect(lambda: window.statusBar().showMessage(window.tr("外观配置不可用，请检查目录权限。")))
    window.add_theme_action(themes)
    smoke = "--smoke-test" in sys.argv
    owner = None
    failed = False
    if not probe and (not smoke or "--library" in sys.argv):
        try:
            registry = LibraryRegistry(Path(sys.executable).resolve())
            target = None
            expected = None
            if "--library" in sys.argv:
                target = Path(sys.argv[sys.argv.index("--library") + 1]).absolute()
            elif recent := registry.recent():
                target, expected = recent[0].root, recent[0].library_uuid
            if target is not None:
                owner = LibraryInstance.start(registry, target, expected)
                if owner is None:
                    window.close()
                    if window.logger:
                        window.logger.record(Event.APP_STOPPED, op_id=op_id)
                    return 0
                owner.activate.connect(window.activate_library)
                info = owner.session.info
                # 库会话被任务持有，校验和分批写入都在后台完成，不占用整段 Python 写队列。
                window.jobs.submit(UUID(info.library_uuid), window.tr("搜索索引"), maintain_index(owner.session))
                window.library_label.setText(info.display_name)
                window.setWindowTitle(f"{info.display_name} · MarkdownShelf")
        except IdentityConflict:
            failed = True
            window.statusBar().showMessage(window.tr("文档库身份冲突，请确认主库位置。"))
        except (OSError, LibraryError, IndexError, ValueError) as error:
            failed = True
            window.statusBar().showMessage({
                "LibraryBusy": window.tr("文档库正被占用，请稍后再试。"),
                "SchemaTooNew": window.tr("文档库版本过新，请使用兼容版本。"),
                "UnsupportedFormat": window.tr("库格式不兼容，旧版库需要先进行保护升级。"),
                "NotFound": window.tr("找不到文档库，请重新选择位置。"),
            }.get(getattr(error, "code", ""), window.tr("无法打开文档库，请检查文件和配置目录权限。")))
    if probe:
        try:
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
        return 1 if failed and smoke else code
    finally:
        window.jobs.close()
        if owner is not None:
            owner.close()
        if window.logger is not None:
            window.logger.record(Event.APP_STOPPED, op_id=op_id)
