import errno
import msvcrt
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


# 在稳定的独立文件上锁定第一个字节。文件关闭释放锁，进程退出后无需清除标志。
@contextmanager
def exclusive(directory: Path, timeout: float) -> Iterator[bool]:
    deadline = time.monotonic() + timeout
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
