"""用隔离万篇库测量搜索首屏和编辑器首次输入。通过 pytest 单独执行。"""

import json
from time import perf_counter

from PySide6.QtCore import Qt

import _markdownshelf_core as core
from markdownshelf.app.bootstrap import create_window
from markdownshelf.app.diagnostics import new_operation_id
from markdownshelf.controllers.shelf import ShelfController
from markdownshelf.editor.resources import register_schemes
from markdownshelf.ui.components.base import Button
from markdownshelf.ui.theme import ThemeManager
from search_baseline import COUNT, distribution, fixture, uid

register_schemes()


# 同一跨字段查询重复回车，每轮等实际发布并绘制首屏，再核查命中身份和字节位置。
def measure_search(qtbot, search):
    search.show()
    search.edit.setText("C++ allocator")
    expected = {uid(i) for i in range(0, COUNT, 10)}
    samples = []
    for _ in range(30):
        start = perf_counter()
        qtbot.keyClick(search.edit, Qt.Key.Key_Return)
        qtbot.waitUntil(lambda: search.ticket is None, timeout=15000)
        assert search.page.results.isEnabled() and not search.page.results.grab().isNull()
        samples.append((perf_counter() - start) * 1000)
        assert len(search.model.items) == 30
        for item in search.model.items:
            assert item.uuid in expected
            hit = item.matches["body"][0]
            index = int(item.title.split()[1])
            assert hit.start == len(f"# 技术笔记 {index}\n\n".encode())
            assert hit.end - hit.start == len("allocator")
    search.clear()
    return distribution(samples)


# 每次新建一页并在可编辑区域输入，等到 WebChannel 收到正文并抓取视图才停表。
def measure_editor(qtbot, shelf):
    key = uid(0)
    body = "中文笔记 abcdef " * 204 + "example phrase.\n"
    assert len(body.encode()) == 4096
    shelf.docs.save(key, 1, body, "manual", core.EditToken(uid(50000), 1))
    ws = shelf.workspace
    samples = []
    for _ in range(31):
        qtbot.waitUntil(lambda: not shelf.pending, timeout=15000)
        start = perf_counter()
        shelf.open_document(key)
        qtbot.waitUntil(lambda: ws.current == key and ws.tabs[key].view.bridge.loaded, timeout=15000)
        view = ws.tabs[key].view
        assert view.bridge.mode == "ir"
        view.page().runJavaScript("""
            const pre = document.querySelector('#ir .vditor-ir pre');
            pre.focus();
            getSelection().collapse(pre.querySelector('p').firstChild, 0);
            document.execCommand('insertText', false, '录入');
        """)
        qtbot.waitUntil(lambda: view.bridge.markdown.startswith("录入"), timeout=15000)
        assert not view.grab().isNull()
        samples.append((perf_counter() - start) * 1000)
        ws.remove([key])
        assert not ws.tabs
    assert shelf.docs.get(key).body_md == body
    return round(samples[0], 3), distribution(samples[1:])


# 只在隔离临时库自动丢弃合成输入，索引建立和夹具写入均在计时之外。
def test_workspace_baseline(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr("markdownshelf.controllers.workspace.ask_save", lambda *args: "discard")
    root = fixture(tmp_path)
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    window = create_window(tmp_path / "app.exe", new_operation_id())
    qtbot.addWidget(window)
    try:
        assert core.Search(session).rebuild().documents == COUNT
        shelf = ShelfController(window, session, ThemeManager(window, tmp_path / "config.json"),
                                Button(session.info.display_name))
        window.resize(1280, 800)
        window.show()
        qtbot.waitUntil(lambda: not shelf.pending and shelf.model.epoch >= 0, timeout=15000)
        print(json.dumps(dict(search_ms=measure_search(qtbot, shelf.search))), flush=True)
        cold, hot = measure_editor(qtbot, shelf)
        print(json.dumps(dict(first_editor_ms=cold, warm_editor_ms=hot)), flush=True)
    finally:
        window.close()
        session.close()
