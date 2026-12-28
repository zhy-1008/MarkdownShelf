import json
import os
import shutil
import subprocess
import sys

import pytest

import _markdownshelf_core as core
from markdownshelf.app.registry import IdentityConflict, LibraryRegistry


# 仅在独立配置目录测试，避免读写用户登记。
@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return LibraryRegistry(tmp_path / "app.exe")


# 最近选择按成功顺序维护，移动后同一身份只有一项，替换路径时不误开。
def test_move_and_recent(tmp_path, registry):
    assert registry.open_recent() is None
    a, b = [core.Library.create(tmp_path, name) for name in ("中文 📚", "B")]
    for item in (a, b, a):
        registry.open(item.root).close()
    target = a.root.rename(tmp_path / "迁移")
    registry.open(target).close()
    assert [e.root for e in registry.recent()] == [target, b.root]
    session = registry.open_recent()
    assert session.info.library_uuid == a.library_uuid
    session.close()
    target.rename(a.root)
    core.Library.create(tmp_path, target.name)
    with pytest.raises(IdentityConflict):
        registry.open_recent()
    assert registry.recent()[0].library_uuid == a.library_uuid


# 未选择主库时拒绝双副本，损坏库不改变登记，主动切换只更新同一条记录。
def test_copy_conflict_and_failure(tmp_path, registry):
    root = core.Library.create(tmp_path, "A").root
    registry.open(root).close()
    before = registry.file.read_bytes()
    copy = shutil.copytree(root, tmp_path / "B")
    with pytest.raises(IdentityConflict):
        registry.open(copy)
    with pytest.raises(core.LibraryError):
        registry.open(tmp_path)
    assert registry.file.read_bytes() == before
    registry.open(copy, choose_primary=True).close()
    assert [item.root for item in registry.recent()] == [copy]


# 模拟替换失败，验证旧文件、临时文件和会话租约的收尾。
def test_publish_failure(tmp_path, registry, monkeypatch):
    root = core.Library.create(tmp_path, "A").root
    registry.open(root).close()
    before = registry.file.read_bytes()
    other = core.Library.create(tmp_path, "B").root

    # 模拟替换时权限被撤销。
    def reject(*args):
        raise PermissionError

    monkeypatch.setattr(os, "replace", reject)
    with pytest.raises(PermissionError):
        registry.open(other)
    assert registry.file.read_bytes() == before
    assert len(list(registry.file.parent.iterdir())) == 2
    assert core.LibraryLease.acquire(other).valid


# 便携目录整体移动后仍可自动打开，外部路径保存绝对值。
def test_portable(tmp_path):
    base = tmp_path / "portable"
    base.mkdir()
    (base / "portable.flag").touch()
    registry = LibraryRegistry(base / "app.exe")
    outside = core.Library.create(tmp_path, "外部")
    registry.open(outside.root).close()
    local = core.Library.create(base, "随行")
    registry.open(local.root).close()
    rows = json.loads(registry.file.read_bytes())["libraries"]
    assert [r["root"] for r in rows] == ["随行", str(outside.root)]
    moved = base.rename(tmp_path / "新位置")
    session = LibraryRegistry(moved / "app.exe").open_recent()
    assert session.info.library_uuid == local.library_uuid
    session.close()


# 损坏配置保留原始字节，未知版本拒绝写入。
def test_corrupt_and_future(registry):
    registry.file.parent.mkdir()
    registry.file.write_bytes(b"{")
    assert registry.recent() == []
    assert next(registry.file.parent.glob("*.broken-*.json")).read_bytes() == b"{"
    registry.file.write_bytes(b'{"version":2}')
    with pytest.raises(OSError):
        registry.recent()
    assert registry.file.read_bytes() == b'{"version":2}'


# 独立解释器反复竞争读改写，最后所有 UUID 都存在。
def test_process_merge(tmp_path, registry):
    infos = [core.Library.create(tmp_path, str(i)) for i in range(4)]
    code = """
import sys
from pathlib import Path
from markdownshelf.app.registry import LibraryRegistry
root = Path(sys.argv[1])
registry = LibraryRegistry(root.parent / 'app.exe')
for _ in range(5):
    registry.open(root).close()
"""
    processes = [subprocess.Popen([sys.executable, "-c", code, info.root]) for info in infos]
    assert [p.wait(timeout=30) for p in processes] == [0] * len(infos)
    assert {e.library_uuid for e in registry.recent()} == {i.library_uuid for i in infos}
