import hashlib
import json
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
import _markdownshelf_core as core


# 对照公开的导入契约，使用真实暂存扩展。
CONTRACT = json.loads((Path(__file__).parents[1] / "contracts/import.v1.json").read_bytes())


# 每个测试独占新库，原文件存放在库目录以外。
@pytest.fixture
def library(tmp_path):
    root = core.Library.create(tmp_path, "库").root
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    core.Search(session).initialize_empty()
    try:
        yield session
    finally:
        session.close()


# BOM、手动解码、按 LF 查重及物理别名均不修改正式数据。
def test_scan(library, tmp_path):
    folder = tmp_path / "来源"
    child = folder / "子目录"
    child.mkdir(parents=True)
    for ext, enc in zip(CONTRACT["extensions"], ("utf-8-sig", "utf-16", "gb18030")):
        (child / ("同名" + ext)).write_bytes("标题\r\n正文".encode(enc))
    (child / "忽略.html").write_text("abc")
    subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(child / "返回"), str(folder)],
                   check=True, capture_output=True)
    (folder / "副本.MD").hardlink_to(child / "同名.md")
    (folder / "文本.txt").write_bytes(b"\xfe\xff" + "中文📘".encode("utf-16be"))
    docs = core.Document(library)
    item = docs.create("原题")
    docs.save(item.uuid, 1, "标题\n正文", "manual", core.EditToken(str(uuid4()), 1))
    service = core.Import(library)
    plan = service.plan([folder, child])
    assert len(plan.items) == 4
    assert sum(bool(i.error) for i in plan.items) == 1
    assert sum(bool(i.matches) for i in plan.items) == 2
    first = plan.items[0]
    options = core.ImportOptions(CONTRACT["encodings"][1], {first.source_key: "新题"})
    other = service.plan([folder], options)
    assert other.plan_id != plan.plan_id and other.items[0].source_key == first.source_key
    assert other.items[0].title_override == "新题"
    assert not any(i.error for i in other.items)
    assert sum(bool(i.duplicate_of) for i in other.items) == 2
    assert sum(i.fingerprint == hashlib.sha256("标题\n正文".encode()).hexdigest() for i in other.items) == 3
    with pytest.raises(core.LibraryError) as bad:
        service.title(first, "")
    assert bad.value.code == CONTRACT["empty_title"]
    assert len(docs.list().items) == 1 and docs.get(item.uuid).revision == 2


# 预取消与进度回调取消都不产生可提交的半成品。
def test_scan_cancel(library, tmp_path):
    path = tmp_path / "a.md"
    path.write_bytes(b"abc")
    for early in (True, False):
        token = core.CancelToken()
        if early:
            token.cancel()
        with pytest.raises(core.LibraryError) as stopped:
            core.Import(library).plan([path], cancel_token=token, progress_sink=lambda *_: token.cancel())
        assert stopped.value.code == CONTRACT["cancel"]
    with closing(sqlite3.connect(library.info.root / "library.db")) as db:
        assert db.execute("SELECT count(*) FROM documents").fetchone() == (0,)


# 生成默认新建决策，标题按文件名指定，可显式传空值验证失败。
def create_rows(plan, **titles):
    return [core.ImportResolution(i.candidate_id, "create", title_override=titles.get(i.default_title))
            for i in plan.items]


# 保留代码、H1、外链和缺图的转义，按地址而非标题建立循环链接。
def test_import_commit(library, tmp_path):
    from test_assets import DATA
    docs, service = core.Document(library), core.Import(library)
    old = docs.create("已有")
    folder = tmp_path / "文档"
    folder.mkdir()
    pic = tmp_path / "图 1.gif"
    pic.write_bytes(DATA)
    a, b = folder / "a.md", folder / "b 文.markdown"
    keep = r"![丢失](missing\(1\).png)"
    text = (f"# 原始 H1\n[目标](b%20文.markdown#spot)\n![图](../图%201.gif)\n📘 {keep}\n"
            f"[保留](shelf://document/{old.uuid}) [未知](other) [无效](lost.md) [格式](file.pdf)\n"
            "[站点](https://example.com) [锚](#spot) `[代码](b.md)`\n```\n[x](bad.md)\n```\n")
    a.write_bytes(text.encode())
    b.write_bytes(b"[a](a.md) ![pic](../%E5%9B%BE%201.gif)")
    plan = service.plan([folder])
    assert plan.links == 6 and pic in plan.images
    tree = core.Taxonomy(library)
    cat = tree.create_category("目录")
    tag = tree.create_tag("测试")
    report = service.commit(plan, create_rows(plan, a="Same", **{"b 文": "Same"}), cat.uuid, [tag.uuid])
    assert report.committed == 2 and report.images == 2
    first, second = [docs.get(i.uuid) for i in report.items]
    assert first.title == second.title == "Same" and first.category.uuid == cat.uuid
    assert [t.uuid for t in first.tags] == [tag.uuid]
    assert first.body_md.startswith(f"# 原始 H1\n[目标](shelf://document/{second.uuid}#spot)")
    assert first.uuid in second.body_md and keep in first.body_md and a.read_bytes() == text.encode()
    assert "`[代码](b.md)`" in first.body_md and "[x](bad.md)" in first.body_md
    assert report.link_summary == dict(converted=2, already_valid=1, unsupported_format=1,
                                       target_missing=1, unrecognized=1, retained_original=4)
    missing, = report.image_issues
    assert (missing.source_path, missing.line, missing.column, missing.reason, missing.address) == (
        a, 4, 9, "image.missing", r"missing\(1\).png")
    assert len(report.link_issues) == 4
    assert all(getattr(missing, k) == v for k, v in CONTRACT["issue"].items())
    assert {r.uuid for r in core.Search(library).query(core.SearchQuery("same")).items} == {first.uuid, second.uuid}
    with closing(sqlite3.connect(library.info.root / "library.db")) as db:
        assert db.execute("SELECT count(*) FROM assets").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM document_assets").fetchone() == (2,)
        assert db.execute("SELECT title_sort_key FROM documents WHERE uuid=?", (first.uuid,)).fetchone() == ("same",)
    again = service.plan([a]).items[0]
    assert again.matches[0].uuid == first.uuid
    docs.save(first.uuid, first.revision, first.body_md, "manual", core.EditToken(str(uuid4()), 1), "重命名")
    assert service.plan([a]).items[0].matches[0].uuid == first.uuid
    docs.save(first.uuid, first.revision + 1, "用户修改", "manual", core.EditToken(str(uuid4()), 1))
    assert not service.plan([a]).items[0].matches


