import json
import sqlite3
from contextlib import closing
from uuid import uuid4

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from _markdownshelf_core import EditToken
from markdownshelf.ui.components.base import Button
from markdownshelf.ui.pages.workspace import ask_save
from test_shelf import desktop, editor, script, settle


# 用真实源码输入事件替换编辑区，等待 WebChannel 的编辑确认。
def replace(qtbot, view, text):
    if view.bridge.mode != "source":
        script(qtbot, view, "document.getElementById('plain').click()")
        qtbot.waitUntil(lambda: view.bridge.mode == "source")
    script(qtbot, view, """{
        const a = document.querySelector('#source textarea');
        a.focus(); a.select(); document.execCommand('insertText', false, %s);
    }""" % json.dumps(text))
    qtbot.waitUntil(lambda: view.bridge.markdown == text)


# 手动推进单次时钟，在真实工作线程核对正式提交、重复请求和切页抢先保存。
def test_automatic_and_switch(desktop, qtbot):
    s, _ = desktop(True)
    a, b = [row.uuid for row in s.model.items[:2]]
    view = editor(qtbot, s, a)
    save = s.workspace.tabs[a].save
    replace(qtbot, view, "计时")
    assert save.timer.isActive() and save.timer.interval() == 10000
    replace(qtbot, view, "计时📚")
    assert save.timer.remainingTime() > 9500 and s.docs.get(a).revision == 1
    save.timer.timeout.emit()
    s.workspace.manual()
    settle(qtbot, s)
    assert s.docs.get(a).revision == 2 and not view.bridge.dirty
    replace(qtbot, view, "离开时提交")
    editor(qtbot, s, b)
    assert not save.timer.isActive() and s.docs.get(a).body_md == "离开时提交"
    assert view.bridge.saved_seq == 3 and "未保存" not in s.workspace.page.tabs.accessibleTabName(0)


# 控制任务结果的送达时机，验证一篇只有一个提交，旧序号不能清除新输入。
def test_save_barriers(desktop, qtbot, monkeypatch):
    s, _ = desktop(True)
    key = s.model.items[0].uuid
    view = editor(qtbot, s, key)
    ws = s.workspace
    captured = []
    submit = s.submit

    # 捕获正文写入，保留其余工作区刷新任务的真实路径。
    def intercept(title, action, done, **options):
        if title == "保存文档":
            captured.append((action, done))
            return
        return submit(title, action, done, **options)

    monkeypatch.setattr(s, "submit", intercept)
    for body in ("第一笔", "第二笔", "第三笔"):
        replace(qtbot, view, body)
        ws.manual()
        ws.manual()
    for seq in range(1, 4):
        assert len(captured) == 1
        action, done = captured.pop()
        done(action())
        assert view.bridge.saved_seq == seq and view.bridge.dirty == (seq < 3)
    settle(qtbot, s)
    assert s.docs.get(key).revision == 4 and s.docs.get(key).body_md == "第三笔"


# 正式自动保存关闭后，WebEngine 焦点的 Ctrl+S 仍使用手动屏障。
def test_manual_shortcut(desktop, qtbot):
    s, _ = desktop(True)
    key = s.model.items[0].uuid
    view = editor(qtbot, s, key)
    s.workspace.page.autosave.click()
    replace(qtbot, view, "手动保存")
    assert not s.workspace.tabs[key].save.timer.isActive()
    s.window.activateWindow()
    view.setFocus()
    qtbot.waitUntil(lambda: s.window.isActiveWindow())
    qtbot.keyClick(view.focusProxy(), Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: not view.bridge.dirty)
    assert s.docs.get(key).body_md == "手动保存"
    assert json.loads(s.config.read_text("utf-8"))["autosave"] is False


# 后台写入被触发器回滚时显示错误，回到原页重试；版本冲突不得覆盖磁盘。
def test_save_failure_and_conflict(desktop, qtbot):
    s, session = desktop(True)
    a, b = [row.uuid for row in s.model.items[:2]]
    ws = s.workspace
    view = editor(qtbot, s, a)
    replace(qtbot, view, "保留缓冲")
    with closing(sqlite3.connect(session.info.root / "library.db", isolation_level=None)) as db:
        db.execute("CREATE TRIGGER stop BEFORE UPDATE OF body_md ON documents BEGIN SELECT raise(ABORT,'fail'); END")
        editor(qtbot, s, b)
        assert "保存失败" in ws.page.tabs.accessibleTabName(0)
        assert view.bridge.dirty and s.docs.get(a).body_md == ""
        db.execute("DROP TRIGGER stop")
    ws.open(a)
    assert ws.page.retry.isVisible()
    ws.page.retry.click()
    settle(qtbot, s)
    assert not view.bridge.dirty and not ws.page.retry.isVisible()
    s.docs.save(a, 2, "磁盘", "manual", EditToken(str(uuid4()), 1))
    replace(qtbot, view, "不覆盖")
    ws.manual()
    settle(qtbot, s)
    assert "内容已被修改" in ws.page.state.text()
    assert s.docs.get(a).body_md == "磁盘" and view.bridge.dirty


# 两篇中一篇失败时留住整组，仅重试失败的文档；取消和放弃均不触发正式保存。
def test_protect_group(desktop, qtbot, monkeypatch):
    s, _ = desktop(True)
    ws = s.workspace
    ws.set_autosave(False)
    a, b = [row.uuid for row in s.model.items[:2]]
    for key in (a, b):
        replace(qtbot, editor(qtbot, s, key), "保存" + key)
    s.docs.save(b, 1, "冲突版本", "manual", EditToken(str(uuid4()), 1))
    with monkeypatch.context() as patch:
        patch.setattr("markdownshelf.controllers.workspace.ask_save", lambda *args: "save")
        assert not s.window.close()
        assert list(ws.tabs) == [a, b] and ws.tabs[b].view.bridge.dirty
        assert s.docs.get(a).revision == 2 and not ws.tabs[a].view.bridge.dirty
    ws.remove([a, b])
    assert not ws.tabs and s.docs.get(b).body_md == "冲突版本"


# 实际对话框按文字点击三种操作，拒绝路径不依赖按钮索引。
def test_close_choices(desktop):
    s, _ = desktop(True)
    for text, expected in (("放弃", "discard"), ("取消", "cancel"), ("保存", "save")):
        # 在模态事件循环开始后选择当前操作。
        def choose():
            dialog = QApplication.activeModalWidget()
            next(b for b in dialog.findChildren(Button) if b.text() == text).click()

        QTimer.singleShot(0, choose)
        assert ask_save(s.window, ["文档"]) == expected
