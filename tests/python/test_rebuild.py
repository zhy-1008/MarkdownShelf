import json
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest

import _markdownshelf_core as core
from markdownshelf.jobs import JobContext
from markdownshelf.jobs.search import maintain_index, query_index


SAMPLE = json.loads((Path(__file__).parents[1] / "contracts/rebuild.v1.json").read_bytes())


# 真实首建场景，初始库无活动槽。
@pytest.fixture
def opened(tmp_path):
    root = core.Library.create(tmp_path, "索引").root
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        with closing(sqlite3.connect(root / "library.db", isolation_level=None)) as db:
            yield session, core.Search(session), core.Document(session), db
    finally:
        session.close()


# Python 的 SQLite 无需加载分词器即可检查元数据和持久任务标记。
def state(db):
    slot, version, epoch = db.execute(
        "SELECT active_fts_slot,search_index_version,content_epoch FROM library_meta"
    ).fetchone()
    tables = db.execute("SELECT name FROM sqlite_schema WHERE name IN ('search_fts_a','search_fts_b')").fetchall()
    assert tables == ([(f"search_fts_{slot}",)] if slot else [])
    assert not db.execute("SELECT * FROM search_rebuild").fetchall()
    assert not db.execute("SELECT * FROM search_rebuild_changes").fetchall()
    return slot, version, epoch


# 在工作线程的两个安全边界暂停，从另一线程改正文、路径、标签和新建文档。
def test_concurrent_replay(opened):
    session, search, docs, db = opened
    tree = core.Taxonomy(session)
    category = tree.create_category("C++").uuid
    tag = tree.create_tag("Old").uuid
    a = docs.create("item", category, [tag]).uuid
    for i in range(129):
        docs.create(f"sample{i}")
    assert search.needs_rebuild()
    first = search.rebuild()
    assert first.documents == 130 and first.active_slot == SAMPLE["slots"][0]
    scan, go, replay, again = (Event() for _ in range(4))
    updates = []

    # 进度为自有值，回调可以安全等候其他线程操作会话。
    def checkpoint(step):
        updates.append(step)
        if step.phase == core.IndexPhase.SCAN and step.done == 128:
            scan.set()
            assert go.wait(10)
        if step.phase == core.IndexPhase.CATCH_UP and not replay.is_set():
            replay.set()
            assert again.wait(10)

    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(search.rebuild, None, checkpoint)
        try:
            assert scan.wait(10)
            with pytest.raises(core.LibraryError) as busy:
                core.Search(session).rebuild()
            assert busy.value.code == SAMPLE["busy"]
            tree.rename_category(category, "New")
            tree.rename_tag(tag, "Tag")
            docs.save(a, 1, "interim", "manual", core.EditToken(str(uuid4()), 1))
            docs.create("late")
            assert search.query(core.SearchQuery("New Tag interim")).items[0].uuid == a
            go.set()
            assert replay.wait(10)
            docs.save(a, 2, "final", "auto", core.EditToken(str(uuid4()), 2))
        finally:
            go.set()
            again.set()
        second = pending.result()
    assert second.documents == 131 and second.replayed == 3
    assert updates[0].total == 130 and updates[-1].phase == core.IndexPhase.VERIFY
    assert not second.cleanup_pending and second.publish_ms >= 0
    assert state(db) == (SAMPLE["slots"][1], SAMPLE["version"], second.content_epoch)
    assert not search.query(core.SearchQuery("interim")).items
    assert search.query(core.SearchQuery("New Tag final")).items[0].uuid == a
    assert search.query(core.SearchQuery("late")).items
    assert search.rebuild().active_slot == SAMPLE["slots"][2]


# 首建取消与已有活动槽时取消，均不能留下半张影子表、标记或错误版本。
@pytest.mark.parametrize("existing", [False, True])
def test_cancel_and_failure(opened, existing):
    _, search, docs, db = opened
    docs.create("kept")
    if existing:
        search.rebuild()
    before = state(db)
    for phase in (None, core.IndexPhase.SCAN, core.IndexPhase.VERIFY):
        stop = core.CancelToken()
        if phase is None:
            stop.cancel()

        # 分别在初扫提交和切换前请求中止。
        def cancel(step):
            if step.phase == phase and (step.done or phase == core.IndexPhase.VERIFY):
                assert stop.cancel()

        with pytest.raises(core.LibraryError) as cancelled:
            search.rebuild(stop, cancel)
        assert cancelled.value.code == SAMPLE["cancelled"]
        assert state(db) == before

    # 业务回调本身失败也应撤销本轮持久状态。
    def fail(_):
        raise ValueError("进度故障")

    with pytest.raises(ValueError, match="进度故障"):
        search.rebuild(progress_sink=fail)
    assert state(db) == before
    db.execute("CREATE TRIGGER fail BEFORE UPDATE OF content_epoch ON library_meta "
               "BEGIN SELECT raise(ABORT,'fail'); END")
    with pytest.raises(core.LibraryError) as failed:
        search.rebuild()
    assert failed.value.code == SAMPLE["rollback"] and state(db) == before
    if existing:
        assert len(search.query(core.SearchQuery("kept")).items) == 1
    db.execute("DROP TRIGGER fail")
    token = core.CancelToken()
    assert search.rebuild(token).documents == 1
    assert token.publishing and not token.cancel()
    assert not search.needs_rebuild()