# 授权匹配覆盖、跳过及显式映射分别检查旧标题、版本保护、来源变化和回滚。
def test_import_update(library, tmp_path):
    service, docs = core.Import(library), core.Document(library)
    a, b = tmp_path / "a.txt", tmp_path / "b.md"
    a.write_bytes(b"old")
    b.write_bytes(b"[old](a.txt)")
    plan = service.plan([a])
    key = service.commit(plan, create_rows(plan, a="原题")).items[0].uuid
    with closing(sqlite3.connect(library.info.root / "library.db", isolation_level=None)) as db:
        for name in (None, "新标题"):
            plan = service.plan([a])
            item = plan.items[0]
            rev = item.matches[0].revision
            choice = core.ImportResolution(item.candidate_id, "update", key, rev, name)
            assert service.commit(plan, [choice]).committed == 1
            assert docs.get(key).title == (name or "原题")
            assert service.commit(plan, [choice]).items[0].rolled_back
        assert db.execute("SELECT count(*) FROM document_versions").fetchone() == (2,)
        plan = service.plan([a, b])
        one, two = plan.items
        result = service.commit(plan, [core.ImportResolution(one.candidate_id, "skip", key, 3),
                                       core.ImportResolution(two.candidate_id, "create")])
        assert result.link_summary["converted"] == 1 and docs.get(key).revision == 3
        with pytest.raises(core.LibraryError):
            service.commit(plan, create_rows(plan, a=""))
        db.execute("CREATE TRIGGER fail BEFORE INSERT ON documents WHEN NEW.title='b' BEGIN SELECT raise(ABORT,'fail'); END")
        actions = [core.ImportResolution(one.candidate_id, "update", key, 3, "错误标题"),
                   core.ImportResolution(two.candidate_id, "create")]
        failed = service.commit(plan, actions)
        assert all(i.rolled_back for i in failed.items) and not failed.link_summary["converted"]
        assert docs.get(key).title == "新标题" and docs.get(key).revision == 3
        assert db.execute("SELECT count(*) FROM document_versions").fetchone() == (2,)
        db.execute("DROP TRIGGER fail")
        b.write_bytes(b"changed")
        assert service.commit(plan, actions).committed == 0 and docs.get(key).revision == 3


# 先完成独立组，取消后剩余组没有任何持久化副作用。
def test_import_partial(library, tmp_path):
    for name in "abc":
        (tmp_path / f"{name}.md").write_text(name)
    service = core.Import(library)
    plan = service.plan([tmp_path])
    token = core.CancelToken()
    result = service.commit(plan, create_rows(plan), cancel_token=token, progress_sink=lambda *_: token.cancel())
    assert result.committed == 1 and result.cancelled
    assert [r.status for r in result.items] == ["committed", "cancelled", "cancelled"]
    assert len(core.Document(library).list().items) == 1


# 一组带图片的写入出错，未提交资源随作业回收，未链接的另一组独立完成。
def test_import_asset_failure(library, tmp_path):
    from test_assets import DATA
    (tmp_path / "pic.gif").write_bytes(DATA)
    (tmp_path / "a.md").write_bytes(b"[b](b.md) ![pic](pic.gif)")
    (tmp_path / "b.md").write_bytes(b"b")
    (tmp_path / "c.md").write_bytes(b"![web](https://example.org/test.png) ![bad](bad.gif)")
    (tmp_path / "bad.gif").write_bytes(b"GIF89a broken;")
    service = core.Import(library)
    plan = service.plan([tmp_path])
    with closing(sqlite3.connect(library.info.root / "library.db", isolation_level=None)) as db:
        db.execute("CREATE TRIGGER fail BEFORE INSERT ON documents WHEN NEW.title='b' BEGIN SELECT raise(ABORT,'fail'); END")
        result = service.commit(plan, create_rows(plan))
        assert [i.status for i in result.items] == ["failed", "failed", "committed"]
        assert result.images == result.link_summary["converted"] == 0
        assert [i.reason for i in result.image_issues] == ["image.offline", "image.invalid"]
        for table in ("assets", "asset_leases", "asset_pending", "document_assets"):
            assert db.execute("SELECT count(*) FROM " + table).fetchone() == (0,)
        assert not list((library.info.root / "assets").glob("*.gif"))
