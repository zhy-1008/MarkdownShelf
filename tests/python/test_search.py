import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

import _markdownshelf_core as core


SAMPLE = json.loads((Path(__file__).parents[1] / "contracts/search.v1.json").read_bytes())


# 每个测试持有独立的正式分词器索引。只在隔离库注入故障或固定时间。
@pytest.fixture
def opened(tmp_path):
    root = core.Library.create(tmp_path, "搜索").root
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        search = core.Search(session)
        search.initialize_empty()
        with closing(sqlite3.connect(root / "library.db", isolation_level=None)) as db:
            yield search, core.Document(session), core.Taxonomy(session), db, session
    finally:
        session.close()


# 走真实保存入口，使正文、投影和库版本同时可见。
def write(docs, uuid, body, title=None):
    return docs.save(uuid, docs.get(uuid).revision, body, "manual", core.EditToken(str(uuid4()), 1), title)


# 按契约以 UTF-8 字节截取，越过多字节字符边界会在解码时失败。
def words(text, ranges):
    assert all(r.unit == SAMPLE["unit"] for r in ranges)
    return [text.encode()[r.start:r.end].decode() for r in ranges]


# 跨字段合取、技术词、原文字节以及代码来源均取自同一版本。
def test_query_fields_and_sources(opened):
    search, docs, tree, _, _ = opened
    root = tree.create_category("技术笔记").uuid
    mid = tree.create_category("C++", root).uuid
    leaf = tree.create_category("内存", mid).uuid
    tags = [tree.create_tag(name).uuid for name in ("Alpha", "Beta")]
    good = docs.create("📚 Vector", leaf, tags)
    docs.create("反例", leaf)
    docs.create("allocator")
    body = ("中文📚 allocator `allocator`\n\n```cpp\nallocator\n```\n\n"
            "    allocator\n\nstd::vector operator<< __emplace_back allocator_traits")
    ack = write(docs, good.uuid, body)
    page = search.query(core.SearchQuery(SAMPLE["query"]))
    assert page.content_epoch == ack.content_epoch and len(page.items) == 1
    hit = page.items[0]
    assert hit.uuid == good.uuid and hit.category_path == SAMPLE["category_path"]
    assert hit.relevance_score > 0 and hit.last_read_at is None
    assert words(hit.category_path, hit.matches["category_path"]) == ["C++"]
    quoted = search.query(core.SearchQuery('"allocator" 中文')).items[0]
    ranges = quoted.matches["body"]
    assert words(body, ranges) == ["中文"] + ["allocator"] * 4
    assert [r.source for r in ranges[1:]] == SAMPLE["sources"]
    assert not docs.get(good.uuid).last_read_at
    for term in ("std::vector", "operator<<", "__emplace_back", "allocator_traits"):
        row = search.query(core.SearchQuery(term)).items[0]
        assert words(body, row.matches["body"]) == [term]
    assert not search.query(core.SearchQuery('"std vector"')).items
    assert not search.query(core.SearchQuery('"C++ 内存"')).items
    assert not search.query(core.SearchQuery('"Alpha Beta"')).items
    q = core.SearchQuery("C++ Beta vec", "category", root, tags * 2)
    only = search.query(q).items[0]
    assert set(only.matches) == {"title", "category_path", "tag_names"}
    assert words(only.title, only.matches["title"]) == ["Vector"]
    assert words(only.tag_names, only.matches["tag_names"]) == ["Beta"]
    assert only.summary and all(r.source is None for r in only.matches["title"])


# 基准语料每列词数一致，用独立 FTS 表核对权重、取反约定及精确增益。
def test_weighted_bm25(opened):
    search, docs, tree, db, _ = opened
    corpus = []
    for pos in range(4):
        fields = ["plain"] * 4
        fields[pos] = "needle"
        corpus.append(fields)
    categories = {n: tree.create_category(n).uuid for n in ("plain", "needle")}
    tags = {n: tree.create_tag(n).uuid for n in ("plain", "needle")}
    ids = []
    for title, body, category, tag in corpus:
        doc = docs.create(title, categories[category], [tags[tag]])
        ids.append(doc.uuid)
        write(docs, doc.uuid, body)
    db.execute("UPDATE documents SET modified_at=5")
    db.execute("CREATE VIRTUAL TABLE temp.ref USING fts5(a,b,c,d)")
    db.executemany("INSERT INTO ref VALUES(?,?,?,?)", corpus)
    raw = db.execute("SELECT rowid,bm25(ref,?,?,?,?) AS raw FROM ref "
                     "WHERE ref MATCH 'needle' ORDER BY raw,rowid", SAMPLE["weights"]).fetchall()
    rows = search.query(core.SearchQuery("needle")).items
    assert [row.uuid for row in rows] == [ids[i-1] for i, _ in raw]
    assert [row.relevance_score for row in rows] == pytest.approx([-v + 1e-6 for _, v in raw], abs=1e-14)


