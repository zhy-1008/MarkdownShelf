from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from threading import Event, Lock
from uuid import UUID

from _markdownshelf_core import CancelToken


# 由主线程发布的任务状态，终态只发布一次。
class JobState(Enum):
    # 尚未分配工作线程。
    QUEUED = auto()
    # 已交给工作线程。
    RUNNING = auto()
    # 已请求取消，等待安全检查点和资源清理。
    CANCELLING = auto()
    # 已进入不可中止的最终提交或发布。
    FINISHING = auto()
    # 任务正常完成，结果可用。
    COMPLETED = auto()
    # 工作线程已处理失败，错误可用。
    FAILED = auto()
    # 未执行或已中止，旧结果不再分发。
    CANCELLED = auto()


# 阶段名称由界面本地化，禁止工作线程发送任意状态文本。
class Phase(Enum):
    # 准备输入。
    PREPARE = auto()
    # 按批次处理输入。
    PROCESS = auto()
    # 核对处理结果。
    VERIFY = auto()
    # 执行最终提交。
    PUBLISH = auto()


# 不可变进度快照，由工作线程覆盖，Qt 定时读取。
@dataclass(frozen=True)
class Progress:
    # 当前处理阶段。
    phase: Phase = Phase.PREPARE
    # 本阶段处理完的数量。
    done: int = 0
    # 总数量未知时为空。
    total: int | None = None

    # 拒绝负数、布尔计数、越界计数和非枚举阶段。
    def __post_init__(self) -> None:
        if (
            not isinstance(self.phase, Phase) or type(self.done) is not int or self.done < 0
            or self.total is not None and (type(self.total) is not int or self.total < self.done)
        ):
            raise ValueError("job.invalid_progress")


# 窗口持有的不可变票据，按实例区分重用命令号的前后两次操作。
@dataclass(frozen=True, eq=False)
class JobTicket:
    # 目标库的稳定标识。
    library_uuid: UUID
    # 同库内在途命令的去重键。
    command_id: UUID
    # 控制器提供的简体中文任务范围，不包含正文和搜索词。
    scope: str
    # 为真时占用该库唯一的写位置。
    write: bool


# 不带异常文本或回溯的只读错误，允许主线程按码呈现。
@dataclass(frozen=True)
class JobError:
    # 核心错误码或通用任务错误码。
    code: str
    # 本地化消息键。
    message_key: str
    # 核心判定该操作能否重试。
    retryable: bool
    # 关联核心诊断或本次命令。
    operation_id: str


# Qt 主线程交付的单次事件，接收方按票据身份过滤已更换的请求。
@dataclass(frozen=True)
class JobUpdate:
    # 标识这次执行。
    ticket: JobTicket
    # 当前任务状态。
    state: JobState
    # 最新有效计数，终态同样保留。
    progress: Progress
    # 仅成功时可用的业务值，禁止传递连接和控件。
    value: object = None
    # 仅失败时携带结构化原因。
    error: JobError | None = None


# 仅用于控制流，由调度器捕获，业务层可在展开栈时释放资源。
class Cancelled(Exception):
    pass


# 调度器拥有的跨线程取消令牌和进度槽。每次执行只允许一个工作线程写入。
class JobContext:
    # 与工作线程的 C++ 搜索或重建共享。核心提交和主线程取消竞争同一原子状态。
    cancel_token: CancelToken
    # 供可中断操作等待的取消通知。
    _stop: Event
    # 串行化请求取消、更新快照和进入最终提交的判定。
    _lock: Lock
    # 最近一次合法进度，历史快照不排队。
    _progress: Progress
    # 一旦进入最终提交，取消不再覆盖真实结果。
    _publishing: bool

    # 为单次任务建立独立的取消信号和进度位置。
    def __init__(self) -> None:
        self.cancel_token = CancelToken()
        self._stop = Event()
        self._lock = Lock()
        self._progress = Progress()
        self._publishing = False

    # 工作线程可在批次之间检查，取消时抛出内部异常以触发正常清理。
    def checkpoint(self) -> None:
        if self._stop.is_set():
            raise Cancelled

    # 可中断等待至多指定秒数，返回是否已收到取消。
    def wait_cancelled(self, seconds: float) -> bool:
        return self._stop.wait(seconds)

    # 只在可中止阶段接收进度，已取消时停止后续批次。
    def report(self, phase: Phase, done: int, total: int | None = None) -> None:
        progress = Progress(phase, done, total)
        with self._lock:
            self.checkpoint()
            if self._publishing:
                raise RuntimeError("job.already_publishing")
            self._progress = progress

    # 传输核心自行检查原子令牌。取消时停止更新进度，允许其返回已提交范围。
    def transfer_progress(self, done: int, total: int) -> None:
        with self._lock:
            if not self._stop.is_set():
                self._progress = Progress(Phase.PROCESS, done, total)

    # 把最后一次不可撤销操作作为返回值交给调度器。锁外执行，异常仍按失败交付。
    def publish(self, action: Callable[[], object]) -> object:
        with self._lock:
            self.checkpoint()
            if self._publishing:
                raise RuntimeError("job.already_publishing")
            self._publishing = True
            self._progress = Progress(Phase.PUBLISH)
        return action()

    # 主线程尝试取消，进入提交后返回假，避免将已发布的数据报为取消。
    def _cancel(self) -> bool:
        with self._lock:
            if self._publishing or self._stop.is_set() or not self.cancel_token.cancel():
                return False
            self._stop.set()
            return True

    # 在同一临界区内读取状态及进度，避免界面出现互相矛盾的组合。
    def _snapshot(self) -> tuple[JobState, Progress]:
        with self._lock:
            if self.cancel_token.publishing:
                return JobState.FINISHING, Progress(Phase.PUBLISH)
            if self._publishing:
                return JobState.FINISHING, self._progress
            if self._stop.is_set():
                return JobState.CANCELLING, self._progress
            return JobState.RUNNING, self._progress
