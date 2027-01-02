import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest
import _markdownshelf_core as core
from test_assets import DATA
from test_transfer import library


# 约定四种范围及稳定的冲突和警告码。
EXPORT = json.loads((Path(__file__).parents[1] / "contracts/export.v1.json").read_bytes())


# 实际保存一份带受控资产和 UUID 目标的正式正文。
def write(docs, item, body, job=None, leases=()):
    docs.save(item.uuid, item.revision, body, "manual", core.EditToken(job or str(uuid4()), 1),
              asset_leases=list(leases))


# 全层级、保留目录、设备名、文件与子目录同名、代理对与稳定编号。
def test_export_paths(library, tmp_path):
    docs, tax, service = core.Document(library), core.Taxonomy(library), core.Export(library)
    parent = tax.create_category("Assets")
    child = tax.create_category("A.md", parent.uuid)
    other = tax.create_category("未分类")
    docs.create("A", parent.uuid)
    docs.create("a", parent.uuid)
    docs.create("con.txt", child.uuid)
    docs.create("LPT1", other.uuid)
    docs.create("..  ")
    docs.create("x/y*?")
    docs.create("📚" * 260)
    (tmp_path / "MarkdownShelf").mkdir()
    (tmp_path / "MarkdownShelf" / "已有").write_bytes(b"KEEP")
    snapshot = service.plan(core.ExportScope("all"), tmp_path)
    assert not snapshot.destination.exists() and snapshot.destination.name == "MarkdownShelf (2)"
    files = [entry.path.as_posix() for entry in snapshot.entries]
    assert files[:6] == ["Assets (2)/A (2).md", "Assets (2)/a (3).md", "Assets (2)/A.md/_con.txt.md",
                         "未分类 (2)/_LPT1.md", "未分类/_.md", "未分类/x_y__.md"]
    assert len(files[-1].encode("utf-16-le")) // 2 < 260
    assert [entry.path.as_posix() for entry in service.plan(core.ExportScope("all"), tmp_path).entries] == files
    result = service.run(snapshot)
    assert result.committed == 7 and result.images == 0
    assert (tmp_path / "MarkdownShelf" / "已有").read_bytes() == b"KEEP"
    assert all((snapshot.destination / entry.path).is_file() for entry in snapshot.entries)


# 移动发布目录后跨目录链接、同篇锚、共享图片仍能解析，范围外只留文字。
def test_export_content(library, tmp_path):
    docs, tax, service = core.Document(library), core.Taxonomy(library), core.Export(library)
    parent = tax.create_category("资料")
    child = tax.create_category("子 目录", parent.uuid)
    a, b, c = docs.create("一", parent.uuid), docs.create("二 #%", child.uuid), docs.create("外部目标")
    assets, job = core.Asset(library), str(uuid4())
    image = assets.stage(DATA, job)
    sample = f"[代码](shelf://document/{c.uuid})"
    body = (f"[自己](shelf://document/{a.uuid}#节%20一)\n"
            f"[子项](shelf://document/{b.uuid})\n[外部](shelf://document/{c.uuid})\n"
            f"![图]({image.uri})\n\n`{sample}`\n\n[网页](https://example.com)\n")
    write(docs, a, body, job, [image.lease_id])
    assets.release_job(job)
    write(docs, b, f"![共享]({image.uri})\n[上级](shelf://document/{a.uuid})\n[丢失](shelf://document/{uuid4()})")
    scope = core.ExportScope("category", category_uuid=parent.uuid)
    plan = service.plan(scope, tmp_path)
    result = service.run(plan)
    assert result.committed == 2 and result.images == 1
    assert [r.reason for r in result.link_issues] == [EXPORT["outside"], "link.target_missing"]
    root = plan.destination.rename(tmp_path / "移走")
    first, second = [root / item.path for item in result.items]
    lines = first.read_text("utf-8").splitlines()
    assert lines[2] == "外部" and sample in lines[5] and "[网页](https://example.com)" in lines[7]
    assert "%20" in lines[1] and "%23%25" in lines[1]
    for n, target in ((0, first), (1, second), (3, root / "assets" / (image.uuid + ".gif"))):
        parts = urlsplit(lines[n].split("](")[1][:-1])
        assert (first.parent / unquote(parts.path)).resolve() == target
        if not n:
            assert parts.fragment == "%E8%8A%82%20%E4%B8%80"
    assert (root / "assets" / (image.uuid + ".gif")).read_bytes() == DATA
    assert len([p for p in root.rglob("*") if p.is_file()]) == 3
    single = service.plan(core.ExportScope("single", [a.uuid]), tmp_path)
    (library.info.root / "assets" / (image.uuid + ".gif")).unlink()
    report = service.run(single)
    assert report.images == 0 and report.image_issues[0].reason == EXPORT["missing"]
    assert (single.destination / single.entries[0].path).read_text("utf-8").splitlines()[1:4] == ["子项", "外部", "图"]
    assert docs.get(a.uuid).body_md == body


