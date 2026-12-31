import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

import pytest

import _markdownshelf_core as core


# 收藏列表和批量错误的版本化契约。
FAVORITES = json.loads((Path(__file__).parents[1] / "contracts/favorites.v1.json").read_bytes())
RECENT = json.loads((Path(__file__).parents[1] / "contracts/recent.v1.json").read_bytes())


# 读取、保存与实际打开相互独立，重开后验证时间、显式排序和重复键分页。
def test_recent_reopen(tmp_path):
    root = core.Library.create(tmp_path, "阅读").root
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    query = core.ListQuery(RECENT["scope"])
    assert [query.sort.field, query.sort.direction] == RECENT["sort"]
    try:
        docs = core.Document(session)
        a, b, c, unread = [docs.create(title).uuid for title in "abcd"]
        docs.save(a, 1, "预览", "manual", core.EditToken(str(uuid4()), 1))
        assert docs.get(a).last_read_at is None and not docs.list(query).items
        record = docs.mark_read(a)
        assert record.uuid == a and record.last_read_at > 2**40
        assert docs.list(query).content_epoch == record.content_epoch == 6
        with closing(sqlite3.connect(root / "library.db", isolation_level=None)) as db:
            db.execute("UPDATE documents SET last_read_at=1,modified_at=id WHERE id<=3")
        cursor = docs.list(core.ListQuery("recent", page_size=1)).cursor
        focused = docs.mark_read(b)
        with pytest.raises(core.LibraryError) as stale:
            docs.list(core.ListQuery("recent", cursor=cursor))
        assert stale.value.message_key == "document.stale_cursor"
    finally:
        session.close()
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        docs = core.Document(session)
        assert docs.get(b).last_read_at == focused.last_read_at
        assert docs.get(unread).last_read_at is None
        first = docs.list(core.ListQuery("recent", page_size=2))
        assert [d.uuid for d in first.items] == [b, a]
        assert [d.uuid for d in docs.list(core.ListQuery("recent", cursor=first.cursor)).items] == [c]
        explicit = core.ListQuery("recent", sort=core.SortSpec())
        assert [d.uuid for d in docs.list(explicit).items] == [c, b, a]
        assert docs.list(query).items[0].uuid == b
    finally:
        session.close()


# 模拟回收及提交失败，确认未写入正文版本、活动索引或追补。
def test_recent_errors_and_metadata(opened):
    docs, db = opened
    a, b = (docs.create(name).uuid for name in "甲乙")
    db.executescript("""
        UPDATE documents SET deleted_at=1,last_read_at=1 WHERE id=2;
        INSERT INTO search_rebuild VALUES(1,'test');
        CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END;
    """)
    for uuid, code in [(b, "missing"), (str(uuid4()), "missing"), ("bad", "invalid")]:
        with pytest.raises(core.LibraryError) as exc:
            docs.mark_read(uuid)
        assert exc.value.code == RECENT[code]
    with pytest.raises(core.LibraryError):
        docs.mark_read(a)
    assert not docs.list(core.ListQuery("recent")).items
    assert docs.get(a).last_read_at is None and docs.list().content_epoch == 2
    db.execute("DROP TRIGGER fail")
    before = docs.get(a)
    assert docs.mark_read(a).content_epoch == 3
    after = docs.get(a)
    assert (before.revision, before.modified_at) == (after.revision, after.modified_at)
    assert not db.execute("SELECT * FROM search_rebuild_changes").fetchall()


# 真实扩展与只在测试中使用的独立数据观察连接。
@pytest.fixture
def opened(tmp_path):
    root = core.Library.create(tmp_path, "文档").root
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        with closing(sqlite3.connect(root / "library.db", isolation_level=None)) as raw:
            yield core.Document(session), raw
    finally:
        session.close()


# 核对契约中的非 BMP、LF、哈希、摘要、确认序号和错误结构。
def test_document_contract(opened):
    docs, db = opened
    sample = json.loads((Path(__file__).parents[1] / "contracts/documents.v1.json").read_bytes())
    doc = docs.create("　重名 ")
    assert doc.title == "重名" and doc.body_md == "" and doc.revision == 1
    assert doc.category is None and not doc.tags and doc.last_read_at is None
    token = core.EditToken(str(uuid4()), 2**40)
    ack = docs.save(doc.uuid, 1, sample["markdown"], "manual", token, title="另一个标题")
    saved = docs.get(doc.uuid)
    assert ack.revision == saved.revision == sample["revision"]
    assert not ack.version_created and ack.saved_at == saved.modified_at
    assert ack.edit_token.edit_seq == 2**40 and ack.edit_token.edit_session_id == token.edit_session_id
    assert saved.title == "另一个标题" and saved.body_md.startswith("# 原始 H1\n")
    assert saved.body_md == sample["markdown"].replace("\r\n", "\n").replace("\r", "\n")
    assert saved.body_sha256 == hashlib.sha256(saved.body_md.encode()).hexdigest()
    assert db.execute("SELECT body_md FROM documents").fetchone() == (saved.body_md,)
    page = docs.list()
    assert page.items[0].summary == sample["summary"]
    assert not hasattr(page.items[0], "body_md")
    with pytest.raises(core.LibraryError) as failure:
        docs.save(doc.uuid, 1, "过期", "auto", token)
    assert {k: getattr(failure.value, k) for k in sample["error"]} == sample["error"]
    assert docs.list().content_epoch == ack.content_epoch
    assert docs.get(doc.uuid).body_md == saved.body_md


