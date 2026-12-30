import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

import _markdownshelf_core as core


# 规范键和标签变更结果的跨语言样例。
SAMPLE = json.loads((Path(__file__).parents[1] / "contracts/tags.v1.json").read_bytes())
# 关联编辑使用同一返回类型，定义标识保持为空。
LINKS = json.loads((Path(__file__).parents[1] / "contracts/document_tags.v1.json").read_bytes())
# 来源和目标分别由测试创建，样例固定影响计数与拒绝原因。
MERGE = json.loads((Path(__file__).parents[1] / "contracts/tag_merge.v1.json").read_bytes())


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


# 用户核对预览期间新增关联时，原版本不得删除未确认的关系。
def test_stale_tag_deletion(services):
    tags, docs, db = services
    tag = tags.create_tag("核对")
    preview = tags.preview_delete_tag(tag.uuid)
    document = docs.create("新增关联", tag_uuids=[tag.uuid])
    with pytest.raises(core.LibraryError) as stale:
        tags.delete_tag(tag.uuid, expected_epoch=preview.content_epoch)
    assert {k: getattr(stale.value, k) for k in SAMPLE["stale_delete"]} == SAMPLE["stale_delete"]
    assert docs.get(document.uuid).tags[0].uuid == tag.uuid
    current = tags.preview_delete_tag(tag.uuid)
    assert tags.delete_tag(tag.uuid, current.content_epoch).active_documents == 1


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
    enable_projection(db)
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


# 模拟已有活动槽和正在进行的重建，复用同一套快照断言。
def enable_projection(db):
    db.executescript("""
        CREATE VIRTUAL TABLE search_fts_b USING fts5(title,body,category_path,tag_names);
        UPDATE library_meta SET active_fts_slot='b';
        INSERT INTO search_rebuild VALUES(1,'rebuild');
    """)


# 混合部分关联与共同标签，逐表检查提交失败、重试、重复请求及过期选择。
def test_change_tags_batch(services):
    tags, docs, db = services
    enable_projection(db)
    a, b, old, keep = [tags.create_tag(n).uuid for n in ("Alpha", "Beta", "Old", "共同📚")]
    one = docs.create("一", tag_uuids=[old, keep])
    two = docs.create("二", tag_uuids=[a, keep])
    other = docs.create("三", tag_uuids=[a, b, keep])
    docs.save(one.uuid, 1, "正文", "manual", core.EditToken(str(uuid4()), 9))
    db.execute("DELETE FROM search_rebuild_changes")
    before = snapshot(db)
    page = tags.list_tags(core.TagListQuery(page_size=1))
    args = ([one.uuid, two.uuid, other.uuid, one.uuid], [a, b, b], [old, old])
    db.execute("CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END")
    with pytest.raises(core.LibraryError):
        docs.change_tags(*args)
    assert snapshot(db) == before
    db.execute("DROP TRIGGER fail")
    result = docs.change_tags(*args, expected_epoch=page.content_epoch)
    assert isinstance(result, core.TagMutationResult)
    assert {k: getattr(result, k) for k in LINKS["changed"]} == LINKS["changed"]
    assert result.content_epoch == page.content_epoch + 1
    assert snapshot(db)[0] == before[0]
    assert {t.uuid: t.active_documents for t in tags.list_tags().items} == {a: 3, b: 3, old: 0, keep: 3}
    assert len(docs.list(core.ListQuery(tag_uuids=[a, b, keep, b])).items) == 3
    assert db.execute("SELECT count(*) FROM search_fts_b WHERE search_fts_b MATCH 'Old'").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM search_fts_b WHERE search_fts_b MATCH 'Alpha AND Beta'").fetchone() == (3,)
    assert db.execute("SELECT title FROM search_rebuild_changes JOIN documents ON id=document_id "
                      "WHERE change_epoch=? ORDER BY id", (result.content_epoch,)).fetchall() == [("一",), ("二",)]
    after = snapshot(db)
    repeat = docs.change_tags(*args)
    assert repeat.content_epoch == result.content_epoch
    assert repeat.active_documents == repeat.added_links == repeat.removed_links == 0
    with pytest.raises(core.LibraryError) as stale:
        docs.change_tags([one.uuid], remove_tag_uuids=[a], expected_epoch=page.content_epoch)
    assert {k: getattr(stale.value, k) for k in LINKS["stale"]} == LINKS["stale"]
    with pytest.raises(core.LibraryError):
        tags.list_tags(core.TagListQuery(cursor=page.cursor))
    assert snapshot(db) == after
    assert docs.change_tags([two.uuid], remove_tag_uuids=[a]).removed_links == 1
    assert {r.uuid for r in docs.list(core.ListQuery(tag_uuids=[a, b])).items} == {one.uuid, other.uuid}


