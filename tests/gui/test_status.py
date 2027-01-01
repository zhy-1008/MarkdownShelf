import json
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt

from test_saving import replace
from test_shelf import desktop, editor, script, settle


# 真实编辑器与 Node 共用码点和行数样本，校验空正文、未保存输入和过期消息。
def test_status_counts(desktop, qtbot):
    shelf, _ = desktop(True)
    view = editor(qtbot, shelf, shelf.model.items[0].uuid)
    bridge, page = view.bridge, shelf.workspace.page
    path = Path(__file__).parents[1] / "contracts/statistics.v1.json"
    for row in json.loads(path.read_text("utf-8")):
        if row["text"]:
            replace(qtbot, view, row["text"])
        words, chars, lines = row["words"], row["characters"], row["lines"]
        qtbot.waitUntil(lambda: bridge.counts == (words, chars, lines))
        assert page.counts.text().split() == [str(words), "字", str(chars), "字符", str(lines), "行"]
        assert page.state.text() == ("未保存" if row["text"] else "已保存")
        assert page.counts.accessibleName() == page.counts.text()
    event = dict(bridge._identity, kind="statistics", edit_seq=bridge.edit_seq, words=6, characters=13, lines=2)
    for change in (dict(words=True), dict(words=-1), dict(words=14), dict(characters=14),
                   dict(lines=1), dict(extra=0), dict(edit_seq=0), dict(editor_generation=0)):
        assert not bridge.post(json.dumps(event | change))
    assert bridge.counts == (6, 13, 2)


