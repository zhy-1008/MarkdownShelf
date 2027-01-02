from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit

from markdownshelf.app.commands import COMMANDS
from test_saving import replace
from test_shelf import desktop, editor, script, settle
from test_welcome import navigation


# 固定键以真实 Qt 组合发送，包含控制键释放和下一轮事件分发。
def ctrl(qtbot, widget, key, shift=False):
    modifiers = Qt.KeyboardModifier.ControlModifier
    if shift:
        modifiers |= Qt.KeyboardModifier.ShiftModifier
    qtbot.keyClick(widget, key, modifiers)


# 欢迎页和库窗口复用打开命令，取消系统目录选择不会创建库。
def test_open_key(navigation, monkeypatch, qtbot):
    window = navigation.window
    navigation.start([])
    window.show()
    calls = []
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: calls.append(args) or "")
    ctrl(qtbot, window, Qt.Key.Key_O)
    assert len(calls) == 1 and navigation.owner is None


# 新建弹窗独占键盘，原生文本框全选、撤销、重做都不修改书架选择。
def test_library_keys(desktop, qtbot):
    shelf, _ = desktop(True)
    window, view = shelf.window, shelf.page.view
    assert len({c.name for c in COMMANDS}) == len(COMMANDS) == 22
    assert {c.name for c in COMMANDS if c.scope != "web"} == set(window.commands.handlers) | {"open"}
    dialogs = []

    # 用真实表单验证快捷键不会递归打开模态窗口。
    def check():
        dialog = QApplication.activeModalWidget()
        dialogs.append(dialog)
        title = dialog.findChild(QLineEdit)
        qtbot.keyClicks(title, "abc")
        ctrl(qtbot, title, Qt.Key.Key_A)
        assert title.selectedText() == "abc"
        ctrl(qtbot, title, Qt.Key.Key_Z)
        assert not title.text()
        ctrl(qtbot, title, Qt.Key.Key_Y)
        assert title.text() == "abc"
        ctrl(qtbot, title, Qt.Key.Key_N)
        assert QApplication.activeModalWidget() is dialog
        qtbot.keyClick(title, Qt.Key.Key_Escape)

    QTimer.singleShot(0, check)
    ctrl(qtbot, view, Qt.Key.Key_N)
    assert len(dialogs) == 1 and not view.selectedIndexes()
    ctrl(qtbot, view, Qt.Key.Key_I)
    assert shelf.transfers.dialog.windowTitle() == "批量导入"
    shelf.transfers.dialog.reject()
    ctrl(qtbot, view, Qt.Key.Key_Backslash)
    assert shelf.page.nav.isHidden()
    qtbot.keyClick(view, Qt.Key.Key_F11)
    qtbot.waitUntil(window.isFullScreen)
    qtbot.keyClick(view, Qt.Key.Key_F11)
    qtbot.waitUntil(lambda: not window.isFullScreen())
    assert not window.isMaximized()


# 真实页签、Web 代理和全局搜索之间切换，每次按键只有一次业务响应。
def test_editor_routes(desktop, qtbot, monkeypatch):
    shelf, _ = desktop(True)
    ws, router = shelf.workspace, shelf.window.commands
    a, b, c = [row.uuid for row in shelf.model.items]
    first = editor(qtbot, shelf, a)
    editor(qtbot, shelf, b)
    third = editor(qtbot, shelf, c)
    ctrl(qtbot, third.focusProxy(), Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: ws.current == a)
    ctrl(qtbot, first.focusProxy(), Qt.Key.Key_Tab, True)
    qtbot.waitUntil(lambda: ws.current == c)
    replace(qtbot, third, "查找 查找")
    calls = []
    original = router.invoke

    # 记录稳定命令名并保留实际处理器。
    def record(name):
        calls.append(name)
        original(name)

    monkeypatch.setattr(router, "invoke", record)
    ctrl(qtbot, third.focusProxy(), Qt.Key.Key_F)
    panel = ws.page.find
    qtbot.waitUntil(panel.isVisible)
    panel.query.setText("查找")
    qtbot.waitUntil(lambda: panel.count.text() == "1 / 2")
    qtbot.keyClick(panel.query, Qt.Key.Key_Enter)
    qtbot.waitUntil(lambda: panel.count.text() == "2 / 2")
    qtbot.keyClick(panel.query, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    qtbot.waitUntil(lambda: panel.count.text() == "1 / 2")
    qtbot.keyClick(panel.query, Qt.Key.Key_Escape)
    ctrl(qtbot, third.focusProxy(), Qt.Key.Key_S)
    settle(qtbot, shelf)
    assert calls == ["find", "nextMatch", "previousMatch", "dismissFind", "save"]
    assert shelf.docs.get(c).body_md == "查找 查找"
    ctrl(qtbot, third.focusProxy(), Qt.Key.Key_F, True)
    qtbot.waitUntil(shelf.search.active)
    edit = shelf.search.edit
    edit.setText("查找")
    ctrl(qtbot, edit, Qt.Key.Key_A)
    assert edit.selectedText() == "查找"
    qtbot.keyClick(edit, Qt.Key.Key_Return)
    assert not shelf.search.timer.isActive() and calls[-2:] == ["search", "query"]
    ctrl(qtbot, edit, Qt.Key.Key_E, True)
    settle(qtbot, shelf)
    assert not ws.active() and list(ws.tabs) == [a, b, c]
    editor(qtbot, shelf, c)
    ctrl(qtbot, third.focusProxy(), Qt.Key.Key_W)
    settle(qtbot, shelf)
    assert list(ws.tabs) == [a, b] and ws.current == b


# 组合输入期间 Qt 不执行书架命令，Web 不应用粗体或撤销。
def test_preedit(desktop, qtbot):
    shelf, _ = desktop(True)
    view = editor(qtbot, shelf, shelf.model.items[0].uuid)
    replace(qtbot, view, "中文")
    script(qtbot, view, """{
        const area = document.querySelector('#source textarea');
        area.focus(); area.select();
        area.dispatchEvent(new CompositionEvent('compositionstart', {bubbles:true}));
    }""")
    for key in (Qt.Key.Key_B, Qt.Key.Key_Z):
        ctrl(qtbot, view.focusProxy(), key)
    script(qtbot, view, "document.dispatchEvent(new CompositionEvent('compositionend'))")
    assert view.bridge.markdown == "中文" and view.bridge.edit_seq == 1
    edit = shelf.page.search
    edit.setFocus()
    QApplication.sendEvent(edit, QInputMethodEvent("拼", []))
    ctrl(qtbot, edit, Qt.Key.Key_Backslash)
    assert not shelf.page.nav.isHidden()
    QApplication.sendEvent(edit, QInputMethodEvent("", []))
    ctrl(qtbot, edit, Qt.Key.Key_Backslash)
    assert shelf.page.nav.isHidden()