# 末次核验发现更多写入应继续追补。无业务日志的意外缺行必须拒绝发布。
def test_barrier_and_integrity(opened):
    _, search, docs, db = opened
    docs.create("before")
    first = search.rebuild()
    called = []

    # 此时刚读到空变更集，事务尚未取得最终写入权。
    def race(step):
        if step.phase == core.IndexPhase.VERIFY and not called:
            called.append(docs.create("after").uuid)

    report = search.rebuild(progress_sink=race)
    assert report.documents == 2 and report.replayed == 1
    assert report.content_epoch == first.content_epoch + 2
    assert search.query(core.SearchQuery("after")).items[0].uuid == called[0]

    # 仅在隔离库模拟绕开正常维护的异常，验证文档集合与影子行校验。
    def damage(step):
        if step.phase == core.IndexPhase.VERIFY:
            db.execute("UPDATE documents SET deleted_at=1 WHERE id=1")

    with pytest.raises(core.LibraryError) as damaged:
        search.rebuild(progress_sink=damage)
    assert damaged.value.code == SAMPLE["rollback"]
    db.execute("UPDATE documents SET deleted_at=NULL")
    assert state(db)[0] == report.active_slot


# 旧分词版本拒绝关键词查询，独立筛选仍可用。首建不能错误回收同名普通表。
def test_incompatible_version_and_slot_guard(opened):
    _, search, docs, db = opened
    doc = docs.create("version")
    db.execute("CREATE TABLE search_fts_a(value TEXT DEFAULT 'USING fts5(')")
    db.execute("INSERT INTO search_fts_a VALUES('kept')")
    with pytest.raises(core.LibraryError) as invalid:
        search.rebuild()
    assert invalid.value.message_key == "search.invalid_table"
    assert db.execute("SELECT * FROM search_fts_a").fetchall() == [("kept",)]
    db.execute("DROP TABLE search_fts_a")
    search.rebuild()
    db.execute("UPDATE library_meta SET search_index_version=99")
    assert search.needs_rebuild()
    with pytest.raises(core.LibraryError) as pending:
        search.query(core.SearchQuery("version"))
    assert pending.value.message_key == "search.index_required"
    assert search.query().items[0].uuid == doc.uuid
    assert search.rebuild().active_slot == "b"
    assert search.query(core.SearchQuery("version")).items[0].uuid == doc.uuid
    assert not search.needs_rebuild()


# 子进程在真实批次提交后立即终止，重开时由启动任务保留旧槽并重新构建。
def test_restart_interrupted(tmp_path):
    root = core.Library.create(tmp_path, "中断").root
    code = """
import os, sys
from pathlib import Path
import _markdownshelf_core as core
root = Path(sys.argv[1])
session = core.Library.open(root, core.LibraryLease.acquire(root))
search = core.Search(session)
docs = core.Document(session)
docs.create("old")
search.rebuild()

# 在下一轮扫描后写入追补再终止，跳过清理路径。
def stop(step):
    if step.done:
        docs.create("next")
        os._exit(23)

search.rebuild(progress_sink=stop)
"""
    child = subprocess.run([sys.executable, "-c", code, str(root)], timeout=30)
    assert child.returncode == 23
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        search = core.Search(session)
        assert search.needs_rebuild()
        assert query_index(session, core.SearchQuery("next"))(JobContext()).items
        context = JobContext()
        report = maintain_index(session)(context)
        assert report.documents == 2 and not search.needs_rebuild()
        assert not context._cancel()
        assert maintain_index(session)(JobContext()) is None
        with closing(sqlite3.connect(root / "library.db")) as db:
            assert state(db)[0] == "b"
    finally:
        session.close()
