from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

from ...app.config import configuration
from ...app.diagnostics import Event, EventLogger, Level, new_operation_id
from .qt_theme_adapter import QtThemeAdapter
from .tokens import Snapshot, snapshot


# 由应用持有的主线程主题服务。监听目录以兼容原子替换，窗口和页面只订阅快照。
class ThemeManager(QObject):
    # Qt 样式生效后发布同一代快照。
    theme_changed = Signal(object)
    # 配置读写失败时通知宿主显示本地提示。
    warning = Signal()
    # 同一份全局配置中的保存策略随跨窗口变更一起发布。
    autosave_changed = Signal(bool)
    # 全局字段完成原子替换后的只读通知，窗口几何不会随通知移动。
    preferences_changed = Signal(object)
    # 最近一次成功读取的配置快照，写入时仍须在锁内重新读盘。
    preferences: dict
    # 最近一次读取的正式自动保存开关。
    autosave = True
    # 当前完整主题，首次读取失败时为本地浅色。
    current: Snapshot
    # 便携或安装配置路径；不可用时只在内存切换。
    file: Path | None
    # 共享脱敏日志服务。
    logger: EventLogger | None
    # 监听同一用户配置目录中的跨进程提交。
    _watch: QFileSystemWatcher
    # 合并同一次替换产生的多个通知。
    _delay: QTimer

    # 首次启动先应用配置，待窗口构造后再投递告警。
    def __init__(self, parent: QObject, file: Path | None, logger: EventLogger | None = None):
        super().__init__(parent)
        self.file, self.logger = file, logger
        self.preferences = {}
        self._watch = QFileSystemWatcher(self)
        self._delay = QTimer(self, singleShot=True, interval=60)
        self._delay.timeout.connect(self.reload)
        self._watch.directoryChanged.connect(lambda _: self._delay.start())
        self.reload()
        if file and file.parent.is_dir():
            self._watch.addPath(str(file.parent))

    # 错误日志不包含配置、路径或正文。
    def _warn(self) -> None:
        if self.logger:
            self.logger.record(Event.THEME_FAILED, op_id=new_operation_id(), level=Level.ERROR)
        QTimer.singleShot(0, self, self.warning.emit)

    # 仅发布新主题，配置通知回读自身提交时不再产生新代次。
    def _apply(self, name: str) -> None:
        previous = getattr(self, "current", None)
        if previous and previous.theme_id == name:
            return
        generation = previous.generation + 1 if previous else 1
        try:
            theme = snapshot(name, generation)
            QtThemeAdapter.apply(theme)
        except (ValueError, RuntimeError):
            self._warn()
            theme = snapshot("light", generation)
            QtThemeAdapter.apply(theme)
        self.current = theme
        self.theme_changed.emit(theme)

    # 一次只提交调用者修改的字段。失败向上报告，界面据上次成功快照恢复控件。
    def update(self, **changes):
        if not self.file:
            raise OSError("config.unavailable")
        self._publish(configuration(self.file, **changes))

    # 先更新全局策略，再通知观察者。重复目录通知不重启已有保存计时器。
    def _publish(self, data):
        previous = self.preferences
        self.preferences = data
        enabled = data.get("autosave", True)
        if self.autosave != enabled:
            self.autosave = enabled
            self.autosave_changed.emit(enabled)
        self._apply(data.get("theme", "light"))
        if data != previous:
            self.preferences_changed.emit(data)

    # 短时竞争稍后重试，坏配置不在现场覆盖，按完整默认值回退。
    def reload(self) -> None:
        try:
            data = configuration(self.file) if self.file else {}
        except TimeoutError:
            self._delay.start()
            if hasattr(self, "current"):
                return
            data = {}
        except OSError as error:
            self._warn()
            if str(error) != "config.broken" and hasattr(self, "current"):
                return
            data = {}
        self._publish(data)

    # 先合并全局配置，再发布；只读环境仍允许临时切换并提示。
    def toggle(self) -> None:
        name = "dark" if self.current.theme_id == "light" else "light"
        if self.file:
            try:
                self.update(theme=name)
                return
            except OSError:
                self._warn()
        self._apply(name)
