import json
from pathlib import Path
from threading import Event, get_ident
from time import perf_counter
from uuid import UUID, uuid4

import pytest
from PySide6.QtCore import Qt, QTimer

from _markdownshelf_core import Document, Library, LibraryLease, Search, SearchQuery
from markdownshelf.jobs.search import maintain_index, query_index
from markdownshelf.jobs import JobDispatcher, JobState, Phase, Progress, QueueFull
from markdownshelf.ui.window import MainWindow


# 每项测试隔离窗口和工作线程，失败时也通知未完成的任务退出。
@pytest.fixture
def window(qtbot):
    widget = MainWindow(None)
    qtbot.addWidget(widget)
    widget.show()
    yield widget
    widget.close()


# 持续覆盖进度，验证 Qt 心跳、按钮反馈、工作线程归属和迟到完成值的丢弃。
def test_heartbeat_progress_and_late_result(window, qtbot):
    main_thread = get_ident()
    events, ticks = [], []
    ready, release, cleaned = Event(), Event(), Event()

    # 在每个信号的实际交付点记录线程和数据。
    def capture(update):
        events.append((get_ident(), update))

    # 每次超时记录真实的单调时钟。
    def tick():
        ticks.append(perf_counter())

    # 故意在收到取消后返回旧值，模拟无法及时中断的核心调用。
    def run(context):
        assert get_ident() != main_thread
        try:
            for i in range(10_001):
                context.report(Phase.PROCESS, i, 10_000)
            ready.set()
            context.wait_cancelled(3)
            release.wait(3)
            return "旧值"
        finally:
            cleaned.set()

    timer = QTimer(window)
    timer.timeout.connect(tick)
    timer.start(10)
    window.jobs.updated.connect(capture)
    ticket = window.jobs.submit(uuid4(), "整库检查", run)
    qtbot.waitUntil(lambda: ready.is_set() and len(ticks) >= 5
                    and "10000/10000" in window.statusBar().currentMessage())
    assert "整库检查" in window.statusBar().currentMessage()
    assert len(events) < 100
    qtbot.mouseClick(window.cancel_job, Qt.MouseButton.LeftButton)
    assert "取消中" in window.statusBar().currentMessage()
    assert not window.jobs.cancel(ticket)
    release.set()
    qtbot.waitUntil(lambda: window.jobs.first() is None)
    assert cleaned.is_set() and "已取消" in window.statusBar().currentMessage()
    assert all(thread == main_thread and e.value is None for thread, e in events)
    assert events[-1][1].state is JobState.CANCELLED
    print("heartbeat_max_ms", max(b - a for a, b in zip(ticks, ticks[1:])) * 1000)


# 重复测量按钮到可见状态和清理终态的延迟，保留原始时间分布，避免用机器速度决定功能断言。
def test_cancel_latency(window, qtbot):
    feedback, stopped = [], []
    ready = Event()

    # 可中断等待模拟长操作，每轮在检查点退出。
    def wait(context):
        ready.set()
        context.wait_cancelled(3)
        context.checkpoint()

    # 在实际状态信号到达且窗口更新后采样，避免把测试轮询间隔计入结果。
    def measure(update):
        if update.state is JobState.CANCELLING:
            assert "取消中" in window.statusBar().currentMessage()
            feedback.append((perf_counter() - start) * 1000)
        elif update.state is JobState.CANCELLED:
            assert "已取消" in window.statusBar().currentMessage()
            stopped.append((perf_counter() - start) * 1000)

    window.jobs.updated.connect(measure)
    for _ in range(30):
        ready.clear()
        window.jobs.submit(uuid4(), "等待", wait)
        qtbot.waitUntil(ready.is_set)
        start = perf_counter()
        qtbot.mouseClick(window.cancel_job, Qt.MouseButton.LeftButton)
        qtbot.waitUntil(lambda: window.jobs.first() is None)
    for name, values in [("feedback_ms", feedback), ("stopped_ms", stopped)]:
        assert len(values) == 30
        print(name, "p50/p95/max", *(round(sorted(values)[i], 3) for i in [14, 28, 29]))


