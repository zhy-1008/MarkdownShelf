import json
import multiprocessing
import msvcrt
import stat
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import pytest

import _markdownshelf_core as core
from markdownshelf.app import log_files
from markdownshelf.app.diagnostics import Event, EventLogger, Level, new_operation_id
from markdownshelf.app.log_files import LogResult, log_directory


# 使用跨语言测试共用的版本化字段及隐私样本。
CONTRACT = json.loads(
    (Path(__file__).parents[1] / "contracts" / "diagnostics.v1.json").read_text(encoding="utf-8")
)


# 依序读取所有历史和当前卷，要求每行均为独立、完整的 UTF-8 JSON 事件。
def read_rows(directory):
    rows = []
    for path in sorted(directory.glob("markdownshelf-*.jsonl")):
        raw = path.read_bytes()
        assert raw.endswith(b"\n")
        for line in raw.decode("utf-8").splitlines():
            row = json.loads(line)
            assert list(row) == CONTRACT["fields"]
            rows.append(row)
    return rows


# 从真实绑定提取一次失败的诊断值，分别验证用户提示、核心事件与进程内关联。
def test_real_core_diagnostic_shares_operation_without_error_details(tmp_path):
    logger = EventLogger(tmp_path / "logs")
    with pytest.raises(core.LibraryError) as failure:
        core.Library.create(tmp_path, "私人正文📚:非法名称")
    error = failure.value
    diagnostic = error.diagnostic
    assert type(diagnostic) is core.LibraryDiagnostic
    assert diagnostic.op_id == str(UUID(error.operation_id))
    assert not hasattr(diagnostic, "recovery_path")
    assert not hasattr(diagnostic, "message_key")
    with pytest.raises(AttributeError):
        diagnostic.code = "private"
    assert logger.record_core(diagnostic, elapsed_ms=0) is LogResult.WRITTEN
    assert logger.record(Event.OPERATION_FAILED, op_id=error.operation_id, level=Level.ERROR) is LogResult.WRITTEN
    assert logger.record_js(CONTRACT["editor"], op_id=error.operation_id) is LogResult.WRITTEN
    native, app, web = read_rows(tmp_path / "logs")
    assert CONTRACT["library_error"].items() <= native.items()
    assert native["elapsed_ms"] == 0
    assert (app["layer"], app["event"], app["code"]) == ("python", "operation.failed", None)
    assert app["elapsed_ms"] is None
    assert web["layer"] == "js" and CONTRACT["editor"].items() <= web.items()
    assert native["op_id"] == app["op_id"] == web["op_id"] == error.operation_id
    assert native["instance_id"] == app["instance_id"] == web["instance_id"]
    assert str(UUID(native["instance_id"])) == native["instance_id"]
    assert native["ts_utc"].endswith("Z")
    assert datetime.fromisoformat(native["ts_utc"]).tzinfo == timezone.utc
    assert not list(tmp_path.glob("*.db"))


# 验证默认阈值和即时切换，非法配置保持原有阈值，过滤不触碰磁盘。
def test_thresholds_cover_all_levels(tmp_path):
    directory = tmp_path / "logs"
    logger = EventLogger(directory)
    op_id = new_operation_id()
    assert logger.record(Event.APP_STARTED, op_id=op_id, level=Level.DEBUG) is LogResult.FILTERED
    assert not directory.exists()
    with pytest.raises(TypeError):
        logger.set_level(10)
    for level in Level:
        result = logger.record(Event.APP_STARTED, op_id=op_id, level=level)
        assert result is (LogResult.WRITTEN if level >= Level.INFO else LogResult.FILTERED)
    logger.set_level(Level.DEBUG)
    assert logger.record(Event.APP_STOPPED, op_id=op_id, level=Level.DEBUG) is LogResult.WRITTEN
    logger.set_level(Level.CRITICAL)
    assert logger.record_js(CONTRACT["editor"], op_id=op_id) is LogResult.FILTERED
    assert [row["level"] for row in read_rows(directory)] == [
        "INFO", "WARNING", "ERROR", "CRITICAL", "DEBUG"
    ]


