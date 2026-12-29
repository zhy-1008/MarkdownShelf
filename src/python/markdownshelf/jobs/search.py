from collections.abc import Callable

from _markdownshelf_core import IndexPhase, IndexProgress, LibrarySession, Search, SearchQuery

from .protocol import JobContext, Phase


# 返回持有会话的后台任务。启动时只重建缺失、过期或中断的索引，显式维护可强制重建。
def maintain_index(session: LibrarySession, *, force: bool = False) -> Callable[[JobContext], object]:
    # 重建按批次竞争核心写锁，外层以普通任务调度，使其他写请求可以在批次间执行。
    def run(context: JobContext) -> object:
        search = Search(session)
        if not force and not search.needs_rebuild():
            return None
        context.checkpoint()

        # 进度只更新线程安全快照，不在工作线程操作 Qt。
        def progress(step: IndexProgress) -> None:
            phase = Phase.PROCESS if step.phase == IndexPhase.SCAN else Phase.VERIFY
            context.report(phase, step.done, step.total)

        return search.rebuild(context.cancel_token, progress)

    return run


# 将一次只读查询关联到调度器的取消令牌，结果由主线程按票据和内容版本接收。
def query_index(session: LibrarySession, query: SearchQuery) -> Callable[[JobContext], object]:
    # 每次任务只使用当前工作线程的 SQLite 快照。
    def run(context: JobContext) -> object:
        return Search(session).query(query, context.cancel_token)

    return run