# 同库写排队时不消耗额外线程，异库写和本库读可以越过等待项，取消排队立即释放容量。
def test_queue_limit_fifo_and_command_reuse(window, qtbot):
    jobs = JobDispatcher(window, workers=3, capacity=5)
    library, other, command = uuid4(), uuid4(), uuid4()
    started, release = Event(), Event()
    order, results = [], []
    jobs.updated.connect(results.append)

    # 第一项写操作在检查点等待，给其它任务留下并发窗口。
    def block(context):
        started.set()
        while not release.wait(0.01):
            context.checkpoint()
        order.append(1)
        return 1

    # 返回一个会记录实际执行顺序的任务。
    def record(number):
        # 仅对观察顺序的测试列表追加结果。
        def work(context):
            order.append(number)
            return number
        return work

    try:
        first = jobs.submit(library, "写入", block, write=True, command_id=command)
        jobs.submit(library, "写入", record(2), write=True)
        unused = jobs.submit(library, "等待", record(0), write=True)
        jobs.submit(other, "另一库", record(4), write=True, command_id=command)
        jobs.submit(library, "只读", record(5))
        with pytest.raises(QueueFull):
            jobs.submit(other, "超限", record(-1))
        assert jobs.submit(library, "写入", block, write=True, command_id=command) is first
        assert jobs.cancel(unused)
        jobs.submit(library, "写入", record(3), write=True)
        qtbot.waitUntil(lambda: started.is_set() and len(order) >= 2)
        assert sorted(order) == [4, 5]
        release.set()
        qtbot.waitUntil(lambda: jobs.first() is None)
        assert order[2:] == [1, 2, 3]
        assert [e.state for e in results if e.ticket is unused] == [JobState.QUEUED, JobState.CANCELLED]
        assert [e.value for e in results if e.ticket is first and e.state is JobState.COMPLETED] == [1]
        assert jobs.submit(library, "写入", block, write=True, command_id=command) is not first
        assert not jobs.cancel(first)
    finally:
        release.set()
        jobs.close()


# 两种先后顺序覆盖发布前撤回和已进入临界点时的真实成功或失败。
@pytest.mark.parametrize("outcome", ["cancel", "success", "failure"])
def test_publish_boundary(outcome, window, qtbot):
    started, release = Event(), Event()
    changes, events = [], []
    window.jobs.updated.connect(events.append)

    # 模拟最后一步，失败时不发布任何变化。
    def commit():
        started.set()
        release.wait(3)
        if outcome == "failure":
            raise OSError("敏感路径")
        changes.append(1)
        return 1

    # 在提交前或提交后等待测试线程发出取消。
    def work(context):
        if outcome == "cancel":
            started.set()
            context.wait_cancelled(3)
        return context.publish(commit)

    ticket = window.jobs.submit(uuid4(), "发布", work, write=True)
    qtbot.waitUntil(started.is_set)
    if outcome == "cancel":
        assert window.jobs.cancel(ticket)
    else:
        qtbot.waitUntil(lambda: "正在安全收尾" in window.statusBar().currentMessage())
        assert not window.cancel_job.isEnabled()
        assert not window.jobs.cancel(ticket)
    release.set()
    qtbot.waitUntil(lambda: window.jobs.first() is None)
    assert changes == ([1] if outcome == "success" else [])
    last = events[-1]
    assert last.state is {"cancel": JobState.CANCELLED, "success": JobState.COMPLETED,
                          "failure": JobState.FAILED}[outcome]
    if outcome == "failure":
        assert last.error.code == "JobFailed" and "敏感路径" not in repr(last)
        assert "失败" in window.statusBar().currentMessage()


# 用真实扩展在后台触发失败，验证跨语言字段和本地化呈现，随后仍能成功处理下一项。
def test_core_failure_then_recovery(window, qtbot, tmp_path):
    events = []
    window.jobs.updated.connect(events.append)

    # 在工作线程调用带 GIL 释放的核心入口。
    def invalid(context):
        return Library.create(tmp_path, "NUL")

    # 失败清理后仍可在同一位置创建实际文档库。
    def valid(context):
        return Library.create(tmp_path, "测试库").display_name

    library = uuid4()
    window.jobs.submit(library, "新建库", invalid, write=True)
    qtbot.waitUntil(lambda: window.jobs.first() is None)
    error = events[-1].error
    contract = Path(__file__).parents[1] / "contracts/library.v1.json"
    expected = json.loads(contract.read_text("utf-8"))["errors"]["invalid_name"]
    assert {key: getattr(error, key) for key in expected} == expected
    assert str(UUID(error.operation_id)) == error.operation_id
    assert "输入无效" in window.statusBar().currentMessage()
    assert not list(tmp_path.iterdir())
    window.jobs.submit(library, "新建库", valid, write=True)
    qtbot.waitUntil(lambda: window.jobs.first() is None)
    assert events[-1].value == "测试库"