# 完整词与同段命中分别增加得分，按时间和 ID 打破平局，游标关联条件及 epoch。
def test_score_pages_and_epoch(opened):
    search, docs, _, db, _ = opened
    ids = []
    for body in ("alpha beta x", "alpha\n\nbeta", "alphabet\n\nbeta", "alpha beta x", "alpha beta x"):
        doc = docs.create("同名")
        write(docs, doc.uuid, body)
        ids.append(doc.uuid)
    db.execute("UPDATE documents SET modified_at=CASE WHEN id=4 THEN 8 ELSE 5 END")
    query = "alpha beta"
    assert len(search.query(core.SearchQuery('"alpha beta"')).items) == 3
    rows = search.query(core.SearchQuery(query)).items
    assert [r.uuid for r in rows] == [ids[i] for i in (3, 0, 4, 1, 2)]
    assert rows[2].relevance_score - rows[3].relevance_score == pytest.approx(2e-6)
    assert rows[3].relevance_score - rows[4].relevance_score == pytest.approx(1e-6)
    cursor = None
    for row in rows:
        page = search.query(core.SearchQuery(query, page_size=1, cursor=cursor))
        assert page.items[0].uuid == row.uuid
        cursor = page.cursor
    assert cursor is None
    explicit = search.query(core.SearchQuery(query, sort=core.SortSpec("title", "asc")))
    assert [r.uuid for r in explicit.items] == ids and all(r.relevance_score for r in explicit.items)
    cursor = search.query(core.SearchQuery(query, page_size=1)).cursor
    assert query not in cursor.query
    with pytest.raises(core.LibraryError):
        search.query(core.SearchQuery("alpha", cursor=cursor))
    docs.mark_read(ids[0])
    with pytest.raises(core.LibraryError) as stale:
        search.query(core.SearchQuery(query, cursor=cursor))
    assert stale.value.message_key == SAMPLE["stale"]


# 祖先改名、移动、删除和标签合并改变命中，晚期故障保留整个提交前状态。
@pytest.mark.parametrize("top", [False, True])
def test_projection_transactions(opened, top):
    search, docs, tree, db, _ = opened
    root = tree.create_category("Top").uuid
    target = tree.create_category("C++", None if top else root).uuid
    leaf = tree.create_category("Leaf", target).uuid
    a, b = [tree.create_tag(name).uuid for name in ("Old", "New")]
    direct = docs.create("Direct", target)
    doc = docs.create("Deep", leaf, [a])
    original = f"[内部](shelf://document/{direct.uuid}) allocator"
    write(docs, doc.uuid, original)

    # 只比较 UUID，避免重名文档掩盖错误命中。
    def find(text):
        return {hit.uuid for hit in search.query(core.SearchQuery(text)).items}

    tree.rename_category(target, "Changed")
    assert not find("C++") and find("Changed allocator") == {doc.uuid}
    tree.move_category(target, root if top else None, 0)
    assert bool(find("Top")) == top
    tree.move_category(target, None if top else root, 0)
    tree.rename_tag(a, "Before")
    docs.change_tags([doc.uuid], [b], [])
    assert find("Before New") == {doc.uuid}
    tree.merge_tags(a, b)
    assert not find("Before") and find("New allocator") == {doc.uuid}
    docs.change_tags([doc.uuid], [], [b])
    assert not find("New")
    before = search.query().content_epoch
    db.execute("CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END")
    with pytest.raises(core.LibraryError):
        tree.delete_category(target)
    assert search.query().content_epoch == before and find("Changed") == {direct.uuid, doc.uuid}
    db.execute("DROP TRIGGER fail")
    tree.delete_category(target)
    assert not find("Changed") and find("未分类") == {direct.uuid}
    assert find("Leaf allocator") == {doc.uuid}
    assert docs.get(doc.uuid).body_md == original and docs.get(direct.uuid).category is None
    write(docs, doc.uuid, "replacement", "Updated")
    assert not find("Deep") and not find("allocator") and find("Updated replacement") == {doc.uuid}