# 验证安装版与便携版的根目录选择，缺失配置或错误标识不能退回工作目录。
def test_log_directory_selection(tmp_path, monkeypatch):
    executable = tmp_path / "应用 目录" / "MarkdownShelf.exe"
    executable.parent.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert log_directory(executable) == tmp_path / "MarkdownShelf" / "logs"
    monkeypatch.delenv("LOCALAPPDATA")
    with pytest.raises(OSError):
        log_directory(executable)
    with pytest.raises(ValueError):
        log_directory(Path("MarkdownShelf.exe"))
    with pytest.raises(ValueError):
        EventLogger(Path("logs"))
    flag = executable.with_name("portable.flag")
    flag.touch()
    assert log_directory(executable) == executable.parent / "profile" / "logs"
    flag.unlink()
    flag.mkdir()
    with pytest.raises(OSError):
        log_directory(executable)


# 开启调试并跨卷检查原始字节。无论敏感内容藏在哪一层，都不可直接进入日志。
def test_private_samples_never_arrive_in_any_file(tmp_path, monkeypatch):
    monkeypatch.setattr(log_files, "MAX_BYTES", 300)
    logger = EventLogger(tmp_path, Level.DEBUG)
    op_id = new_operation_id()
    for sample in CONTRACT["private_samples"]:
        assert logger.record(sample, op_id=op_id) is LogResult.REJECTED
        assert logger.record(Event.APP_STARTED, op_id=sample) is LogResult.REJECTED
        assert logger.record(Event.APP_STARTED, op_id=op_id, level=sample) is LogResult.REJECTED
        assert logger.record_core(RuntimeError(sample)) is LogResult.REJECTED
        assert logger.record_core({"code": sample}) is LogResult.REJECTED
        assert logger.record_js({"code": sample}, op_id=op_id) is LogResult.REJECTED
        assert logger.record_js({"code": "EditorReady", "body": sample}, op_id=op_id) is LogResult.REJECTED
        assert logger.record_js({"code": "EditorReady", "elapsed_ms": sample}, op_id=op_id) is LogResult.REJECTED
        assert logger.record_js({"code": "BridgeRejected"}, op_id=op_id) is LogResult.WRITTEN
    assert len(read_rows(tmp_path)) == len(CONTRACT["private_samples"])
    for path in tmp_path.iterdir():
        raw = path.read_bytes()
        for sample in CONTRACT["private_samples"]:
            assert sample.encode() not in raw
            assert json.dumps(sample, ensure_ascii=False).encode() not in raw


# 验证 JS 类型、额外字段和注入换行不被接收。
@pytest.mark.parametrize("payload", [
    None, "EditorReady", {}, {"code": []}, {"code": "EditorReady\n"},
    {"code": "EditorReady", "op_id": "injected"},
    {"code": "EditorReady", "elapsed_ms": True},
    {"code": "EditorReady", "elapsed_ms": -1},
    {"code": "EditorReady", "elapsed_ms": 2**53},
    {"code": "EditorReady", "elapsed_ms": 1.5},
])
def test_invalid_web_messages_are_rejected(tmp_path, payload):
    assert EventLogger(tmp_path).record_js(payload, op_id=new_operation_id()) is LogResult.REJECTED
    assert not list(tmp_path.iterdir())


# 用真实大小的合法 JSON 行填充到边界，验证恰好写满后下一条才开启新卷。
def test_exact_ten_megabyte_limit(tmp_path):
    assert log_files.MAX_BYTES == 10_000_000
    logger = EventLogger(tmp_path)
    op_id = new_operation_id()
    assert logger.record(Event.APP_STARTED, op_id=op_id) is LogResult.WRITTEN
    first = next(tmp_path.glob("*.jsonl"))
    line = first.read_bytes()
    count, padding = divmod(10_000_000 - len(line), len(line))
    first.write_bytes(b" " * padding + line * count)
    assert logger.record(Event.APP_STARTED, op_id=op_id) is LogResult.WRITTEN
    assert first.stat().st_size == 10_000_000
    assert logger.record(Event.APP_STOPPED, op_id=op_id) is LogResult.WRITTEN
    assert first.stat().st_size == 10_000_000
    assert len(list(tmp_path.glob("*.jsonl"))) == 2
    assert len(read_rows(tmp_path)) == count + 2