# 关闭时丢弃排队及迟到信号，运行中的任务仍执行清理，禁止复用已关闭调度器。
def test_window_close_stops_delivery(window, qtbot):
    started, cleaned = Event(), Event()
    events = []
    window.jobs.updated.connect(events.append)

    # 保证窗口关闭时有一项真实运行中的工作。
    def running(context):
        started.set()
        try:
            context.wait_cancelled(3)
            context.checkpoint()
        finally:
            cleaned.set()

    library = uuid4()
    window.jobs.submit(library, "长任务", running, write=True)
    queued = window.jobs.submit(library, "等待", running, write=True)
    qtbot.waitUntil(started.is_set)
    count = len(events)
    assert window.close()
    window.jobs.close()
    qtbot.waitUntil(cleaned.is_set)
    qtbot.wait(40)
    assert len(events) == count and not window.jobs.cancel(queued)
    with pytest.raises(RuntimeError, match="job.closed"):
        window.jobs.submit(library, "重试", running)


# 进度计数须合法，拒绝布尔值、负数及超出总量的输入。
def test_progress_validation():
    for args in [("run", 1), (Phase.PROCESS, True), (Phase.VERIFY, -1), (Phase.PROCESS, 2, 1)]:
        with pytest.raises(ValueError, match="job.invalid_progress"):
            Progress(*args)


# 在真实重建的批次边界等待按钮取消，测量状态反馈和清理终态，旧槽持续服务。
def test_index_button_latency(window, qtbot, tmp_path):
    root = Library.create(tmp_path, "后台").root
    session = Library.open(root, LibraryLease.acquire(root))
    library = UUID(session.info.library_uuid)
    search = Search(session)
    Document(session).create("保存")
    search.rebuild()
    ready = Event()
    feedback, stopped, events = [], [], []

    # 在真实进度点等待主线程的取消事件，检查批次结束后才退出。
    def run(context):
        # 当前调用未持有会话锁，主线程可读旧槽。
        def step(progress):
            if progress.done:
                context.report(Phase.PROCESS, progress.done, progress.total)
                ready.set()
                context.wait_cancelled(3)

        return search.rebuild(context.cancel_token, step)

    # 在窗口已接收调度状态后采样，避免等待断言的轮询开销。
    def record(update):
        events.append(update)
        if update.state is JobState.CANCELLING:
            assert "取消中" in window.statusBar().currentMessage()
            feedback.append((perf_counter() - start) * 1000)
        elif update.state is JobState.CANCELLED:
            stopped.append((perf_counter() - start) * 1000)

    window.jobs.updated.connect(record)
    try:
        for _ in range(30):
            ready.clear()
            window.jobs.submit(library, "搜索索引", run)
            qtbot.waitUntil(ready.is_set)
            start = perf_counter()
            qtbot.mouseClick(window.cancel_job, Qt.MouseButton.LeftButton)
            qtbot.waitUntil(lambda: window.jobs.first() is None)
            assert events[-1].state is JobState.CANCELLED
            assert not search.needs_rebuild()
        for name, values in [("index_feedback_ms", feedback), ("index_stopped_ms", stopped)]:
            assert len(values) == 30
            print(name, "p50/p95/max", *(round(sorted(values)[i], 3) for i in (14, 28, 29)))
        window.jobs.submit(library, "搜索索引", maintain_index(session, force=True))
        qtbot.waitUntil(lambda: window.jobs.first() is None)
        assert events[-1].value.active_slot == "b"
        window.jobs.submit(library, "查询", query_index(session, SearchQuery("保存")))
        qtbot.waitUntil(lambda: window.jobs.first() is None)
        assert events[-1].value.items[0].title == "保存"
    finally:
        session.close()


# 关窗切断交付后，工作线程仍在安全边界撤销影子数据，不发布旧任务结果。
def test_close_during_index(window, qtbot, tmp_path):
    root = Library.create(tmp_path, "关窗").root
    session = Library.open(root, LibraryLease.acquire(root))
    search = Search(session)
    Document(session).create("旧索引")
    before = search.rebuild()
    ready, cleaned = Event(), Event()

    # 在 Qt 关闭时通过真实核心令牌完成清理。
    def run(context):
        # 暂停在提交首批数据之后，确保关闭发生在发布前。
        def progress(step):
            if step.done:
                ready.set()
                context.wait_cancelled(3)

        try:
            return search.rebuild(context.cancel_token, progress)
        finally:
            cleaned.set()

    try:
        window.jobs.submit(UUID(session.info.library_uuid), "索引", run)
        qtbot.waitUntil(ready.is_set)
        window.close()
        qtbot.waitUntil(cleaned.is_set)
        assert not search.needs_rebuild()
        assert search.query(SearchQuery("旧索引")).content_epoch == before.content_epoch
    finally:
        session.close()
