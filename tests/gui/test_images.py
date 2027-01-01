import json
from pathlib import Path

import pytest
from PySide6.QtCore import QBuffer, QIODevice, QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent, QImage
from PySide6.QtWidgets import QApplication

from markdownshelf.controllers.images import validated
from markdownshelf.editor.resources import ROOT
from test_formatting import command
from test_shelf import desktop, editor, script, settle


# 同时覆盖锁定版动态 GIF、静态 SVG 和 Qt 编码的栅格格式。
def test_image_formats(qapp):
    spec = json.loads((Path(__file__).parents[1] / "contracts/assets.v1.json").read_bytes())
    for fmt in spec["formats"]:
        if fmt in ("svg", "gif"):
            original = (ROOT / "src" / ("sample." + fmt)).read_bytes()
        else:
            image = QImage(20, 30, QImage.Format.Format_RGB32)
            image.fill(Qt.GlobalColor.blue)
            output = QBuffer()
            output.open(QIODevice.OpenModeFlag.WriteOnly)
            assert image.save(output, fmt)
            original = bytes(output.data())
        assert validated(original) == original
    for invalid in (b"GIF89a", b"<svg onload='run()'/>", b"<svg><script/></svg>",
                    b"<svg><image href='https://invalid.test'/></svg>", b"<svg><rect fill='url(x)'/></svg>"):
        with pytest.raises(ValueError):
            validated(invalid)


# 从真实工具栏、Qt 拖放和粘贴键进入，不使用用户的真实剪贴板。
def test_image_inputs(desktop, qtbot, monkeypatch):
    shelf, session = desktop(True)
    key = shelf.model.items[0].uuid
    view = editor(qtbot, shelf, key)
    path = ROOT / "src/sample.gif"
    choose = "markdownshelf.controllers.images.QFileDialog.getOpenFileName"
    monkeypatch.setattr(choose, lambda *_: ("", ""))
    command(qtbot, view, "image")
    qtbot.wait(100)
    assert not view.bridge.dirty
    monkeypatch.setattr(choose, lambda *_: (str(path), ""))
    command(qtbot, view, "image")
    qtbot.waitUntil(lambda: view.bridge.edit_seq == 1)
    assert view.bridge.mode == "ir"
    qtbot.waitUntil(lambda: script(qtbot, view, "document.images[0]?.naturalWidth") == 72)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    event = QDropEvent(QPointF(20, 20), Qt.DropAction.CopyAction, mime,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    view.dropEvent(event)
    assert event.isAccepted()
    qtbot.waitUntil(lambda: view.bridge.edit_seq == 2)
    mime.clear()
    mime.setData("image/gif", path.read_bytes())
    monkeypatch.setattr(type(QApplication.clipboard()), "mimeData", lambda *_: mime)
    qtbot.keyClick(view.focusProxy(), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: view.bridge.edit_seq == 3)
    body = view.bridge.markdown
    assert body.count("shelf-asset://") == 3 and len(list((session.info.root / "assets").glob("*.gif"))) == 1
    shelf.workspace.manual()
    settle(qtbot, shelf)
    assert shelf.docs.get(key).body_md == body
    shelf.workspace.remove([key])
    settle(qtbot, shelf)
    view = editor(qtbot, shelf, key)
    qtbot.waitUntil(lambda: script(qtbot, view, "Array.from(document.images,i=>i.naturalWidth).join(',')") == "72,72,72")
    assert not view.bridge.dirty and not view.bridge.insert_image("shelf-asset://../library.db")
    shelf.workspace.remove([key])
    settle(qtbot, shelf)
    path = next((session.info.root / "assets").glob("*.gif"))
    path.unlink()
    view = editor(qtbot, shelf, key)
    qtbot.waitUntil(lambda: "图片缺失" in script(qtbot, view, "document.getElementById('notice').textContent"))
    assert not view.bridge.dirty and view.bridge.markdown == body


# 源码插入未保存图片后立即放弃并关闭窗口，不遗留暂存文件和凭据。
def test_image_discard(desktop, qtbot):
    shelf, session = desktop(True)
    key = shelf.model.items[0].uuid
    view = editor(qtbot, shelf, key)
    script(qtbot, view, "document.getElementById('plain').click()")
    qtbot.waitUntil(lambda: view.bridge.mode == "source")
    view.image_input.emit(ROOT / "src/sample.svg")
    qtbot.waitUntil(lambda: view.bridge.dirty)
    assert list((session.info.root / "assets").glob("*.svg"))
    assert shelf.window.close()
    assert not list((session.info.root / "assets").glob("*.svg"))
