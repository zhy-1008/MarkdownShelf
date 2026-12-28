import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

import _markdownshelf_core as core


# 契约样例固定预览字段、有效默认值和冲突诊断。
SAMPLE = json.loads((Path(__file__).parents[1] / "contracts/categories.v1.json").read_bytes())


# 各用例独占真实库，退出后不保留数据库句柄。
@pytest.fixture
def session(tmp_path):
    root = core.Library.create(tmp_path, "分类").root
    active = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        yield active
    finally:
        active.close()


# 断言连续位置并按顺序返回同一层的名称。
def layer(tree, parent=None):
    nodes = [item for item in tree.list_categories() if item.parent_uuid == parent]
    assert [node.position for node in nodes] == list(range(len(nodes)))
    return [node.name for node in nodes]


# 多级创建、同层拖放、跨层拖放、非法父标识、重名与防环。
def test_tree_reorder(session):
    tree = core.Taxonomy(session)
    a, b, c = [tree.create_category(n) for n in ("A", "B", "C")]
    tree.move_category(c.uuid, None, 0)
    assert layer(tree) == ["C", "A", "B"]
    tree.move_category(c.uuid, None, 2)
    tree.move_category(b.uuid, a.uuid, 0)
    tree.move_category(c.uuid, b.uuid, 0)
    assert layer(tree) == ["A"] and layer(tree, a.uuid) == ["B"]
    for parent, pos in ((a.uuid, 0), (c.uuid, 0), (None, -1), (None, 1), (str(uuid4()), 0)):
        with pytest.raises(core.LibraryError):
            tree.move_category(a.uuid, parent, pos)
    sibling = tree.create_category(" c ", a.uuid)
    with pytest.raises(core.LibraryError):
        tree.move_category(c.uuid, a.uuid, 1)
    with pytest.raises(core.LibraryError):
        tree.rename_category(sibling.uuid, "b")
    with pytest.raises(core.LibraryError):
        tree.create_category("a")
    assert layer(tree, a.uuid) == ["B", "c"] and layer(tree, b.uuid) == ["C"]


# 库级继承、分类覆盖、重开及跨库隔离，验证读取不把默认值写回分类。
def test_persist_and_isolate_sorts(session, tmp_path):
    tree = core.Taxonomy(session)
    settings = core.LibrarySettings(session)
    a, b, inherited = [tree.create_category(n).uuid for n in ("A", "B", "C")]
    assert all(getattr(settings.get_shelf_sort(a), k) == v for k, v in SAMPLE["default"].items())
    settings.set_category_sort(a, core.SortSpec("title", "asc"))
    settings.set_category_sort(b, core.SortSpec("last_read_at", "desc"))
    settings.set_default_sort(core.SortSpec("created_at", "asc"))
    tree.rename_category(a, "新名")
    tree.move_category(a, b, 0)
    root = session.info.root
    session.close()
    reopened = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        settings = core.LibrarySettings(reopened)
        assert settings.get_shelf_sort(a).field == "title"
        assert settings.get_shelf_sort(b).field == "last_read_at"
        assert settings.get_shelf_sort(inherited).field == "created_at"
        with pytest.raises(core.LibraryError):
            settings.set_category_sort(a, core.SortSpec("title", "bad"))
        with pytest.raises(core.LibraryError):
            settings.set_category_sort("all", core.SortSpec())
        other = core.Library.create(tmp_path, "其他").root
        another = core.Library.open(other, core.LibraryLease.acquire(other))
        try:
            assert core.LibrarySettings(another).get_shelf_sort().field == "modified_at"
            with pytest.raises(core.LibraryError):
                core.LibrarySettings(another).get_shelf_sort(a)
        finally:
            another.close()
    finally:
        reopened.close()


# 保存所有业务行、排序、活动 FTS 行与追补记录，故障后逐项比较。
def snapshot(db):
    tables = ["categories", "documents", "library_settings", "library_meta", "search_rebuild_changes"]
    return [db.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall() for name in tables] + [
        db.execute("SELECT rowid,* FROM search_fts_a ORDER BY rowid").fetchall()
    ]


