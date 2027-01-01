import json
from contextlib import closing
from pathlib import Path
import sqlite3
from uuid import uuid4

from PySide6.QtCore import QPoint, Qt

from markdownshelf.editor.links import document_key
from markdownshelf.ui.components.links import DocumentPicker
from test_saving import replace
from test_formatting import command
from test_shelf import desktop, editor, script, settle


# 发送真实鼠标点击，不能依赖脚本合成的非用户事件。
def click_text(qtbot, view):
    box = script(qtbot, view, """JSON.stringify((()=>{
        const r=document.querySelector('.vditor-ir__link').getBoundingClientRect();
        return [r.left+r.width/2,r.top+r.height/2];
    })())""")
    x, y = json.loads(box)
    qtbot.mouseClick(view.focusProxy(), Qt.MouseButton.LeftButton, pos=QPoint(round(x), round(y)))


# 模拟经过固定信道的源码链接，使用真实发送方身份和编辑序号。
def follow(view, target):
    bridge = view.bridge
    uri = "shelf://document/" + target
    assert bridge.post(json.dumps(dict(bridge._identity, kind="link_clicked", edit_seq=bridge.edit_seq, uri=uri)))


# 弹窗按标题筛选同名文档后插入 UUID，实际 IR 点击打开，关闭后返回原页。
def test_internal_picker(desktop, qtbot, monkeypatch):
    shelf, _ = desktop(True)
    ws = shelf.workspace
    a = shelf.model.items[0].uuid
    b = shelf.docs.create("📚 同名").uuid
    shelf.docs.create("📚 同名")
    view = editor(qtbot, shelf, a)

    # 检查选择器空态和同名结果中的完整标识。
    def pick(dialog):
        dialog.query.setText("不存在")
        assert not dialog.confirm.isEnabled()
        dialog.query.setText("同名")
        assert dialog.results.topLevelItemCount() == 2
        for i in range(2):
            dialog.results.setCurrentItem(dialog.results.topLevelItem(i))
            if dialog.selected()[0] == b:
                return True
        raise AssertionError("缺少目标")

    monkeypatch.setattr(DocumentPicker, "exec", pick)
    command(qtbot, view, "document")
    qtbot.waitUntil(lambda: view.bridge.edit_seq == 1)
    assert f"[📚 同名](shelf://document/{b})" in view.bridge.markdown
    assert view.bridge.mode == "ir"
    click_text(qtbot, view)
    qtbot.waitUntil(lambda: ws.current == b)
    qtbot.waitUntil(lambda: ws.tabs[b].view.bridge.loaded)
    assert ws.tabs[b].origin == a
    ws.remove([b])
    settle(qtbot, shelf)
    assert ws.current == a and ws.tabs[a].view is view


# 目标已开时覆盖上一次来源；取消不清记录，关闭优先于右邻居，并恢复原源码位置。
def test_internal_return(desktop, qtbot, monkeypatch):
    shelf, _ = desktop(True)
    ws = shelf.workspace
    ws.set_autosave(False)
    a, b, c = [item.uuid for item in shelf.model.items]
    first, second, third = [editor(qtbot, shelf, k) for k in (a, b, c)]
    link = f"[文档](shelf://document/{b})"
    replace(qtbot, third, link)
    follow(third, b)
    settle(qtbot, shelf)
    assert ws.tabs[b].origin == c and ws.tabs[b].view is second
    editor(qtbot, shelf, a)
    replace(qtbot, first, link + "\n\n" + "阅读\n"*120)
    script(qtbot, first, "{const a=document.querySelector('#source textarea');a.setSelectionRange(2,3);a.scrollTop=320;}")
    follow(first, b)
    settle(qtbot, shelf)
    assert ws.tabs[b].origin == a
    replace(qtbot, second, link)
    follow(second, b)
    settle(qtbot, shelf)
    assert ws.tabs[b].origin == a and len(ws.tabs) == 3
    with monkeypatch.context() as patch:
        patch.setattr("markdownshelf.controllers.workspace.ask_save", lambda *_: "cancel")
        ws.remove([b])
        assert ws.current == b and ws.tabs[b].origin == a
    ws.remove([b])
    settle(qtbot, shelf)
    assert ws.current == a and first.bridge.viewport["selection"] == [2, 3]
    assert script(qtbot, first, "document.querySelector('#source textarea').scrollTop") == 320


# 后台关页不抢焦点，来源关闭或一起移除时回到普通相邻页。
def test_internal_fallback(desktop, qtbot):
    shelf, _ = desktop(True)
    a, b, c = [item.uuid for item in shelf.model.items]
    ws = shelf.workspace
    for batch in (False, True):
        for k in (a, b, c):
            editor(qtbot, shelf, k)
        first = editor(qtbot, shelf, a)
        replace(qtbot, first, f"[{uuid4()}](shelf://document/{b})")
        follow(first, b)
        settle(qtbot, shelf)
        if not batch:
            ws.remove([a])
            assert ws.current == b and ws.tabs[b].origin is None
        ws.remove([b, a])
        settle(qtbot, shelf)
        assert ws.current == c


# 不存在和已回收的目标均不能重新激活缓存，非法地址不能进入路由。
def test_internal_invalid(desktop, qtbot):
    fixture = json.loads((Path(__file__).parents[1] / "contracts/links.v1.json").read_bytes())
    assert document_key(fixture["valid"]) == fixture["valid"][17:53]
    for value in fixture["invalid"]:
        assert not document_key(value)
    shelf, session = desktop(True)
    a, b = [item.uuid for item in shelf.model.items[:2]]
    editor(qtbot, shelf, b)
    view = editor(qtbot, shelf, a)
    with closing(sqlite3.connect(session.info.root / "library.db", isolation_level=None)) as db:
        db.execute("UPDATE documents SET deleted_at=1 WHERE uuid=?", (b,))
    for target in (b, str(uuid4())):
        replace(qtbot, view, f"[目标](shelf://document/{target})")
        follow(view, target)
        settle(qtbot, shelf)
        assert shelf.workspace.current == a
        assert "失效" in shelf.window.statusBar().currentMessage()


# 源码按 Ctrl 点击显示文字时，真实 textarea 光标决定目标，不依赖渲染模式。
def test_source_click(desktop, qtbot):
    shelf, _ = desktop(True)
    a, b = [item.uuid for item in shelf.model.items[:2]]
    view = editor(qtbot, shelf, a)
    replace(qtbot, view, f"[文档](shelf://document/{b})")
    box = script(qtbot, view, """JSON.stringify((()=>{
        const a=document.querySelector('#source textarea'),r=a.getBoundingClientRect();
        const style=getComputedStyle(a);
        return [r.left+parseFloat(style.paddingLeft)+16,r.top+parseFloat(style.paddingTop)+12];
    })())""")
    x, y = json.loads(box)
    qtbot.mouseClick(view.focusProxy(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier,
                     pos=QPoint(round(x), round(y)))
    qtbot.waitUntil(lambda: shelf.workspace.current == b)
    qtbot.waitUntil(lambda: shelf.workspace.tabs[b].view.bridge.loaded)
    assert shelf.workspace.tabs[b].origin == a