# 任何一个输入失效都应拒绝整批，包含从未建立过的待移除关系。
def test_change_tags_invalid_selection(services):
    tags, docs, db = services
    a, b = [tags.create_tag(n).uuid for n in ("A", "B")]
    live = docs.create("正常", tag_uuids=[a]).uuid
    trash = docs.create("回收", tag_uuids=[a]).uuid
    db.execute("UPDATE documents SET deleted_at=1 WHERE uuid=?", (trash,))
    before = docs.list().content_epoch
    for ids, add, remove, code in [
        ([], [a], [], "InvalidInput"), ([live], [], [], "InvalidInput"),
        ([live, "bad"], [b], [], "InvalidInput"), ([live], [b], ["bad"], "InvalidInput"),
        ([live, trash], [b], [a], "NotFound"), ([live, str(uuid4())], [b], [], "NotFound"),
        ([live], [str(uuid4())], [a], "NotFound"), ([live], [b], [str(uuid4())], "NotFound"),
    ]:
        with pytest.raises(core.LibraryError) as failure:
            docs.change_tags(ids, add, remove)
        assert failure.value.code == code
    with pytest.raises(core.LibraryError) as failure:
        docs.change_tags([live], [a, b], [a])
    assert {k: getattr(failure.value, k) for k in LINKS["overlap"]} == LINKS["overlap"]
    assert docs.list().content_epoch == before
    assert [t.uuid for t in docs.get(live).tags] == [a]
    assert tags.preview_delete_tag(a).trashed_documents == 1
    assert tags.preview_delete_tag(b).removed_links == 0
    assert docs.change_tags([live], [b]).added_links == 1


# 合并两端的投影并集包含仅目标文档，实际改变的关系和文档数只计来源。
def test_merge_tags_projection_and_rollback(services):
    tags, docs, db = services
    enable_projection(db)
    source, target, keep = [tags.create_tag(n).uuid for n in ("Source", "TaRget📚", "Keep")]
    category = tags.create_category("分类")
    first = docs.create("仅来源", category.uuid, [source, keep])
    docs.save(first.uuid, 1, "正文", "manual", core.EditToken(str(uuid4()), 1))
    both = docs.create("重叠", tag_uuids=[source, target, keep])
    only = docs.create("仅目标", tag_uuids=[target])
    trash = docs.create("回收一", tag_uuids=[source])
    shared = docs.create("回收二", tag_uuids=[source, target])
    docs.create("无关", tag_uuids=[keep])
    db.executescript("""
        UPDATE documents SET deleted_at=1 WHERE title LIKE '回收%';
        DELETE FROM search_fts_b WHERE title LIKE '回收%';
        DELETE FROM search_rebuild_changes;
    """)
    page = tags.list_tags(core.TagListQuery(page_size=1))
    before = snapshot(db)
    preview = tags.preview_merge_tags(source, target)
    assert preview.content_epoch == page.content_epoch
    assert snapshot(db) == before
    db.execute("CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END")
    with pytest.raises(core.LibraryError):
        tags.merge_tags(source, target)
    assert snapshot(db) == before
    db.execute("DROP TRIGGER fail")
    result = tags.merge_tags(source_uuid=source, target_uuid=target, expected_epoch=preview.content_epoch)
    for value in (preview, result):
        assert value.removed_uuid == source and value.retained_uuid == target
        assert {k: getattr(value, k) for k in MERGE["merge"]} == MERGE["merge"]
    assert result.content_epoch == page.content_epoch + 1
    assert snapshot(db)[0] == before[0]
    assert {t.uuid: (t.name, t.active_documents) for t in tags.list_tags().items} == {
        target: ("TaRget📚", 3), keep: ("Keep", 3),
    }
    assert {d.uuid for d in docs.list(core.ListQuery(tag_uuids=[target, keep])).items} == {
        first.uuid, both.uuid,
    }
    with pytest.raises(core.LibraryError):
        docs.list(core.ListQuery(tag_uuids=[source]))
    with pytest.raises(core.LibraryError):
        tags.list_tags(core.TagListQuery(cursor=page.cursor))
    assert db.execute("SELECT count(*) FROM search_fts_b WHERE search_fts_b MATCH 'Source'").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM search_fts_b WHERE search_fts_b MATCH 'Target'").fetchone() == (3,)
    assert db.execute("SELECT count(*) FROM search_fts_b").fetchone() == (4,)
    marks = db.execute("SELECT uuid,change_epoch FROM search_rebuild_changes "
                       "JOIN documents ON document_id=id").fetchall()
    assert set(marks) == {(d.uuid, result.content_epoch) for d in [first, both, only, trash, shared]}
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    db.execute("UPDATE documents SET deleted_at=NULL")
    for doc in (trash, shared):
        assert [t.uuid for t in docs.get(doc.uuid).tags] == [target]


# 空来源也要使管理列表失效。失效的目标、相同两端和过期预览均须明确拒绝。
def test_merge_tags_guards_and_empty_source(services):
    tags, docs, _ = services
    a, b = [tags.create_tag(n).uuid for n in ("A", "B")]
    preview = tags.preview_merge_tags(a, b)
    docs.create("仅目标", tag_uuids=[b])
    before = tags.list_tags().content_epoch
    with pytest.raises(core.LibraryError) as stale:
        tags.merge_tags(a, b, expected_epoch=preview.content_epoch)
    assert stale.value.message_key == "content.stale_selection"
    for operation in (tags.preview_merge_tags, tags.merge_tags):
        for pair, reason in (((a, a), "same"), ((a, str(uuid4())), "missing"),
                             ((str(uuid4()), b), "missing")):
            with pytest.raises(core.LibraryError) as failure:
                operation(*pair)
            assert {k: getattr(failure.value, k) for k in MERGE[reason]} == MERGE[reason]
        with pytest.raises(core.LibraryError) as invalid:
            operation("bad", b)
        assert invalid.value.code == "InvalidInput"
    assert tags.list_tags().content_epoch == before
    result = tags.merge_tags(a, b)
    assert result.active_documents == result.trashed_documents == 0
    assert result.added_links == result.removed_links == 0
    assert result.content_epoch == before + 1
    assert [(t.uuid, t.active_documents) for t in tags.list_tags().items] == [(b, 1)]
