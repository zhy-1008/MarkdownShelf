from contextlib import closing
from pathlib import Path
import json
import sqlite3
from uuid import uuid4

import pytest
import _markdownshelf_core as core


# 使用与真实编辑器相同的动态 GIF。
DATA = (Path(__file__).parents[2] / "src/editor/src/sample.gif").read_bytes()
SPEC = json.loads((Path(__file__).parents[1] / "contracts/assets.v1.json").read_bytes())


# 取得真实独占租约，每次调用创建独立会话。
def opened(root):
    return core.Library.open(root, core.LibraryLease.acquire(root))


# 发布后尚未提交、草稿先提交和清理中断均应可重开。未知文件保持不变。
def test_asset_recovery(tmp_path):
    root = core.Library.create(tmp_path, "图片").root
    session = opened(root)
    job = str(uuid4())
    service = core.Asset(session)
    orphan = service.stage(DATA, job)
    path = root / "assets" / (orphan.uuid + ".gif")
    assert path.read_bytes() == DATA
    unknown = path.parent / "保留.gif"
    unknown.write_bytes(DATA)
    session.close()
    session = opened(root)
    try:
        assert not path.exists() and unknown.read_bytes() == DATA
        docs, assets = core.Document(session), core.Asset(session)
        key = docs.create("测试").uuid
        ref = assets.stage(DATA, job)
        assert ref.uri == SPEC["prefix"] + ref.uuid
        token = core.EditToken(job, 2)
        body = f"![原图]({ref.uri})"
        with pytest.raises(core.LibraryError):
            docs.put_draft(key, 1, token, body, json.dumps(SPEC["viewport"]))
        assert not docs.list_drafts()
        docs.put_draft(key, 1, token, body, json.dumps(SPEC["viewport"]), [ref.lease_id])
        assert assets.read(ref.uuid) == ("image/gif", DATA)
        assets.release_job(job)
        assert docs.get(key).body_md == ""
        # 模拟草稿已提交而意图文件尚未移除的异常退出。
        import hashlib
        intent = root / "assets/.staging" / (ref.uuid + ".gif.intent")
        intent.write_bytes("\n".join((session.info.library_uuid, ref.uuid + ".gif",
                                      hashlib.sha256(DATA).hexdigest(), str(len(DATA)))).encode())
    finally:
        session.close()
    session = opened(root)
    try:
        assets, docs = core.Asset(session), core.Document(session)
        assert not intent.exists()
        docs.resolve_draft(key, token, "copy", 1)
        assert assets.read(ref.uuid)[1] == DATA
        with closing(sqlite3.connect(root / "library.db", isolation_level=None)) as db:
            assert db.execute("SELECT count(*) FROM draft_assets").fetchone() == (0,)
            db.execute("UPDATE documents SET deleted_at=1 WHERE id=2")
            db.execute("INSERT INTO document_versions VALUES(1,1,1,'t',?,'','manual',1,1)", (body,))
            db.execute("INSERT INTO version_assets SELECT 1,id FROM assets")
            assets.collect()
            assert assets.read(ref.uuid)[1] == DATA
            db.execute("DELETE FROM document_assets")
            assets.collect()
            assert assets.read(ref.uuid)[1] == DATA
            db.execute("DELETE FROM version_assets")
            db.execute("CREATE TRIGGER stop BEFORE DELETE ON asset_gc BEGIN SELECT raise(ABORT,'fail'); END")
            with pytest.raises(core.LibraryError):
                assets.collect()
            assert db.execute("SELECT count(*) FROM asset_gc").fetchone() == (1,)
            db.execute("DROP TRIGGER stop")
    finally:
        session.close()
    session = opened(root)
    try:
        assert core.Asset(session).collect() == 0 and unknown.read_bytes() == DATA
    finally:
        session.close()


# 同一文件被替换时禁止读取、提交和误删，恢复原字节后可重试。
def test_asset_integrity(tmp_path):
    root = core.Library.create(tmp_path, "校验").root
    session = opened(root)
    try:
        job = str(uuid4())
        assets = core.Asset(session)
        ref = assets.stage(DATA, job)
        file = root / "assets" / (ref.uuid + ".gif")
        file.write_bytes(b"x" * len(DATA))
        with pytest.raises(core.LibraryError):
            assets.read(ref.uuid, job)
        with pytest.raises(core.LibraryError):
            assets.read("../library.db", job)
        with pytest.raises(core.LibraryError):
            assets.stage(b"GIF89a", job)
        assets.release_job(job)
        assert file.exists() and assets.collect() == 1
        file.write_bytes(DATA)
        assert assets.collect() == 0 and not file.exists()
    finally:
        session.close()
