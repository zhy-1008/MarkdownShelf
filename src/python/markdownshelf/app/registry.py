import json
import os
import stat
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator
from uuid import UUID, uuid4

from _markdownshelf_core import Library, LibraryError, LibraryLease, LibrarySession

from .profile_lock import exclusive


# 配置与磁盘库身份不一致时由调用者提示选择主库，默认不修改登记。
class IdentityConflict(Exception):
    pass


# 已解析路径的只读登记值，可传给启动控制器，不持有库资源。
@dataclass(frozen=True)
class Entry:
    # 通过核心核验的规范库 UUID。
    library_uuid: str
    # 当前机器上的绝对路径，打开时重新核对身份。
    root: Path
    # 上次成功打开时读取的库名，仅供显示。
    display_name: str
    # 最近成功开库的 UTC 毫秒，旧登记缺省为零。
    opened_at: int = 0


# 拒绝重复字段，避免两次读写之间静默丢失登记信息。
def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("registry.duplicate")
    return result


# 按实际目录比较别名，仅旧目录已不存在时允许自动重定位。访问错误保守向上传递。
def _same_root(old: Path, new: Path) -> bool | None:
    try:
        return old.samefile(new)
    except FileNotFoundError:
        return None


# 应用配置服务。每次操作独立加锁和重读，返回的可写会话由调用方负责关闭。
class LibraryRegistry:
    # 安装版和便携版各自的登记文件。
    file: Path
    # 便携版的相对路径基准，安装版为 None。
    portable: Path | None

    # 从程序绝对路径推导配置位置，缺失安装环境变量时拒绝写到当前目录。
    def __init__(self, executable: Path):
        if not executable.is_absolute():
            raise ValueError("registry.executable")
        self.portable = None
        try:
            mode = executable.with_name("portable.flag").stat().st_mode
        except FileNotFoundError:
            base = Path(os.environ.get("APPDATA", ""))
            if not base.is_absolute():
                raise OSError("registry.appdata")
            folder = base / "MarkdownShelf"
        else:
            if not stat.S_ISREG(mode):
                raise OSError("registry.portable_flag")
            self.portable = executable.parent
            folder = self.portable / "profile"
        self.file = folder / "libraries.json"

    # 校验完整记录，便携相对路径只能指向便携根内。保留原始输入供坏配置隔离。
    def _decode(self, row: dict) -> Entry:
        if not isinstance(row, dict):
            raise ValueError("registry.entry")
        key, path, name = row["uuid"], row["root"], row["display_name"]
        if any(not isinstance(v, str) or not v or "\0" in v for v in (key, path, name)):
            raise ValueError("registry.field")
        if str(UUID(key)) != key or not UUID(key).int:
            raise ValueError("registry.uuid")
        path.encode()
        name.encode()
        root = Path(path)
        if ".." in root.parts:
            raise ValueError("registry.path")
        if not root.is_absolute():
            if self.portable is None or root.anchor or not root.parts:
                raise ValueError("registry.path")
            root = self.portable / root
        opened = row.get("opened_at", 0)
        if type(opened) is not int or not 0 <= opened < 253402300800000:
            raise ValueError("registry.opened_at")
        return Entry(key, root, name, opened)

    # 读取版本化配置。无法识别的新版留在原位，损坏的旧配置独立保留。
    def _read(self) -> list[Entry]:
        try:
            data = json.loads(self.file.read_bytes(), object_pairs_hook=_unique)
            if not isinstance(data, dict) or type(data["version"]) is not int:
                raise ValueError("registry.format")
            if data["version"] != 1:
                raise OSError("registry.version")
            if not isinstance(data["libraries"], list):
                raise ValueError("registry.entries")
            entries = [self._decode(item) for item in data["libraries"]]
            if len({item.library_uuid for item in entries}) != len(entries):
                raise ValueError("registry.duplicate")
            return entries
        except FileNotFoundError:
            return []
        except (ValueError, KeyError, RecursionError):
            self.file.rename(self.file.with_suffix(f".broken-{uuid4()}.json"))
            return []

    # 在稳定文件上跨进程串行化一次读改写，不在锁内打开 SQLite。
    @contextmanager
    def _locked(self) -> Iterator[list[Entry]]:
        with exclusive(self.file.parent, 2.0) as acquired:
            if not acquired:
                raise TimeoutError("registry.busy")
            yield self._read()

    # 同目录写完并刷盘再原子替换。替换前失败只清除本次临时文件。
    def _publish(self, entries: list[Entry]) -> None:
        rows = []
        for item in entries:
            path = item.root
            if self.portable and path.is_relative_to(self.portable):
                path = path.relative_to(self.portable)
            rows.append(dict(uuid=item.library_uuid, root=str(path), display_name=item.display_name,
                             opened_at=item.opened_at))
        payload = json.dumps(dict(version=1, libraries=rows), ensure_ascii=False, indent=2)
        with tempfile.NamedTemporaryFile(dir=self.file.parent, delete=False) as stream:
            temp = Path(stream.name)
            try:
                stream.write(payload.encode())
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                os.replace(temp, self.file)
            finally:
                stream.close()
                temp.unlink(missing_ok=True)

    # 以最近成功打开为首项返回快照，不探测失联库，也不自动删除其登记。
    def recent(self) -> list[Entry]:
        with self._locked() as entries:
            return entries

    # 从最近项启动。旧路径被另一个库占用时保留原登记，要求用户主动选择。
    def open_recent(self) -> LibrarySession | None:
        entries = self.recent()
        if not entries:
            return None
        return self.open(entries[0].root, expected_uuid=entries[0].library_uuid)

    # 对已有同 UUID 的物理副本要求显式选择主库，路径复用同样拒绝静默覆盖。
    @staticmethod
    def _check(entries: list[Entry], current: Entry, choose_primary: bool) -> None:
        for old in entries:
            if old.library_uuid == current.library_uuid:
                if not choose_primary and _same_root(old.root, current.root) is False:
                    raise IdentityConflict("registry.copy")
            elif old.root == current.root and not choose_primary:
                raise IdentityConflict("registry.path_reused")

    # 先只读检查，再取得租约重验。登记提交失败时同步关闭会话并交还独占权。
    def open(self, root: Path, *, expected_uuid: str | None = None,
             choose_primary: bool = False) -> LibrarySession:
        info = Library.inspect(root).info
        if expected_uuid is not None and info.library_uuid != expected_uuid:
            raise IdentityConflict("registry.changed")
        current = Entry(info.library_uuid, info.root, info.display_name)
        self._check(self.recent(), current, choose_primary)
        # 异常退出后系统对象可能短时仍被占用。每次都重新获取完整租约，不重放开库写入。
        for delay in (0.01, 0.03, 0.06, 0):
            try:
                lease = LibraryLease.acquire(info.root)
                break
            except LibraryError as error:
                if error.code != "LibraryBusy" or not delay:
                    raise
                time.sleep(delay)
        session = Library.open(info.root, lease)
        try:
            actual = session.info
            if actual.library_uuid != current.library_uuid:
                raise IdentityConflict("registry.changed")
            current = Entry(actual.library_uuid, actual.root, actual.display_name, time.time_ns() // 1_000_000)
            with self._locked() as entries:
                self._check(entries, current, choose_primary)
                self._publish([current] + [
                    old for old in entries
                    if old.library_uuid != current.library_uuid and old.root != current.root
                ])
            return session
        except BaseException:
            session.close()
            raise