# 同版本竞争只能成功一次，提交前故障不得改变正文、修订或结果版本。
def test_concurrent_revision_and_failure(opened):
    docs, db = opened
    doc = docs.create("文档")

    # 两个工作线程分别发起保存，结果中只保留业务错误码。
    def submit(text):
        try:
            docs.save(doc.uuid, 1, text, "manual", core.EditToken(str(uuid4()), 1))
            return "ok"
        except core.LibraryError as error:
            return error.code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(submit, ("甲", "乙"))) == ["RevisionConflict", "ok"]
    before = docs.get(doc.uuid)
    db.execute("CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END")
    with pytest.raises(core.LibraryError):
        docs.save(doc.uuid, 2, "失败", "auto", core.EditToken(str(uuid4()), 2))
    assert docs.get(doc.uuid).body_md == before.body_md
    assert docs.get(doc.uuid).revision == docs.list().content_epoch == 2


# 以固定时间、空阅读值和重复标题交叉检查每个方向以及所有翻页边界。
@pytest.mark.parametrize("field", ["title", "modified_at", "created_at", "last_read_at"])
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_sorted_pages(opened, field, direction):
    docs, db = opened
    for title in ["a", "B", "A", "中文", "b", "尾", "Z"]:
        docs.create(title)
    db.execute("UPDATE documents SET created_at=id%2,modified_at=id%3,last_read_at=nullif(id%3,0)")
    db.execute("UPDATE documents SET deleted_at=1 WHERE id=4")
    db.execute("UPDATE documents SET favorite=1 WHERE id=1")
    key = "title_sort_key" if field == "title" else field
    expected = db.execute(
        f"SELECT uuid FROM documents WHERE deleted_at IS NULL ORDER BY {key} {direction} NULLS LAST,id"
    ).fetchall()
    result = []
    cursor = None
    for _ in range(4):
        page = docs.list(core.ListQuery(sort=core.SortSpec(field, direction), page_size=2, cursor=cursor))
        result.extend((row.uuid,) for row in page.items)
        cursor = page.cursor
        if cursor is None:
            break
    assert cursor is None and result == expected


# 失效游标、越界页及不完整关系全部拒绝，空白标题不生成文档。
def test_guards_and_excerpt_limit(opened):
    docs, _ = opened
    doc = docs.create("中文")
    docs.create("中文")
    page = docs.list(core.ListQuery(page_size=1))
    with pytest.raises(core.LibraryError):
        docs.list(core.ListQuery(scope="uncategorized", cursor=page.cursor))
    for title in ("", " \t　", "a\0b"):
        with pytest.raises(core.LibraryError):
            docs.create(title)
    for q in (core.ListQuery(page_size=0), core.ListQuery(page_size=201),
              core.ListQuery(sort=core.SortSpec("title;DROP TABLE tags")),
              core.ListQuery(scope="category"), core.ListQuery(tag_uuids=[str(uuid4())])):
        with pytest.raises(core.LibraryError):
            docs.list(q)
    assert docs.list().content_epoch == 2
    docs.save(doc.uuid, 1, "📚" * 500, "manual", core.EditToken(str(uuid4()), 1))
    assert docs.get(doc.uuid).summary == "📚" * 160
    with pytest.raises(core.LibraryError) as stale:
        docs.list(core.ListQuery(cursor=page.cursor))
    assert stale.value.message_key == "document.stale_cursor"


# 用真实第一版 SQL 建立旧库，拒绝未保护升级，伪造版本号也不能通过结构检查。
def test_legacy_schema_unchanged(tmp_path):
    info = core.Library.create(tmp_path, "旧库")
    path = info.root / "library.db"
    sql = Path(__file__).parents[2] / "src/core/migrations/0001_initial.sql"
    path.unlink()
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.executescript(sql.read_text(encoding="utf8"))
        db.execute("PRAGMA application_id=1297303628")
        db.execute("PRAGMA user_version=1")
        db.execute("INSERT INTO library_meta VALUES(1,?,?,?,0,NULL,0)",
                   (info.library_uuid, info.display_name, info.created_at))
    before = path.read_bytes()
    with pytest.raises(core.LibraryError) as failure:
        core.LibraryLease.acquire(info.root)
    assert failure.value.message_key == "library.upgrade_required"
    assert path.read_bytes() == before
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version=2")
    with pytest.raises(core.LibraryError) as failure:
        core.Library.inspect(info.root)
    assert failure.value.code == "IntegrityFailed"