# 缩小卷容量，验证只保留最新的六卷及其他应用的原有文件。
def test_rotation_keeps_five_histories_globally(tmp_path, monkeypatch):
    monkeypatch.setattr(log_files, "MAX_BYTES", 300)
    other = tmp_path / "markdownshelf-manual.jsonl"
    other.write_bytes(b"keep")
    logger = EventLogger(tmp_path)
    for seq in range(10):
        assert logger.record(Event.APP_STARTED, op_id=new_operation_id(), elapsed_ms=seq) is LogResult.WRITTEN
    assert other.read_bytes() == b"keep"
    other.unlink()
    assert len(list(tmp_path.glob("*.jsonl"))) == 6
    assert [row["elapsed_ms"] for row in read_rows(tmp_path)] == list(range(4, 10))
    monkeypatch.setattr(log_files, "MAX_BYTES", 10)
    assert logger.record(Event.APP_STARTED, op_id=new_operation_id()) is LogResult.REJECTED


# 子进程通过两个线程交叉写入独立序号。同步起点后必须完整写入，失败通过进程退出码报告。
def write_from_process(directory, barrier, start):
    log_files.MAX_BYTES = 3_000
    logger = EventLogger(directory)

    # 每一个序号对应唯一操作，验证线程间共用日志对象。
    def write_one(seq):
        return logger.record(Event.OPERATION_COMPLETED, op_id=new_operation_id(), elapsed_ms=seq)

    barrier.wait(timeout=15)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(write_one, range(start, start + 24))) == [LogResult.WRITTEN] * 24


# 两个独立解释器在同一目录跨卷写入，核对实例、序号、字节上限及完整行。
def test_process_and_thread_rotation(tmp_path):
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    children = [
        context.Process(target=write_from_process, args=(tmp_path, barrier, start))
        for start in (0, 24)
    ]
    for child in children:
        child.start()
    try:
        for child in children:
            child.join(timeout=25)
            assert child.exitcode == 0
    finally:
        for child in children:
            if child.is_alive():
                child.terminate()
                child.join(timeout=5)
            child.close()
    files = list(tmp_path.glob("*.jsonl"))
    assert 2 <= len(files) <= 6
    assert all(path.stat().st_size <= 3_000 for path in files)
    rows = read_rows(tmp_path)
    assert sorted(row["elapsed_ms"] for row in rows) == list(range(48))
    assert len({row["instance_id"] for row in rows}) == 2
    assert len({row["op_id"] for row in rows}) == 48


# 锁冲突必须有界返回，外部锁释放后同一对象再次记录成功。
def test_busy_lock_is_released(tmp_path, monkeypatch):
    monkeypatch.setattr(log_files, "_LOCK_TIMEOUT", 0.03)
    logger = EventLogger(tmp_path)
    with (tmp_path / ".markdownshelf.lock").open("w+b") as blocker:
        msvcrt.locking(blocker.fileno(), msvcrt.LK_NBLCK, 1)
        assert logger.record(Event.APP_STARTED, op_id=new_operation_id()) is LogResult.BUSY
    assert logger.record(Event.APP_STARTED, op_id=new_operation_id()) is LogResult.WRITTEN


# 对当前卷施加真实只读属性，诊断失败不改变异常、已有日志和原有文件夹库。
def test_read_only_log_does_not_change_business_result(tmp_path):
    library = core.Library.create(tmp_path, "私有目录")
    directory = tmp_path / "logs"
    logger = EventLogger(directory)
    assert logger.record(Event.APP_STARTED, op_id=new_operation_id()) is LogResult.WRITTEN
    current = next(directory.glob("*.jsonl"))
    before = current.read_bytes()
    current.chmod(stat.S_IREAD)
    try:
        with pytest.raises(core.LibraryError) as failure:
            core.Library.create(tmp_path, "私有目录")
        assert logger.record_core(failure.value.diagnostic) is LogResult.IO_ERROR
        assert failure.value.code == "InvalidInput"
        assert core.Library.inspect(library.root).info.library_uuid == library.library_uuid
        assert current.read_bytes() == before
    finally:
        current.chmod(stat.S_IWRITE)
    assert logger.record_core(failure.value.diagnostic) is LogResult.WRITTEN


