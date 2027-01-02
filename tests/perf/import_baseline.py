"""Windows Release 空库导入基准。使用真实 Qt 表单、同库队列和独立临时库。"""

import hashlib
import json
import random
import sqlite3
from contextlib import closing
from time import perf_counter

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from _markdownshelf_core import Search, SearchQuery, Taxonomy
from large_baseline import tree_mib, desktop
from search_baseline import COUNT, SEED, MIB, distribution, markdown, uid
from test_shelf import settle


# 复用搜索语料，把原来的 UUID 链接换为每百篇成环的相对链接。
def generate(folder):
    folder.mkdir()
    sizes = [1024] * 1000 + [4096] * 8000 + [32768] * 1000
    random.Random(SEED).shuffle(sizes)
    total = 0
    checksum = hashlib.sha256()
    for i, size in enumerate(sizes):
        target = i // 100 * 100 + (i + 1) % 100
        body = markdown(i, size).replace("shelf://document/" + uid((i + 1) % COUNT), f"{target:05}.md")
        data = body.encode().ljust(size)
        (folder / f"{i:05}.md").write_bytes(data)
        checksum.update(data)
        total += len(data)
    images = 0
    for n in range(101):
        path = folder / (f"pic{n}.svg" if n < 100 else "shared.svg")
        data = (f'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8">'
                f'<rect width="8" height="8" fill="#{n:06x}"/></svg>').encode()
        path.write_bytes(data)
        images += len(data)
    return total, images, checksum.hexdigest()


# 三次独立库均经真实表单导入，计时含扫描、提交、索引、最终报告和搜索。
@pytest.mark.parametrize("run", range(3))
def test_import_baseline(desktop, qtbot, tmp_path, run):
    folder = tmp_path / "来源"
    total, images, checksum = generate(folder)
    shelf, session = desktop()
    root = session.info.root
    search = Search(session)
    search.initialize_empty()
    tree = Taxonomy(session)
    cat = None
    for name in ("技术", "笔记", "C++"):
        cat = tree.create_category(name, cat.uuid if cat else None)
    for name in ("示例", "文档"):
        tree.create_tag(name)
    shelf.refresh_navigation()
    settle(qtbot, shelf)
    controller = shelf.transfers
    controller.show_import()
    dialog = controller.dialog
    dialog.category.setCurrentIndex(dialog.category.findData(cat.uuid))
    for tag in dialog.tags.actions():
        tag.setChecked(True)
    times, memory, feedback, disk = [], [tree_mib()[0]], [], []
    button = QPushButton("反馈", dialog)
    button.setCheckable(True)
    button.show()

    # 每轮真实鼠标事件到按钮信号的延迟，心跳同时捕获调度停顿。
    def tick():
        start = perf_counter()
        times.append(start)
        QTest.mouseMove(button)
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        feedback.append((perf_counter() - start) * 1000)
        if len(times) % 5 == 1:
            memory.append(tree_mib()[0])
            disk.append(sum(p.stat().st_size for p in root.glob("library.db*") if p.is_file()))

    timer = QTimer(interval=16)
    timer.timeout.connect(tick)
    timer.start()
    start = perf_counter()
    dialog.include([folder])
    qtbot.waitUntil(lambda: not controller.ticket, timeout=180000)
    planned = perf_counter()
    assert len(dialog.model.rows) == COUNT
    dialog.confirm.click()
    qtbot.waitUntil(lambda: not controller.ticket, timeout=240000)
    assert dialog.report and "已导入 10000 篇" in dialog.status.text(), dialog.status.text()
    assert "已转换 10000" in dialog.status.text() and "已改写 10100" in dialog.status.text()
    assert not dialog.grab().isNull()
    assert search.query(SearchQuery("item09999")).items
    elapsed = perf_counter() - start
    timer.stop()
    with closing(sqlite3.connect(root / "library.db")) as db:
        for table, n in (("documents", COUNT), ("search_fts_a", COUNT), ("assets", 101),
                         ("document_assets", 10100), ("document_tags", 20000)):
            assert db.execute("SELECT count(*) FROM " + table).fetchone() == (n,)
        digest = hashlib.sha256()
        for title, key, body, fingerprint, sha in db.execute(
                "SELECT title,uuid,body_md,import_fingerprint,body_sha256 FROM documents ORDER BY title"):
            data = (folder / (title + ".md")).read_bytes()
            digest.update(data)
            assert hashlib.sha256(data).hexdigest() == fingerprint
            assert hashlib.sha256(body.encode()).hexdigest() == sha
            assert "shelf://document/" in body and "shelf-asset://" in body
        assert digest.hexdigest() == checksum
    dialog.reject()
    settle(qtbot, shelf)
    beats = [(b - a) * 1000 for a, b in zip(times, times[1:])]
    print(json.dumps(dict(run=run, bytes=total, images=images, sha=checksum, scan_s=planned-start,
                          commit_s=elapsed-(planned-start), seconds=elapsed, docs_s=COUNT/elapsed,
                          heartbeat=distribution(beats), input=distribution(feedback),
                          missed=sum(max(0, round(t/16)-1) for t in beats),
                          db_mib=max(disk)/MIB, memory=[memory[0], max(memory), tree_mib()[0]])), flush=True)


# 每轮在第一笔提交已经返回后发起取消，采样取消提示与清理到报告的两段时间。
def test_cancel_baseline(desktop, qtbot, tmp_path, monkeypatch):
    from threading import Event
    from markdownshelf.jobs import JobContext

    shelf, session = desktop()
    Search(session).initialize_empty()
    reached = Event()
    original = JobContext.transfer_progress

    # 工作线程在组间等待窗口送出取消，最长五秒，超时视为测试失败。
    def hold(ctx, done, total):
        original(ctx, done, total)
        reached.set()
        assert ctx.wait_cancelled(5)

    monkeypatch.setattr(JobContext, "transfer_progress", hold)
    values = []
    for n in range(30):
        reached.clear()
        paths = [tmp_path / f"{n}-{k}.md" for k in "ab"]
        for path in paths:
            path.write_text(path.stem)
        controller = shelf.transfers
        controller.show_import()
        dialog = controller.dialog
        dialog.include(paths)
        qtbot.waitUntil(lambda: controller.ticket is None)
        dialog.confirm.click()
        qtbot.waitUntil(reached.is_set)
        cancel = dialog.actions.itemAt(dialog.actions.count() - 2).widget()
        start = perf_counter()
        QTest.mouseClick(cancel, Qt.MouseButton.LeftButton)
        assert "取消中" in dialog.status.text()
        feedback = perf_counter()
        qtbot.waitUntil(lambda: controller.ticket is None)
        assert "已导入 1 篇" in dialog.status.text() and "未提交 1" in dialog.status.text()
        values.append(((feedback - start) * 1000, (perf_counter() - start) * 1000))
        dialog.reject()
        settle(qtbot, shelf)
    assert len(shelf.docs.list().items) == 30
    print(json.dumps(dict(cancel_ms=[distribution(column) for column in zip(*values)])), flush=True)
