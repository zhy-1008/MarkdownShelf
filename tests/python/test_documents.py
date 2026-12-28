import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

import _markdownshelf_core as core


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
