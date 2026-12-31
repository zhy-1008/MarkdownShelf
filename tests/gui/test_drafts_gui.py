import json
import os
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

from _markdownshelf_core import EditToken, LibraryError, LibraryLease
from test_saving import replace
from test_shelf import desktop, editor, settle


# 切换后优先保护原页，草稿不能将页签冒充为已保存；手动提交与放弃分别清理。
def test_switch_protects_draft(desktop, qtbot):
    shelf, _ = desktop(True)
    ws = shelf.workspace
    ws.set_autosave(False)
    a, b = [item.uuid for item in shelf.model.items[:2]]
    view = editor(qtbot, shelf, a)
    replace(qtbot, view, "只写草稿📚")
    assert ws.tabs[a].save.protection.interval() == 3000
    editor(qtbot, shelf, b)
    row, = shelf.docs.list_drafts()
    assert row.uuid == a and view.bridge.dirty and shelf.docs.get(a).body_md == ""
    assert shelf.docs.preview_draft(a, row.edit_token) == "只写草稿📚"
    ws.open(a)
    ws.manual()
    settle(qtbot, shelf)
    assert not shelf.docs.list_drafts() and shelf.docs.get(a).revision == 2
    replace(qtbot, view, "丢弃")
    ws.open(b)
    settle(qtbot, shelf)
    assert shelf.docs.list_drafts()
    ws.remove([a])
    assert not shelf.docs.list_drafts() and shelf.docs.get(a).revision == 2


# 真实子进程在后台草稿确认后被终止，重开同库验证原文、预览、恢复及模式。
def test_crash_and_recover(desktop, tmp_path, qtbot):
    shelf, session = desktop()
    root = session.info.root
    shelf.window.close()
    session.close()
    child = subprocess.Popen([sys.executable, str(Path(__file__).with_name("draft_child.py")), str(root)],
                             env={**os.environ, "LOCALAPPDATA": str(tmp_path)})
    try:
        limit = monotonic() + 25
        marker = tmp_path / "ready"
        while not marker.exists() and monotonic() < limit and child.poll() is None:
            sleep(0.05)
        assert marker.is_file() and child.poll() is None
    finally:
        child.kill()
        child.wait(timeout=10)
    # Windows 启动器先返回时，等待实际解释器和渲染子进程完成句柄清理。
    def released():
        try:
            LibraryLease.acquire(root)
            return True
        except LibraryError as error:
            if error.code != "LibraryBusy":
                raise
            return False

    qtbot.waitUntil(released, timeout=5000)
    key = marker.read_text("utf-8")
    shelf, _ = desktop()
    ws = shelf.workspace
    dialog = ws.recovery.dialog
    assert not ws.restored and not ws.tabs and shelf.docs.get(key).body_md == ""
    assert dialog.previews[1].toPlainText() == "异常退出📚"
    dialog.confirm.click()
    settle(qtbot, shelf)
    assert ws.current == key and not shelf.docs.list_drafts()
    assert shelf.docs.get(key).body_md == "异常退出📚"
    view = ws.tabs[key].view
    qtbot.waitUntil(lambda: view.bridge.loaded)
    assert view.bridge.mode == "source" and not view.bridge.dirty


# 冲突时同时显示两栏；推迟后重新打开可另存新篇，原文与标题全部保留。
def test_defer_and_copy(desktop, qtbot):
    shelf, session = desktop(True)
    key = shelf.model.items[0].uuid
    shelf.window.close()
    token = EditToken(str(uuid4()), 1)
    shelf.docs.put_draft(key, 1, token, "待恢复", json.dumps(dict(mode="ir", selection=None, scroll=0)))
    shelf.docs.save(key, 1, "新正文", "manual", EditToken(str(uuid4()), 1))
    session.close()
    shelf, _ = desktop()
    ws = shelf.workspace
    dialog = ws.recovery.dialog
    assert [area.toPlainText() for area in dialog.previews] == ["新正文", "待恢复"]
    assert dialog.confirm.text() == "应用草稿"
    dialog.reject()
    assert shelf.docs.list_drafts() and not ws.tabs
    ws.open(key)
    settle(qtbot, shelf)
    ws.recovery.dialog.copy.click()
    settle(qtbot, shelf)
    assert ws.current != key and shelf.docs.get(ws.current).body_md == "待恢复"
    assert shelf.docs.get(key).body_md == "新正文" and not shelf.docs.list_drafts()


# 同一恢复窗口中先放弃一篇，再明确覆盖发生冲突的一篇，旧布局不得在预览前抢先打开。
def test_recovery_actions(desktop, qtbot, monkeypatch):
    shelf, session = desktop(True)
    a, b = [item.uuid for item in shelf.model.items[:2]]
    editor(qtbot, shelf, a)
    shelf.window.close()
    for key in (a, b):
        shelf.docs.put_draft(key, 1, EditToken(str(uuid4()), 1), "草稿" + key,
                             json.dumps(dict(mode="ir", selection=None, scroll=0)))
    shelf.docs.save(b, 1, "冲突", "manual", EditToken(str(uuid4()), 1))
    session.close()
    shelf, _ = desktop()
    ws = shelf.workspace
    assert not ws.tabs
    dialog = ws.recovery.dialog
    dialog.choices.setCurrentIndex(dialog.choices.findData(a))
    settle(qtbot, shelf)
    monkeypatch.setattr("markdownshelf.controllers.recovery.confirm", lambda *args: False)
    dialog.discard.click()
    assert len(shelf.docs.list_drafts()) == 2
    monkeypatch.setattr("markdownshelf.controllers.recovery.confirm", lambda *args: True)
    dialog.discard.click()
    settle(qtbot, shelf)
    assert dialog.choices.currentData() == b and dialog.confirm.text() == "应用草稿"
    dialog.confirm.click()
    settle(qtbot, shelf)
    assert ws.current == b and a in ws.tabs and not shelf.docs.list_drafts()
    assert shelf.docs.get(a).body_md == "" and shelf.docs.get(b).body_md == "草稿" + b