# 模拟磁盘只接收前几个字节，确保本次残行回滚，原有整行保留并可重试。
def test_short_write_restores_previous_length(tmp_path, monkeypatch):
    logger = EventLogger(tmp_path)
    assert logger.record(Event.APP_STARTED, op_id=new_operation_id()) is LogResult.WRITTEN
    current = next(tmp_path.glob("*.jsonl"))
    before = current.read_bytes()
    append = log_files._append

    # 替换实际流的单次写操作，保留原始定位及截断行为。
    def partial_append(stream, line):
        limited = Mock(wraps=stream)
        # 将真实落盘长度限制在七字节。
        def write_prefix(data):
            return stream.write(data[:7])

        limited.write.side_effect = write_prefix
        append(limited, line)

    with monkeypatch.context() as injected:
        injected.setattr(log_files, "_append", partial_append)
        assert logger.record(Event.APP_STOPPED, op_id=new_operation_id()) is LogResult.IO_ERROR
    assert current.read_bytes() == before
    assert logger.record(Event.APP_STOPPED, op_id=new_operation_id()) is LogResult.WRITTEN
    assert len(read_rows(tmp_path)) == 2


# 模拟持锁进程写到一半退出，下一位写者只清理未完成的尾行，未知尾部则保持原样。
def test_interrupted_last_record_is_repaired(tmp_path):
    logger = EventLogger(tmp_path)
    assert logger.record(Event.APP_STARTED, op_id=new_operation_id()) is LogResult.WRITTEN
    current = next(tmp_path.glob("*.jsonl"))
    with current.open("ab") as stream:
        stream.write(b'{"ts_utc":"2026-12')
    assert logger.record(Event.APP_STOPPED, op_id=new_operation_id()) is LogResult.WRITTEN
    assert [row["event"] for row in read_rows(tmp_path)] == ["app.started", "app.stopped"]
    with current.open("ab") as stream:
        stream.write(b"unknown")
    before = current.read_bytes()
    assert logger.record(Event.APP_STOPPED, op_id=new_operation_id()) is LogResult.IO_ERROR
    assert current.read_bytes() == before


# 已有硬链接可能映射到其他应用文件，拒绝在此文件上追加或截断。
def test_hard_link_target_is_preserved(tmp_path):
    original = tmp_path / "原始内容.txt"
    original.write_bytes(b"keep")
    alias = tmp_path / "markdownshelf-0000000000000001.jsonl"
    alias.hardlink_to(original)
    assert EventLogger(tmp_path).record(Event.APP_STARTED, op_id=new_operation_id()) is LogResult.IO_ERROR
    assert original.read_bytes() == alias.read_bytes() == b"keep"


# 在 Windows 中打开最旧历史以拒绝删除，验证新卷被撤销，解除占用后重试成功。
def test_rotation_failure_preserves_the_previous_six_files(tmp_path, monkeypatch):
    monkeypatch.setattr(log_files, "MAX_BYTES", 300)
    logger = EventLogger(tmp_path)
    for seq in range(6):
        assert logger.record(Event.APP_STARTED, op_id=new_operation_id(), elapsed_ms=seq) is LogResult.WRITTEN
    before = {p: p.read_bytes() for p in tmp_path.glob("*.jsonl")}
    with min(before).open("rb"):
        assert logger.record(Event.APP_STOPPED, op_id=new_operation_id()) is LogResult.IO_ERROR
    assert before == {p: p.read_bytes() for p in tmp_path.glob("*.jsonl")}
    assert logger.record(Event.APP_STOPPED, op_id=new_operation_id()) is LogResult.WRITTEN
    assert len(read_rows(tmp_path)) == 6