# 底部按钮等待实际模式，查找栏跟随换行工具栏，不裁掉末行或产生外层滚动条。
def test_status_mode_find(desktop, qtbot):
    shelf, _ = desktop(True)
    key = shelf.model.items[0].uuid
    view = editor(qtbot, shelf, key)
    bridge, page = view.bridge, shelf.workspace.page
    assert page.mode.text() == "即时渲染"
    text = "# 第一节\n\n正文📚\n\n## 末节\n"
    replace(qtbot, view, text)
    assert page.mode.text() == "Markdown 源码"
    qtbot.waitUntil(lambda: bridge.counts is not None and bridge.toolbar_height > 0)
    stats = page.counts.text()
    shelf.window.activateWindow()
    view.setFocus()
    qtbot.waitUntil(lambda: shelf.window.isActiveWindow())
    qtbot.keyClick(view.focusProxy(), Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(page.find.isVisible)
    page.find.query.setText("末节")
    for mode, title in (("ir", "即时渲染"), ("source", "Markdown 源码")):
        page.mode.click()
        qtbot.waitUntil(lambda: bridge.mode == mode and page.find.count.text() == "1 / 1")
        assert page.mode.text() == title and page.counts.text() == stats
        assert page.find.y() >= bridge.toolbar_height
        assert script(qtbot, view, """(() => {
            const main = document.querySelector('main');
            return document.body.classList.contains('finding') && main.scrollHeight <= main.clientHeight + 1
                && document.documentElement.scrollHeight === innerHeight;
        })()""")
    page.find.step("clear")
    shelf.page.view.themes.toggle()
    assert page.state.text() == "未保存" and page.counts.text() == stats
    assert bridge.markdown == text and bridge.edit_seq == 1 and shelf.docs.get(key).revision == 1
    replace(qtbot, view, "<span>保留原文</span>")
    page.mode.click()
    qtbot.waitUntil(lambda: bool(script(qtbot, view, "document.getElementById('notice').textContent")))
    assert bridge.mode == "source" and page.mode.text() == "Markdown 源码"
    assert bridge.edit_seq == 2 and bridge.dirty


# 只延迟正式提交，检查后续输入、草稿保护和后台页确认对可见状态的影响。
def test_status_ack(desktop, qtbot, monkeypatch):
    shelf, _ = desktop(True)
    a, b = [row.uuid for row in shelf.model.items[:2]]
    ws = shelf.workspace
    ws.set_autosave(False)
    view = editor(qtbot, shelf, a)
    page, submit, captured = ws.page, shelf.submit, []

    # 在断言中显式调用原始写入和结果回调，其余任务继续使用实际队列。
    def intercept(title, action, done, **options):
        if title == "保存文档":
            captured.append((action, done))
            return
        return submit(title, action, done, **options)

    monkeypatch.setattr(shelf, "submit", intercept)
    replace(qtbot, view, "第一版")
    ws.manual()
    assert page.state.text() == "正在保存…"
    replace(qtbot, view, "第二版")
    assert page.state.text() == "未保存"
    action, done = captured.pop()
    done(action())
    assert page.state.text() == "未保存" and view.bridge.saved_seq == 1
    ws.tabs[a].save.draft()
    settle(qtbot, shelf)
    assert ws.tabs[a].save.protected == 2 and page.state.text() == "未保存"
    ws.manual()
    other = editor(qtbot, shelf, b)
    replace(qtbot, other, "乙")
    qtbot.waitUntil(lambda: other.bridge.counts == (1, 1, 1))
    action, done = captured.pop()
    done(action())
    assert not view.bridge.dirty and other.bridge.dirty
    assert page.state.text() == "未保存" and page.counts.text().split()[0] == "1"
    editor(qtbot, shelf, a)
    assert page.state.text() == "已保存" and page.counts.text().split()[0] == "3"
    assert shelf.docs.get(a).body_md == "第二版" and shelf.docs.get(b).body_md == ""


# 编辑页空闲时只保留一行，进行中任务、明确反馈和返回书架仍有全局提示。
def test_status_layout(desktop, qtbot):
    shelf, _ = desktop(True)
    editor(qtbot, shelf, shelf.model.items[0].uuid)
    page, status = shelf.workspace.page, shelf.window.statusBar()
    assert status.isHidden() and page.strip.width() == page.width()
    assert page.strip.geometry().top() > page.splitter.geometry().bottom()
    release = Event()
    shelf.submit("读取图片", lambda: release.wait(5), lambda _: None)
    try:
        qtbot.waitUntil(status.isVisible)
        assert shelf.window.cancel_job.isVisible() and "读取图片" in status.currentMessage()
    finally:
        release.set()
    settle(qtbot, shelf)
    assert status.isHidden()
    shelf.workspace.invalid_link()
    assert status.isVisible() and "失效" in status.currentMessage()
    shelf.home()
    settle(qtbot, shelf)
    assert status.isVisible() and not page.strip.isVisible()


# 实际 SQLite 事务失败后，切换主题和草稿写入不能消除错误，重试成功才能展示已保存。
def test_status_retry(desktop, qtbot):
    shelf, session = desktop(True)
    key = shelf.model.items[0].uuid
    view = editor(qtbot, shelf, key)
    page = shelf.workspace.page
    replace(qtbot, view, "事务回滚")
    with closing(sqlite3.connect(session.info.root / "library.db", isolation_level=None)) as db:
        db.execute("CREATE TRIGGER stop BEFORE UPDATE OF body_md ON documents BEGIN SELECT raise(ABORT,'fail'); END")
        shelf.workspace.manual()
        settle(qtbot, shelf)
        shelf.page.view.themes.toggle()
        assert "保存失败" in page.state.text() and page.retry.isVisible()
        assert page.strip.property("panel") == "failure" and page.state.accessibleName() == page.state.text()
        assert shelf.docs.get(key).revision == 1 and view.bridge.dirty
        db.execute("DROP TRIGGER stop")
    page.retry.click()
    settle(qtbot, shelf)
    assert shelf.docs.get(key).body_md == "事务回滚"
    assert page.state.text() == "已保存" and not page.retry.isVisible()
    assert page.strip.property("panel") == "normal" and not view.bridge.dirty
