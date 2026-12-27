import errno
import msvcrt
import os
import re
import stat
import threading
import time
from contextlib import contextmanager
from enum import Enum, auto
from pathlib import Path
from typing import BinaryIO, Iterator


# 单个日志的字节预算包括行末换行符。
MAX_BYTES = 10_000_000
# 单行最大字节数也用于故障恢复时限制尾部扫描范围。
_MAX_LINE_BYTES = 512
# 同一目录下所有实例共用这五份历史。
HISTORY_COUNT = 5
# 只管理应用生成的定长编号文件，按文件名排序即可确定新旧。
_FILE_NAME = re.compile(r"markdownshelf-([0-9]{16})\.jsonl")
# 当前进程内的各日志对象共享锁，避免线程同时竞争系统锁。
_THREAD_LOCK = threading.Lock()
# 系统锁的最长竞争等待时间，单位为秒。
_LOCK_TIMEOUT = 0.25


# 记录操作的结果。调用方可据此呈现诊断，无需再次记录日志异常。
class LogResult(Enum):
    # 一行完整记录已经写入。
    WRITTEN = auto()
    # 低于当前等级，未触碰目录。
    FILTERED = auto()
    # 调用参数不符合白名单或记录超限。
    REJECTED = auto()
    # 未在期限内获得写权限。
    BUSY = auto()
    # 无法访问目录、写入或回收历史。
    IO_ERROR = auto()


# 根据实际程序路径确定日志目录。配置不可读或不完整时抛出 OSError，防止误写工作目录。
def log_directory(executable: Path) -> Path:
    if not executable.is_absolute():
        raise ValueError("log.executable_not_absolute")
    flag = executable.with_name("portable.flag")
    try:
        mode = flag.stat().st_mode
    except FileNotFoundError:
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        if not local.is_absolute():
            raise OSError("log.local_app_data_missing")
        return local / "MarkdownShelf" / "logs"
    if not stat.S_ISREG(mode):
        raise OSError("log.invalid_portable_flag")
    return executable.parent / "profile" / "logs"


# 在稳定的独立文件上锁定第一个字节。文件关闭释放锁，进程退出后无需清除标志。
@contextmanager
def _exclusive(directory: Path) -> Iterator[bool]:
    deadline = time.monotonic() + _LOCK_TIMEOUT
    if not _THREAD_LOCK.acquire(timeout=_LOCK_TIMEOUT):
        yield False
        return
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / ".markdownshelf.lock").open("a+b", buffering=0) as lock:
            lock.seek(0)
            while True:
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as error:
                    if error.errno not in (errno.EACCES, errno.EDEADLK, errno.EAGAIN):
                        raise
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        yield False
                        return
                    time.sleep(min(0.005, remaining))
            yield True
    finally:
        _THREAD_LOCK.release()


# 向已加锁的无缓冲二进制文件追加一行。短写或磁盘错误时恢复原长度并向上报告。
def _append(stream: BinaryIO, line: bytes) -> None:
    start = stream.seek(0, os.SEEK_END)
    try:
        if stream.write(line) != len(line):
            raise OSError("log.short_write")
    except OSError:
        stream.truncate(start)
        raise


# 锁内核实最后一行。只截去应用崩溃时未写完的有界 JSON 前缀，未知内容保持原样。
def _complete_size(current: Path) -> int:
    with current.open("rb") as stream:
        size = stream.seek(0, os.SEEK_END)
        if not size:
            return 0
        stream.seek(-1, os.SEEK_END)
        if stream.read(1) == b"\n":
            return size
        # 本契约所有有效行均小于 512 字节，额外读取前一行的换行符。
        stream.seek(max(0, size - _MAX_LINE_BYTES - 1))
        tail = stream.read()
    _, separator, partial = tail.rpartition(b"\n")
    if (not separator and size > _MAX_LINE_BYTES) or not partial.startswith(b'{"ts_utc":'[:len(partial)]):
        raise OSError("log.unrecognized_tail")
    complete = size - len(partial)
    with current.open("r+b") as stream:
        stream.truncate(complete)
    return complete


# 锁内重新查找当前卷。新卷写好后才回收最旧历史，失败时撤销新卷，保留原有文件。
def _write_locked(directory: Path, line: bytes) -> None:
    files = sorted(path for path in directory.iterdir() if _FILE_NAME.fullmatch(path.name))
    if any(path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 for path in files):
        raise OSError("log.invalid_file")
    # 上次进程可能在新卷写完和回收旧卷之间退出。
    while len(files) > HISTORY_COUNT + 1:
        files[0].unlink()
        files.pop(0)
    sequence = 0
    if files:
        current = files[-1]
        if _complete_size(current) + len(line) <= MAX_BYTES:
            with current.open("r+b", buffering=0) as stream:
                _append(stream, line)
            return
        sequence = int(_FILE_NAME.fullmatch(current.name)[1])
    if sequence == 9_999_999_999_999_999:
        raise OSError("log.sequence_exhausted")
    target = directory / f"markdownshelf-{sequence + 1:016d}.jsonl"
    stream = target.open("xb", buffering=0)
    try:
        with stream:
            _append(stream, line)
        if len(files) == HISTORY_COUNT + 1:
            files[0].unlink()
    except OSError:
        target.unlink()
        raise


# 仅供日志汇总端提交已校验的单行字节串。文件系统故障转换为状态，不传播到业务调用者。
def _write_line(directory: Path, line: bytes) -> LogResult:
    if len(line) > min(_MAX_LINE_BYTES, MAX_BYTES):
        return LogResult.REJECTED
    try:
        with _exclusive(directory) as acquired:
            if not acquired:
                return LogResult.BUSY
            _write_locked(directory, line)
            return LogResult.WRITTEN
    except OSError:
        return LogResult.IO_ERROR
