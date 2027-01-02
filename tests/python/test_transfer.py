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
