import json
import re
from datetime import datetime, timezone
from enum import Enum, IntEnum
from pathlib import Path
from uuid import uuid4

from _markdownshelf_core import LibraryDiagnostic

from .log_files import LogResult, _write_line


# 进程内的所有模块共用同一实例 ID，不使用用户名或文档库标识。
_INSTANCE_ID = str(uuid4())
# 兼容核心生成的规范 UUID 和系统未能分配 GUID 时的三段十进制回退值。
_OPERATION_ID = re.compile(
    r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9]{1,10}-[0-9]{1,20}-[0-9]{1,20}"
)


# 日志等级使用固定顺序，运行中按阈值过滤。
class Level(IntEnum):
    # 仅在开启调试时记录。
    DEBUG = 10
    # 常规生命周期和操作完成事件。
    INFO = 20
    # 可以继续运行的异常状态。
    WARNING = 30
    # 单次操作失败。
    ERROR = 40
    # 应用无法继续工作的严重故障。
    CRITICAL = 50


# Python 只接收预定义的事件，动态内容不能作为事件名。
class Event(Enum):
    # 本地主题或配置无法完整应用。
    THEME_FAILED = "theme.failed"
    # 应用初始化完成。
    APP_STARTED = "app.started"
    # 应用开始正常退出。
    APP_STOPPED = "app.stopped"
    # 一次业务操作已经开始。
    OPERATION_STARTED = "operation.started"
    # 一次业务操作正常完成。
    OPERATION_COMPLETED = "operation.completed"
    # 一次业务操作失败，具体原因由核心的配套诊断提供。
    OPERATION_FAILED = "operation.failed"


# Web 端不能指定日志等级、事件名或关联标识。
_JS_CODES = {
    "EditorReady": Level.INFO,
    "EditorLoadFailed": Level.ERROR,
    "BridgeRejected": Level.WARNING,
}


# 为应用发起的新操作生成不含业务数据的 ID，后续各层应复用该值。
def new_operation_id() -> str:
    return str(uuid4())


# 汇总同一进程的诊断，不持有文件句柄。各线程可调用，过滤使用写入前读取的等级。
class EventLogger:
    # 指向已选定的本地日志根目录，首次实际写入时创建。
    _directory: Path
    # 保存当前进程的最低记录等级。
    _level: Level

    # 接收绝对目录和初始阈值。路径或等级不符合调用契约时立即拒绝。
    def __init__(self, directory: Path, level: Level = Level.INFO) -> None:
        if not directory.is_absolute():
            raise ValueError("log.directory_not_absolute")
        self._directory = directory
        self.set_level(level)

    # 只向本地设置控制器提供实际写入目录，故障时不推测替代路径。
    @property
    def directory(self):
        return self._directory

    # 更新后续事件使用的阈值。拒绝整数和任意字符串，保留原有配置。
    def set_level(self, level: Level) -> None:
        if type(level) is not Level:
            raise TypeError("log.invalid_level")
        self._level = level

    # 提交本地枚举事件，耗时为可空的非负整数毫秒。非法输入不触发文件操作。
    def record(
        self, event: Event, *, op_id: str, level: Level = Level.INFO, elapsed_ms: int | None = None
    ) -> LogResult:
        if type(event) is not Event or type(level) is not Level:
            return LogResult.REJECTED
        return self._emit(level, "python", op_id, event.value, None, elapsed_ms)

    # 接收真实绑定返回的只读诊断，沿用异常的操作 ID，拒绝整份异常或模拟字典。
    def record_core(
        self, diagnostic: LibraryDiagnostic, *, elapsed_ms: int | None = None
    ) -> LogResult:
        if type(diagnostic) is not LibraryDiagnostic:
            return LogResult.REJECTED
        return self._emit(
            Level.ERROR, "cpp", diagnostic.op_id, "library.error", diagnostic.code, elapsed_ms
        )

    # 只接收诊断码及可选耗时，操作 ID 由应用侧传入。拒绝含额外字段的整条消息。
    def record_js(self, payload: dict, *, op_id: str) -> LogResult:
        if type(payload) is not dict or payload.keys() not in ({"code"}, {"code", "elapsed_ms"}):
            return LogResult.REJECTED
        code = payload["code"]
        if type(code) is not str or code not in _JS_CODES:
            return LogResult.REJECTED
        return self._emit(
            _JS_CODES[code], "js", op_id, "editor.diagnostic", code, payload.get("elapsed_ms")
        )

    # 固定八字段的唯一序列化入口。时间用 UTC，耗时在 JS 安全整数范围内，失败只返回状态。
    def _emit(
        self,
        level: Level,
        layer: str,
        op_id: str,
        event: str,
        code: str | None,
        elapsed_ms: int | None,
    ) -> LogResult:
        if type(op_id) is not str or not _OPERATION_ID.fullmatch(op_id):
            return LogResult.REJECTED
        if elapsed_ms is not None and (
            type(elapsed_ms) is not int or not 0 <= elapsed_ms < 2**53
        ):
            return LogResult.REJECTED
        if level < self._level:
            return LogResult.FILTERED
        timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        row = {
            "ts_utc": timestamp.replace("+00:00", "Z"),
            "level": level.name,
            "layer": layer,
            "instance_id": _INSTANCE_ID,
            "op_id": op_id,
            "event": event,
            "code": code,
            "elapsed_ms": elapsed_ms,
        }
        line = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        return _write_line(self._directory, line)