# 分别删除顶层及中间层，注入提交前故障，验证 UUID 链接、正文、配置和索引不变量。
@pytest.mark.parametrize("middle", [True, False])
def test_safe_promotion(session, middle):
    tree, docs, prefs = core.Taxonomy(session), core.Document(session), core.LibrarySettings(session)
    with closing(sqlite3.connect(session.info.root / "library.db", isolation_level=None)) as db:
        db.executescript("""
            CREATE VIRTUAL TABLE search_fts_a USING fts5(title,body,category_path,tag_names);
            UPDATE library_meta SET active_fts_slot='a';
            INSERT INTO search_rebuild VALUES(1,'test');
        """)
        parent = tree.create_category("根").uuid if middle else None
        tree.create_category("首", parent)
        target = tree.create_category("目标", parent).uuid
        tree.create_category("尾", parent)
        child = tree.create_category("目标", target).uuid
        tree.create_category("提升", target)
        leaf = tree.create_category("末", child).uuid
        prefs.set_category_sort(target, core.SortSpec("created_at", "asc"))
        prefs.set_category_sort(child, core.SortSpec("title", "asc"))
        direct = docs.create("直接", target)
        deep = docs.create("深层", leaf)
        trash = docs.create("回收", child)
        docs.save(deep.uuid, 1, "allocator 📚", "manual", core.EditToken(str(uuid4()), 1))
        link = f"[原文](shelf://document/{deep.uuid})"
        docs.save(direct.uuid, 1, link, "manual", core.EditToken(str(uuid4()), 1))
        db.execute("UPDATE documents SET deleted_at=1 WHERE uuid=?", (trash.uuid,))
        db.execute("DELETE FROM search_fts_a WHERE rowid IN (SELECT id FROM documents WHERE deleted_at=1)")
        db.execute("DELETE FROM search_rebuild_changes")
        assert len(docs.list(core.ListQuery("category", target)).items) == 2
        preview = tree.preview_delete_category(target)
        assert not preview.conflicts
        assert all(getattr(preview, k) == v for k, v in SAMPLE["promotion"].items())
        before = snapshot(db)
        contents = db.execute("SELECT uuid,CAST(body_md AS BLOB),revision FROM documents ORDER BY id").fetchall()
        db.execute("CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END")
        with pytest.raises(core.LibraryError):
            tree.delete_category(target)
        assert snapshot(db) == before
        db.execute("DROP TRIGGER fail")
        result = tree.delete_category(target)
        assert result.content_epoch == preview.content_epoch + 1
        assert layer(tree, parent) == ["首", "目标", "提升", "尾"]
        assert docs.get(direct.uuid).category is None
        assert [n.uuid for n in docs.list(core.ListQuery("uncategorized")).items] == [direct.uuid]
        assert docs.get(deep.uuid).category.uuid == leaf
        destination = re.fullmatch(r"\[原文\]\(shelf://document/([0-9a-f-]+)\)", docs.get(direct.uuid).body_md)
        assert docs.get(destination[1]).body_md == "allocator 📚"
        assert db.execute("SELECT uuid,CAST(body_md AS BLOB),revision FROM documents ORDER BY id").fetchall() == contents
        mapping = json.loads(db.execute("SELECT settings FROM library_settings").fetchone()[0])
        assert set(mapping["category_sort_by_uuid"]) == {child}
        assert prefs.get_shelf_sort(child).field == "title"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        paths = dict(db.execute("SELECT title,category_path FROM search_fts_a"))
        assert paths == {"直接": "未分类", "深层": ("根 / " if middle else "") + "目标 / 末"}
        assert db.execute("SELECT title FROM search_fts_a WHERE search_fts_a MATCH 'allocator'").fetchall() == [("深层",)]
        assert db.execute("SELECT count(*) FROM search_rebuild_changes WHERE change_epoch=?",
                          (result.content_epoch,)).fetchone() == (3,)


# 删除时重新预检，预览后插入的冲突也不能漏掉。
def test_late_name_conflict(session):
    tree = core.Taxonomy(session)
    root = tree.create_category("父")
    tree.create_category("É", root.uuid)
    assert not tree.preview_delete_category(root.uuid).conflicts
    tree.create_category("e\u0301")
    before = tree.preview_delete_category(root.uuid)
    assert before.conflicts == ["É"]
    with pytest.raises(core.LibraryError) as failure:
        tree.delete_category(root.uuid)
    assert failure.value.message_key == SAMPLE["conflict"]
    assert tree.preview_delete_category(root.uuid).content_epoch == before.content_epoch
    assert layer(tree, root.uuid) == ["É"]


# 改名和移动只修改后代投影，分类范围游标从变更后失效，设置失败不能覆盖旧键。
def test_subtree_projection_and_setting_failure(session):
    tree, docs, prefs = core.Taxonomy(session), core.Document(session), core.LibrarySettings(session)
    with closing(sqlite3.connect(session.info.root / "library.db", isolation_level=None)) as db:
        db.executescript("""
            CREATE VIRTUAL TABLE search_fts_b USING fts5(title,body,category_path,tag_names);
            UPDATE library_meta SET active_fts_slot='b';
        """)
        a, b = [tree.create_category(n).uuid for n in ("甲", "乙")]
        leaf = tree.create_category("叶", a).uuid
        for _ in range(3):
            docs.create("笔记", leaf)
        first = docs.list(core.ListQuery("category", a, page_size=1))
        second = docs.list(core.ListQuery("category", a, page_size=1, cursor=first.cursor))
        assert first.items[0].uuid != second.items[0].uuid
        tree.rename_category(a, "新甲")
        tree.move_category(a, b, 0)
        assert db.execute("SELECT DISTINCT category_path FROM search_fts_b").fetchall() == [("乙 / 新甲 / 叶",)]
        with pytest.raises(core.LibraryError):
            docs.list(core.ListQuery("category", a, cursor=second.cursor))
        prefs.set_category_sort(a, core.SortSpec("title", "asc"))
        before = docs.list().content_epoch
        db.execute("CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END")
        with pytest.raises(core.LibraryError):
            prefs.set_category_sort(a, core.SortSpec())
        assert prefs.get_shelf_sort(a).field == "title" and docs.list().content_epoch == before