# 用户预览后改动范围、取消、暂存截短和目标被抢占都必须保护既有文件。
def test_export_rollback(library, tmp_path):
    docs, service = core.Document(library), core.Export(library)
    first = docs.create("A")
    write(docs, first, "unchanged")
    scope = core.ExportScope("all")
    old = service.plan(scope, tmp_path)
    docs.create("B")
    with pytest.raises(core.LibraryError) as stale:
        service.run(old)
    assert stale.value.message_key == EXPORT["stale"]
    with pytest.raises(core.LibraryError):
        service.plan(core.ExportScope("selected", [first.uuid], content_epoch=old.content_epoch), tmp_path)
    with pytest.raises(core.LibraryError):
        service.plan(scope, library.info.root / "assets")
    plan = service.plan(scope, tmp_path)
    token = core.CancelToken()
    with pytest.raises(core.LibraryError) as cancelled:
        service.run(plan, token, lambda n, total: token.cancel() if n == total else None)
    assert cancelled.value.code == "Cancelled" and not plan.destination.exists()
    assert not list(tmp_path.glob(".markdownshelf-stage-*"))

    # 模拟磁盘写入不完整，文件数正确也不能发布。
    def truncate(n, total):
        if n == 1:
            stage, = tmp_path.glob(".markdownshelf-stage-*")
            (stage / plan.entries[0].path).write_bytes(b"x")

    with pytest.raises(core.LibraryError) as short:
        service.run(plan, progress_sink=truncate)
    assert short.value.message_key == EXPORT["io"] and not plan.destination.exists()
    assert not list(tmp_path.glob(".markdownshelf-stage-*"))

    # 最后一次回调和发布之间外部程序创建目标，不允许覆盖或删除。
    def occupy(n, total):
        if n == total:
            plan.destination.mkdir()
            (plan.destination / "已有").write_bytes(b"KEEP")

    with pytest.raises(core.LibraryError):
        service.run(plan, progress_sink=occupy)
    assert (plan.destination / "已有").read_bytes() == b"KEEP"
    assert not list(tmp_path.glob(".markdownshelf-stage-*"))
    assert len(docs.list().items) == 2


# 首篇写出后另一线程真正保存第二篇，导出仍读取同一个 WAL 快照。
def test_export_concurrent_save(library, tmp_path):
    docs, service = core.Document(library), core.Export(library)
    docs.create("A")
    second = docs.create("B")
    write(docs, second, "预览时正文")
    saved = docs.get(second.uuid)
    plan = service.plan(core.ExportScope("all"), tmp_path)
    with ThreadPoolExecutor(max_workers=1) as writer:
        # 同一会话的另一线程使用独立写连接，必须在导出继续前提交。
        def save_second(n, total):
            if n == 1:
                writer.submit(write, docs, saved, "并发提交的新正文").result(timeout=5)

        report = service.run(plan, progress_sink=save_second)
    assert report.committed == 2
    assert (plan.destination / plan.entries[1].path).read_text("utf-8") == "预览时正文"
    assert docs.get(second.uuid).body_md == "并发提交的新正文"


# 同名同大小的外来条目不能被发布或误删，其他本次创建的文件仍应清理。
def test_export_substitution(library, tmp_path):
    docs, service = core.Document(library), core.Export(library)
    write(docs, docs.create("A"), "mine")
    docs.create("B")
    plan = service.plan(core.ExportScope("all"), tmp_path)
    external = tmp_path / "外来文件"
    external.write_bytes(b"KEEP")

    # 替换时路径不变，使用已经存在的另一个文件保证物理身份不同。
    def substitute(n, total):
        if n == total:
            stage, = tmp_path.glob(".markdownshelf-stage-*")
            external.replace(stage / plan.entries[0].path)

    with pytest.raises(core.LibraryError) as swapped:
        service.run(plan, progress_sink=substitute)
    assert swapped.value.message_key == EXPORT["io"] and not plan.destination.exists()
    stage, = tmp_path.glob(".markdownshelf-stage-*")
    assert (stage / plan.entries[0].path).read_bytes() == b"KEEP"
    assert not (stage / plan.entries[1].path).exists()
