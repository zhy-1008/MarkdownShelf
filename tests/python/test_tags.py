import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

import _markdownshelf_core as core


# 规范键和标签变更结果的跨语言样例。
SAMPLE = json.loads((Path(__file__).parents[1] / "contracts/tags.v1.json").read_bytes())


# 使用真实库和绑定，额外连接只用于注入后续功能状态及检查已提交的行。
@pytest.fixture
def services(tmp_path):
    root = core.Library.create(tmp_path, "标签").root
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        with closing(sqlite3.connect(root / "library.db", isolation_level=None)) as db:
            yield core.Taxonomy(session), core.Document(session), db
    finally:
        session.close()


# 对比普通折叠、展开、多码点、组合字符及不应合并的兼容字符。
def test_name_keys(services):
    tags, docs, _ = services
    for first, second in SAMPLE["equivalent"]:
        tag = tags.create_tag(f"\t　{first}\u00a0")
        assert tag.name == first and tag.active_documents == 0
        with pytest.raises(core.LibraryError) as failure:
            tags.create_tag(second)
        assert {k: getattr(failure.value, k) for k in SAMPLE["conflict"]} == SAMPLE["conflict"]
        before = tags.list_tags().content_epoch
        renamed = tags.rename_tag(tag.uuid, second)
        assert renamed.uuid == tag.uuid and renamed.name == second
        assert docs.list().content_epoch == before + 1
    for first, second in SAMPLE["different"]:
        assert tags.create_tag(first).uuid != tags.create_tag(second).uuid
    before = tags.list_tags()
    for invalid in ["", "\n　", "\0bad"]:
        with pytest.raises(core.LibraryError):
            tags.create_tag(invalid)
    with pytest.raises(core.LibraryError):
        tags.rename_tag(before.items[0].uuid, before.items[1].name)
    assert tags.list_tags().content_epoch == before.content_epoch


# 列表页包括空标签，只统计活跃文档，查询游标不能跨用途或版本复用。
def test_tag_pages(services):
    tags, docs, _ = services
    z, b, a = [tags.create_tag(n) for n in ("Z", "b", "A")]
    docs.create("一", tag_uuids=[a.uuid, a.uuid, b.uuid])
    docs.create("二", tag_uuids=[b.uuid])
    first = tags.list_tags(core.TagListQuery(page_size=2))
    assert [(row.name, row.active_documents) for row in first.items] == [("A", 1), ("b", 2)]
    tail = tags.list_tags(core.TagListQuery(cursor=first.cursor))
    assert tail.items[0].uuid == z.uuid and tail.cursor is None
    with pytest.raises(core.LibraryError):
        tags.list_tags(core.TagListQuery(cursor=docs.list(core.ListQuery(page_size=1)).cursor))
    for size in (0, 201):
        with pytest.raises(core.LibraryError):
            tags.list_tags(core.TagListQuery(page_size=size))
    result = tags.delete_tag(z.uuid)
    assert result.removed_links == 0 and result.content_epoch == first.content_epoch + 1
    with pytest.raises(core.LibraryError) as stale:
        tags.list_tags(core.TagListQuery(cursor=first.cursor))
    assert stale.value.message_key == "tag.stale_cursor"


# 捕获文档、关系、名称、投影、追补与版本的完整快照。
def snapshot(db):
    return [db.execute(f"SELECT rowid,* FROM {table} ORDER BY rowid").fetchall()
            for table in ("documents", "tags", "document_tags", "search_fts_b",
                          "search_rebuild_changes", "library_meta")]


# 验证活跃与已回收引用、重名、关联去重、多标签 AND、改名失效及级联删除回滚。
def test_tag_references_and_rollback(services):
    tags, docs, db = services
    db.executescript("""
        CREATE VIRTUAL TABLE search_fts_b USING fts5(title,body,category_path,tag_names);
        UPDATE library_meta SET active_fts_slot='b';
        INSERT INTO search_rebuild VALUES(1,'rebuild');
    """)
    category = tags.create_category("资料")
    a, b = [tags.create_tag(n) for n in ("alpha", "Beta")]
    both = docs.create("两者", category.uuid, [a.uuid, b.uuid, a.uuid])
    docs.save(both.uuid, 1, "保留正文📚", "manual", core.EditToken(str(uuid4()), 1))
    docs.create("仅甲", tag_uuids=[a.uuid])
    docs.create("仅乙", tag_uuids=[b.uuid])
    trash = docs.create("回收", tag_uuids=[a.uuid, b.uuid])
    db.execute("UPDATE documents SET deleted_at=1 WHERE uuid=?", (trash.uuid,))
    db.execute("DELETE FROM search_fts_b WHERE title='回收'")
    db.execute("DELETE FROM search_rebuild_changes")
    assert {row.name: row.active_documents for row in tags.list_tags().items} == {"alpha": 2, "Beta": 2}
    for scope, root in (("all", None), ("category", category.uuid)):
        result = docs.list(core.ListQuery(scope, root, [b.uuid, a.uuid, a.uuid]))
        assert [row.uuid for row in result.items] == [both.uuid]
    assert len(docs.list(core.ListQuery("uncategorized", tag_uuids=[a.uuid])).items) == 1
    before = snapshot(db)
    with pytest.raises(core.LibraryError):
        docs.create("无效", tag_uuids=[a.uuid, str(uuid4())])
    assert snapshot(db) == before
    db.execute("CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END")
    for action, args in [(tags.rename_tag, (a.uuid, "Gamma")), (tags.delete_tag, (a.uuid,)),
                         (tags.create_tag, ("new",))]:
        with pytest.raises(core.LibraryError):
            action(*args)
        assert snapshot(db) == before
    db.execute("DROP TRIGGER fail")
    assert tags.rename_tag(a.uuid, "ALPHA").active_documents == 2
    assert docs.get(both.uuid).tags[0].name == "ALPHA"
    assert db.execute("SELECT tag_names FROM search_fts_b WHERE title='两者'").fetchone() == ("ALPHA Beta",)
    tags.rename_tag(a.uuid, "Gamma")
    assert db.execute("SELECT count(*) FROM search_fts_b WHERE search_fts_b MATCH 'Gamma'").fetchone() == (2,)
    preview = tags.preview_delete_tag(a.uuid)
    result = tags.delete_tag(a.uuid)
    assert preview.content_epoch + 1 == result.content_epoch
    for item in (preview, result):
        assert item.removed_uuid == a.uuid
        assert {k: getattr(item, k) for k in SAMPLE["deleted"]} == SAMPLE["deleted"]
    assert snapshot(db)[0] == before[0]
    assert db.execute("SELECT count(*) FROM search_fts_b WHERE search_fts_b MATCH 'Gamma'").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM search_fts_b").fetchone() == (3,)
    assert db.execute("SELECT count(*) FROM search_rebuild_changes WHERE change_epoch=?",
                      (result.content_epoch,)).fetchone() == (3,)
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    with pytest.raises(core.LibraryError) as missing:
        docs.list(core.ListQuery(tag_uuids=[a.uuid]))
    assert missing.value.code == "NotFound"
    db.execute("UPDATE documents SET deleted_at=NULL WHERE uuid=?", (trash.uuid,))
    assert [t.uuid for t in docs.get(trash.uuid).tags] == [b.uuid]
    assert docs.get(both.uuid).category.uuid == category.uuid
    docs.save(both.uuid, 2, "仍可编辑", "manual", core.EditToken(str(uuid4()), 1))
    assert docs.get(both.uuid).body_md == "仍可编辑"