# 同一收藏状态经重开后仍存在，组合分类、标签和收藏条件，验证游标与偏好隔离。
def test_favorites_reopen_filters_and_pages(tmp_path):
    root = core.Library.create(tmp_path, "收藏").root
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        docs, tags = core.Document(session), core.Taxonomy(session)
        settings = core.LibrarySettings(session)
        parent = tags.create_category("技术").uuid
        child = tags.create_category("存储", parent).uuid
        a, b = [tags.create_tag(n).uuid for n in ("A", "B")]
        settings.set_default_sort(core.SortSpec("title", "asc"))
        settings.set_category_sort(parent, core.SortSpec("created_at", "desc"))
        one = docs.create("重复", child, [a, b])
        two = docs.create("重复", parent, [a])
        three = docs.create("A", tag_uuids=[a, b])
        docs.create("未收藏", child, [a, b])
        assert not docs.list(core.ListQuery(scope=FAVORITES["scope"])).items
        result = docs.mutate_batch(uuids=[one.uuid, two.uuid, three.uuid, one.uuid],
                                   action=FAVORITES["action"], value=True)
        assert result.changed_uuids == sorted([one.uuid, two.uuid, three.uuid])
        assert result.error is None and not result.unchanged_uuids
    finally:
        session.close()
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        docs, settings = core.Document(session), core.LibrarySettings(session)
        sort = settings.get_shelf_sort()
        assert (sort.field, sort.direction) == ("title", "asc")
        page = docs.list(core.ListQuery("favorites", sort=sort, page_size=2))
        assert [d.uuid for d in page.items] == [three.uuid, one.uuid]
        assert all(d.favorite for d in page.items)
        assert page.content_epoch == result.content_epoch and page.cursor is not None
        tail = docs.list(core.ListQuery("favorites", sort=sort, cursor=page.cursor))
        assert [d.uuid for d in tail.items] == [two.uuid] and tail.cursor is None
        filtered = docs.list(core.ListQuery("category", parent, [b, a, b], favorite_only=True))
        assert [d.uuid for d in filtered.items] == [one.uuid]
        loose = docs.list(core.ListQuery("uncategorized", favorite_only=True))
        assert [d.uuid for d in loose.items] == [three.uuid]
        assert settings.get_shelf_sort(parent).field == "created_at"
        assert docs.get(one.uuid).favorite
        assert len(docs.list().items) == 4
        cursor = docs.list(core.ListQuery("category", parent, page_size=1)).cursor
        assert cursor is not None
        with pytest.raises(core.LibraryError):
            docs.list(core.ListQuery("category", parent, cursor=cursor, favorite_only=True))
        with pytest.raises(core.LibraryError):
            docs.list(core.ListQuery("favorites", parent))
        cleared = docs.mutate_batch([one.uuid, two.uuid], "favorite", False, page.content_epoch)
        assert cleared.content_epoch == page.content_epoch + 1
        assert not docs.get(one.uuid).favorite
        assert [d.uuid for d in docs.list(core.ListQuery("favorites")).items] == [three.uuid]
        with pytest.raises(core.LibraryError) as stale:
            docs.list(core.ListQuery("favorites", sort=sort, cursor=page.cursor))
        assert stale.value.message_key == "document.stale_cursor"
    finally:
        session.close()