# 空输入按库默认独立过滤，失效标签、空标点、取消和语法字符均不放宽条件。
def test_blank_and_cancelled(opened):
    search, docs, tree, _, session = opened
    a, b = [tree.create_tag(n).uuid for n in ("one", "two")]
    z = docs.create("z", None, [a, b])
    first = docs.create("a", None, [a])
    core.LibrarySettings(session).set_default_sort(core.SortSpec("title", "asc"))
    assert search.query().items[0].uuid == first.uuid
    rows = search.query(core.SearchQuery("　 ", "uncategorized", tag_uuids=[a, b])).items
    assert len(rows) == 1 and rows[0].uuid == z.uuid
    assert rows[0].relevance_score is None and not rows[0].matches
    for text in ("!!!", "***", "NOT", '" OR *', "title:z", "!!\x1f"):
        assert not search.query(core.SearchQuery(text)).items
    for q in (core.SearchQuery(tag_uuids=[str(uuid4())]), core.SearchQuery(page_size=0),
              core.SearchQuery("a\x00b"), core.SearchQuery(scope="favorites")):
        with pytest.raises(core.LibraryError):
            search.query(q)
    stop = core.CancelToken()
    stop.cancel()
    with pytest.raises(core.LibraryError) as exc:
        search.query(core.SearchQuery("z"), stop)
    assert exc.value.code == SAMPLE["cancel"] and search.query(core.SearchQuery("z")).items


# 并行读写时命中字段和回传标题必须同时属于一次提交，旧页不能混入新元数据。
def test_search_snapshot_during_saves(opened):
    search, docs, _, _, _ = opened
    note = docs.create("empty")
    write(docs, note.uuid, "needle", "even")

    # 每次在一个事务内翻转标题和正文，奇数 epoch 命中。
    def flip():
        for i in range(20):
            write(docs, note.uuid, "needle" if i % 2 else "other", "even" if i % 2 else "odd")

    with ThreadPoolExecutor(2) as pool:
        worker = pool.submit(flip)
        for _ in range(30):
            page = search.query(core.SearchQuery("needle"))
            assert [row.title for row in page.items] == (["even"] if page.content_epoch % 2 else [])
        worker.result()


# 批量移动随同一提交切换搜索路径，过期版本和失效目标均不扩大范围。
def test_move_and_index(opened):
    search, docs, tree, db, _ = opened
    sample = json.loads((Path(__file__).parents[1] / "contracts/batch.v1.json").read_bytes())
    category = tree.create_category("allocator").uuid
    ids = [docs.create(title).uuid for title in ("甲", "乙")]
    epoch = docs.list().content_epoch
    ack = docs.mutate_batch(ids, sample["action"], sample["value"], epoch, category)
    assert ack.changed_uuids == sorted(ids)
    assert sorted(r.uuid for r in search.query(core.SearchQuery("allocator")).items) == sorted(ids)
    stale = docs.mutate_batch(ids, "move", expected_epoch=epoch)
    assert stale.error.message_key == sample["stale"] and stale.unchanged_uuids == sorted(ids)
    assert docs.mutate_batch(ids, "move", category_uuid=str(uuid4())).error.code == "NotFound"
    assert docs.mutate_batch(ids, "move", category_uuid=sample["category_uuid"]).changed_uuids == sorted(ids)
    assert not search.query(core.SearchQuery("allocator")).items
    assert all(docs.get(key).revision == 1 for key in ids)


# 长原文的窗口必须按字节精确定位，保留三类来源并避免切断非 BMP 字符。
def test_excerpts_in_snapshot(opened):
    search, docs, tree, db, _ = opened
    body = ("📚" * 96 + " needle " + "书" * 120 + "\n\n`needle`\n\n"
            + "~~~cpp\nneedle\n~~~\n" + "📚" * 100)
    write(docs, docs.create("标题").uuid, body)
    hit = search.query(core.SearchQuery("needle")).items[0]
    assert hit.summary == body[:160]
    assert set(hit.excerpts) == set(SAMPLE["sources"])
    for source, (start, text) in hit.excerpts.items():
        assert body.encode()[start:].startswith(text.encode())
        assert len(text.encode()) <= SAMPLE["excerpt_max_bytes"]
        match = next(pos for pos in hit.matches["body"] if pos.source == source)
        assert text.encode()[match.start-start:match.end-start] == b"needle"
