import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
import _markdownshelf_core as core


# 从版本化样例创建真实文档服务，测试结束自动释放库独占锁。
@pytest.fixture
def drafts(tmp_path):
    sample = json.loads((Path(__file__).parents[1] / "contracts/draft.v1.json").read_bytes())
    root = core.Library.create(tmp_path, "草稿库").root
    with closing(core.Library.open(root, core.LibraryLease.acquire(root))) as session:
        search = core.Search(session)
        search.initialize_empty()
        docs = core.Document(session)
        key = docs.create("草稿样例").uuid
        token = core.EditToken(sample["session"], sample["seq"])
        assert docs.put_draft(key, sample["base_revision"], token, sample["body"], json.dumps(sample["viewport"]))
        yield docs, key, token, sample, root, search


# 跨绑定验证预览、旧序号拒收、版本冲突和显式应用，失效预览不可重放。
def test_draft_contract(drafts):
    docs, key, token, sample, _, _ = drafts
    row, = docs.list_drafts()
    assert row.uuid == key and row.title == "草稿样例" and row.base_revision == 1
    assert row.updated_at > 2**40 and json.loads(row.viewport) == sample["viewport"]
    assert docs.preview_draft(key, token) == sample["body"] and docs.get(key).last_read_at is None
    assert not docs.put_draft(key, 1, token, "重放", row.viewport)
    with pytest.raises(core.LibraryError):
        docs.put_draft(key, 1, core.EditToken(sample["session"], 10), "坏位置", "{}")
    docs.save(key, 1, "当前正文", "manual", core.EditToken(str(uuid4()), 3))
    for action, version in (("restore", 2), ("apply", 1), ("unknown", 2)):
        with pytest.raises(core.LibraryError):
            docs.resolve_draft(key, token, action, version)
        assert docs.get(key).body_md == "当前正文" and docs.preview_draft(key, token) == sample["body"]
    assert docs.resolve_draft(key, token, "apply", 2) == key
    assert docs.get(key).revision == 3 and not docs.list_drafts()
    assert not docs.put_draft(key, 1, token, "迟到", row.viewport)
    with pytest.raises(core.LibraryError):
        docs.resolve_draft(key, token, "discard", 3)


# 故障注入后不留下副本、不删除草稿；成功时原篇不变，副本可被全文检索。
def test_copy_and_rollback(drafts):
    docs, key, token, sample, root, search = drafts
    before = docs.list().content_epoch
    with closing(sqlite3.connect(root / "library.db", isolation_level=None)) as db:
        db.execute("CREATE TRIGGER stop BEFORE DELETE ON drafts BEGIN SELECT raise(ABORT,'fail'); END")
        with pytest.raises(core.LibraryError):
            docs.resolve_draft(key, token, "copy", 1)
        assert len(docs.list().items) == 1 and docs.list().content_epoch == before
        assert not search.query(core.SearchQuery("allocator")).items
        assert docs.preview_draft(key, token) == sample["body"]
        db.execute("DROP TRIGGER stop")
    copy = docs.resolve_draft(key, token, "copy", 1)
    assert copy != key and docs.get(copy).body_md == sample["body"]
    assert docs.get(key).body_md == "" and docs.list().content_epoch == before + 1 and not docs.list_drafts()
    assert [hit.uuid for hit in search.query(core.SearchQuery("allocator")).items] == [copy]


# 明确放弃的整组上限必须覆盖同源草稿，任何旧选择都不能误删。
def test_discard_boundaries(drafts):
    docs, key, token, sample, _, _ = drafts
    other = docs.create("第二篇").uuid
    view = json.dumps(sample["viewport"])
    docs.put_draft(other, 1, token, "二", view)
    with pytest.raises(core.LibraryError):
        docs.discard_drafts([(key, token), (other, core.EditToken(token.edit_session_id, 1))])
    assert len(docs.list_drafts()) == 2
    docs.discard_drafts([(key, token), (other, token)])
    assert not docs.list_drafts() and not docs.put_draft(other, 1, token, "二", view)
