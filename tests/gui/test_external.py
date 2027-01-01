import json
from pathlib import Path

from PySide6.QtGui import QDesktopServices
import pytest

from markdownshelf.editor.links import browser_url
from markdownshelf.ui.components.links import ExternalLink
from test_saving import replace
from test_links import click_text
from test_formatting import command
from test_shelf import desktop, editor, script


# 验证两模式中由选区插入、编辑同一链接、撤销及取消，操作期间不调用浏览器。
@pytest.mark.parametrize("mode", ["ir", "source"])
def test_external_edit(desktop, qtbot, monkeypatch, mode):
    shelf, _ = desktop(True)
    view = editor(qtbot, shelf, shelf.model.items[0].uuid)
    replace(qtbot, view, "看资料📚。\n")
    if mode == "ir":
        script(qtbot, view, "document.getElementById('rendered').click()")
        qtbot.waitUntil(lambda: view.bridge.mode == "ir")
    seen = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: seen.append(url))
    dialogs = []

    # 按真实表单初值决定插入或编辑，第三次取消。
    def edit(dialog):
        dialogs.append((dialog.caption.text(), dialog.address.text()))
        dialog.address.setText("file:///private")
        assert not dialog.confirm.isEnabled()
        dialog.caption.setText("说明" if len(dialogs) == 1 else "新说明")
        dialog.address.setText("https://example.invalid/" + str(len(dialogs)))
        assert dialog.confirm.isEnabled()
        return len(dialogs) < 3

    monkeypatch.setattr(ExternalLink, "exec", edit)
    script(qtbot, view, """{
        const a=document.querySelector('#source textarea'),p=document.querySelector('#ir p');
        if(!document.getElementById('source').hidden) {a.focus();a.setSelectionRange(1,5);}
        else {p.parentElement.focus();getSelection().setBaseAndExtent(p.firstChild,1,p.firstChild,5);}
    }""")
    command(qtbot, view, "external")
    qtbot.waitUntil(lambda: view.bridge.edit_seq == 2)
    assert dialogs[0] == ("资料📚", "")
    original = "看[说明](https://example.invalid/1)。\n"
    assert view.bridge.markdown == original and view.bridge.mode == mode
    script(qtbot, view, """{
        const a=document.querySelector('#source textarea');
        if(!document.getElementById('source').hidden) {a.focus();a.setSelectionRange(3,3);}
        else {const n=document.querySelector('.vditor-ir__link').firstChild;getSelection().collapse(n,1);}
    }""")
    command(qtbot, view, "external")
    qtbot.waitUntil(lambda: view.bridge.edit_seq == 3)
    assert dialogs[1] == ("说明", "https://example.invalid/1")
    assert view.bridge.markdown == "看[新说明](https://example.invalid/2)。\n"
    command(qtbot, view, "undo")
    qtbot.waitUntil(lambda: view.bridge.markdown == original)
    command(qtbot, view, "external")
    qtbot.waitUntil(lambda: len(dialogs) == 3)
    assert view.bridge.edit_seq == 4 and not seen


# 捕获系统交接调用，禁止测试实际访问网站。悬浮、脚本点击和迟到消息均不能拉起浏览器。
def test_external_route(desktop, qtbot, monkeypatch):
    shelf, _ = desktop(True)
    key = shelf.model.items[0].uuid
    view = editor(qtbot, shelf, key)
    seen = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: seen.append(url.toString()) or True)
    uri = "https://example.invalid/doc?a=1&b=2#section"
    text = f"[查看资料]({uri})\n"
    replace(qtbot, view, text)
    script(qtbot, view, "document.getElementById('rendered').click()")
    qtbot.waitUntil(lambda: view.bridge.mode == "ir")
    script(qtbot, view, """{
        const n=document.querySelector('.vditor-ir__link');
        n.dispatchEvent(new MouseEvent('mouseover',{bubbles:true}));n.click();
    }""")
    bridge = view.bridge
    raw = json.dumps(dict(bridge._identity, kind="link_clicked", edit_seq=bridge.edit_seq, uri=uri))
    bridge.post(raw)
    qtbot.wait(120)
    assert not seen
    click_text(qtbot, view)
    qtbot.waitUntil(lambda: bool(seen))
    bridge.post(raw)
    assert seen == [uri] and view.url().scheme() == "shelf-app"
    assert bridge.markdown == text and bridge.edit_seq == 1
    assert not bridge.apply_external(0, [0, 2], "过期", uri)
    assert not bridge.apply_external(1, [0, 2], "拒绝", "file:///x")


# 严格解析器只接收可直接交给系统的绝对地址，不能将相对路径猜成网址。
def test_external_policy():
    spec = json.loads((Path(__file__).parents[1] / "contracts/external.v1.json").read_bytes())
    for uri in spec["valid"]:
        assert browser_url(uri) is not None
    for uri in spec["invalid"]:
        assert browser_url(uri) is None