# 写收藏只使查询结果失效，不触发正文保存、重建追补或全文索引刷新。
def test_favorites_metadata_and_rollback(opened):
    docs, db = opened
    db.executescript("""
        CREATE VIRTUAL TABLE search_fts_a USING fts5(title,body,category_path,tag_names);
        UPDATE library_meta SET active_fts_slot='a';
        INSERT INTO search_rebuild VALUES(1,'rebuild');
    """)
    a, b = docs.create("文档"), docs.create("另一篇")
    docs.save(a.uuid, 1, "未改变📚", "manual", core.EditToken(str(uuid4()), 1))
    db.execute("DELETE FROM search_rebuild_changes")
    read_body = ("SELECT uuid,body_md,body_sha256,revision,modified_at,last_read_at "
                 "FROM documents ORDER BY id")
    body = db.execute(read_body).fetchall()
    projection = db.execute("SELECT rowid,* FROM search_fts_a ORDER BY rowid").fetchall()
    before = docs.list().content_epoch
    db.execute("CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END")
    with pytest.raises(core.LibraryError):
        docs.mutate_batch([a.uuid, b.uuid], "favorite", True)
    assert not any(d.favorite for d in docs.list().items)
    assert docs.list().content_epoch == before
    db.execute("DROP TRIGGER fail")
    first = docs.mutate_batch([a.uuid], "favorite", True)
    result = docs.mutate_batch([b.uuid, a.uuid, a.uuid], "favorite", True)
    assert result.content_epoch == first.content_epoch + 1 == before + 2
    assert result.changed_uuids == [b.uuid] and result.unchanged_uuids == [a.uuid]
    repeat = docs.mutate_batch([b.uuid], "favorite", True)
    assert not repeat.changed_uuids and repeat.content_epoch == result.content_epoch
    assert db.execute(read_body).fetchall() == body
    assert db.execute("SELECT rowid,* FROM search_fts_a ORDER BY rowid").fetchall() == projection
    assert db.execute("SELECT count(*) FROM search_rebuild_changes").fetchone() == (0,)


# 失效选择和非法动作均给出完整未改清单，恢复回收站文档时仍可见原收藏状态。
def test_favorites_reject_invalid_batch(opened):
    docs, db = opened
    a, b = docs.create("活跃").uuid, docs.create("回收").uuid
    docs.mutate_batch([b], "favorite", True)
    db.execute("UPDATE documents SET deleted_at=1 WHERE uuid=?", (b,))
    before = docs.list().content_epoch
    assert not docs.list(core.ListQuery("favorites")).items
    for ids, action, value, epoch, reason in [
        ([a, b, a], "favorite", True, before, "missing"),
        ([a, b], "favorite", False, before, "missing"),
        ([a, str(uuid4())], "favorite", True, None, "missing"),
        ([a], "favorite", True, before - 1, "stale"),
        ([a], "toggle", True, None, "invalid"),
        ([a], "favorite", None, None, "invalid"),
    ]:
        ack = docs.mutate_batch(ids, action, value, expected_epoch=epoch)
        assert isinstance(ack, core.BatchResult) and isinstance(ack.error, core.BatchFailure)
        assert {k: getattr(ack.error, k) for k in FAVORITES[reason]} == FAVORITES[reason]
        assert UUID(ack.error.operation_id)
        assert not ack.changed_uuids and ack.unchanged_uuids == sorted(set(ids))
        assert ack.content_epoch == before
    assert docs.mutate_batch([], "favorite", False).error.message_key == "document.empty_selection"
    assert docs.mutate_batch([a], "favorite").error.message_key == "document.invalid_action"
    assert docs.mutate_batch([a, "bad"], "favorite", True).error.message_key == "content.invalid_uuid"
    for wrong in (1, "false"):
        with pytest.raises(TypeError):
            docs.mutate_batch([a], "favorite", wrong)
    assert not docs.get(a).favorite and docs.list().content_epoch == before
    db.execute("UPDATE documents SET deleted_at=NULL WHERE uuid=?", (b,))
    assert [d.uuid for d in docs.list(core.ListQuery("favorites")).items] == [b]


# 工作区独立版本、失败回滚及可选表兼容性，回收站状态仅在隔离夹具模拟。
def test_workspace_contract(tmp_path):
    root = core.Library.create(tmp_path, "工作区").root
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        settings = core.LibrarySettings(session)
        docs = core.Document(session)
        sample = (Path(__file__).parents[1] / "contracts/workspace.v1.json").read_text("utf-8")
        assert settings.get_workspace_state() == "{}"
        a, b = docs.create("同名"), docs.create("同名")
        settings.set_workspace_state(sample)
        assert settings.get_workspace_state() == sample and settings.get_shelf_state() == "{}"
        for bad in ("{}", "{", '{"version":2,"tabs":[]}', '{"version":1,"tabs":false}'):
            with pytest.raises(core.LibraryError):
                settings.set_workspace_state(bad)
        with closing(sqlite3.connect(root / "library.db", isolation_level=None)) as db:
            db.execute("UPDATE documents SET deleted_at=1 WHERE uuid=?", (b.uuid,))
            db.execute("CREATE TRIGGER stop BEFORE UPDATE ON workspace_state BEGIN SELECT raise(ABORT,'fail'); END")
            with pytest.raises(core.LibraryError):
                settings.set_workspace_state('{"version":1,"tabs":[]}')
        assert settings.get_workspace_state() == sample
        assert [doc.uuid for doc in docs.summaries([b.uuid, a.uuid, a.uuid, str(uuid4())])] == [a.uuid]
        assert docs.get(a.uuid).last_read_at is None
    finally:
        session.close()
