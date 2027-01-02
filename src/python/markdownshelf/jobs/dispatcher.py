from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from uuid import UUID, uuid4

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from _markdownshelf_core import LibraryError, TransferReport

from .protocol import Cancelled, JobContext, JobError, JobState, JobTicket, JobUpdate, Progress


# 队列满时同步拒绝提交，调用方决定是否合并或稍后重试。
class QueueFull(Exception):
    pass


# 主线程私有的任务记录。在线程启动后由执行器持有工作函数直至返回。
@dataclass
class _Job:
    # 提交时捕获的工作函数，不得访问窗口或跨线程借用数据库连接。
    work: Callable[[JobContext], object]
    # 唯一与工作线程共享的可变协议对象。
    context: JobContext
    # 已经交付给界面的状态，避免重复发送相同快照。
    last: JobUpdate
    # 未启动时为空，执行完毕后由主线程回收。
    future: Future[JobUpdate] | None = None


# 在线程池里只处理值对象。把核心错误转成有限字段，禁止把异常栈传给窗口。
def _execute(ticket: JobTicket, context: JobContext, work: Callable[[JobContext], object]) -> JobUpdate:
    try:
        context.checkpoint()
        value = work(context)
        return JobUpdate(ticket, JobState.COMPLETED, context._snapshot()[1], value)
    except Cancelled:
        return JobUpdate(ticket, JobState.CANCELLED, context._snapshot()[1])
    except LibraryError as exc:
        if exc.code == "Cancelled":
            return JobUpdate(ticket, JobState.CANCELLED, context._snapshot()[1])
        error = JobError(exc.code, exc.message_key, exc.retryable, exc.operation_id)
    except Exception:
        error = JobError("JobFailed", "job.failed", False, str(ticket.command_id))
    return JobUpdate(ticket, JobState.FAILED, context._snapshot()[1], error=error)


# 窗口拥有的调度器，所有公开操作和信号都在 Qt 主线程，关闭后不可重用。
class JobDispatcher(QObject):
    # 发送有类型的 JobUpdate，终态之前的密集更新会合并。
    updated = Signal(object)
    # 活跃任务按提交顺序存放，包含排队中和已占用线程的记录。
    _jobs: dict[JobTicket, _Job]
    # 线程池仅接收已取得并发名额的任务。
    _pool: ThreadPoolExecutor
    # 限制已启动但未交付终态的任务数量。
    _workers: int
    # 限制在途总量，包括在同库写入前等待的任务。
    _capacity: int
    # 仅在有任务时从 Qt 事件循环收取进度和结果。
    _timer: QTimer
    # 阻止关闭后入队和重入交付。
    _closed: bool

    # 设置并发度和总容量，两者都必须是正整数。调用者须在窗口关闭时调用 close。
    def __init__(self, parent: QObject, *, workers: int = 4, capacity: int = 32) -> None:
        self._require_main_thread()
        super().__init__(parent)
        if any(type(n) is not int or n < 1 for n in (workers, capacity)):
            raise ValueError("job.invalid_limit")
        self._jobs = {}
        self._workers = workers
        self._capacity = capacity
        self._closed = False
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="shelf")
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._poll)

    # 防止后台线程直接操作任务表或定时器。
    @staticmethod
    def _require_main_thread() -> None:
        if not QThread.isMainThread():
            raise RuntimeError("job.wrong_thread")

    # 使用同库命令号复用在途票据。容量不足时拒绝新工作，不阻塞调用者。
    def submit(
        self, library_uuid: UUID, scope: str, work: Callable[[JobContext], object],
        *, write: bool = False, command_id: UUID | None = None,
    ) -> JobTicket:
        self._require_main_thread()
        if self._closed:
            raise RuntimeError("job.closed")
        if (
            not isinstance(library_uuid, UUID) or not callable(work) or type(write) is not bool
            or not isinstance(scope, str) or not scope.strip()
            or command_id is not None and not isinstance(command_id, UUID)
        ):
            raise ValueError("job.invalid_input")
        for ticket in self._jobs:
            if ticket.library_uuid == library_uuid and ticket.command_id == command_id:
                if ticket.write != write:
                    raise ValueError("job.command_conflict")
                return ticket
        if len(self._jobs) >= self._capacity:
            raise QueueFull("job.queue_full")
        ticket = JobTicket(library_uuid, command_id or uuid4(), scope, write)
        queued = JobUpdate(ticket, JobState.QUEUED, Progress())
        self._jobs[ticket] = _Job(work, JobContext(), queued)
        if not self._timer.isActive():
            self._timer.start()
        self.updated.emit(queued)
        return ticket

    # 取最早在途任务的最近快照，供窗口在前一项结束后切换取消目标。
    def first(self) -> JobUpdate | None:
        self._require_main_thread()
        return next((job.last for job in self._jobs.values()), None)

    # 排队任务立刻撤回，运行任务先通知再等待清理，过期票据和最终提交无法取消。
    def cancel(self, ticket: JobTicket) -> bool:
        self._require_main_thread()
        job = self._jobs.get(ticket)
        if job is None or not job.context._cancel():
            return False
        state, progress = job.context._snapshot()
        if job.future is None:
            del self._jobs[ticket]
            state = JobState.CANCELLED
        job.last = JobUpdate(ticket, state, progress)
        self.updated.emit(job.last)
        return True

    # 先收取已完成的工作，再按剩余名额和同库写入顺序启动。信号槽可同步取消或关闭。
    def _poll(self) -> None:
        for ticket, job in list(self._jobs.items()):
            if ticket not in self._jobs or job.future is None:
                continue
            state, progress = job.context._snapshot()
            if job.future.done():
                result = job.future.result()
                del self._jobs[ticket]
                if state is JobState.CANCELLING:
                    # 导入可能已有持久化的连通组，保留精确报告，普通任务仍丢弃迟到结果。
                    if not isinstance(result.value, TransferReport):
                        result = JobUpdate(ticket, JobState.CANCELLED, progress)
                self.updated.emit(result)
            elif (state, progress) != (job.last.state, job.last.progress):
                job.last = JobUpdate(ticket, state, progress)
                self.updated.emit(job.last)

        running = [t for t, j in self._jobs.items() if j.future is not None]
        writers = {t.library_uuid for t in running if t.write}
        for ticket, job in list(self._jobs.items()):
            if len(running) >= self._workers:
                break
            if ticket not in self._jobs or job.future is not None:
                continue
            if ticket.write:
                if ticket.library_uuid in writers:
                    continue
                writers.add(ticket.library_uuid)
            running.append(ticket)
            job.future = self._pool.submit(_execute, ticket, job.context, job.work)
            job.last = JobUpdate(ticket, JobState.RUNNING, Progress())
            self.updated.emit(job.last)
        if not self._jobs:
            self._timer.stop()

    # 立即停止投递，后台通过检查点退出或完成已开始的发布，工作线程不持有 Qt 回调。
    def close(self) -> None:
        self._require_main_thread()
        if self._closed:
            return
        self._closed = True
        self._timer.stop()
        for job in self._jobs.values():
            job.context._cancel()
        self._jobs.clear()
        self._pool.shutdown(wait=False, cancel_futures=True)
