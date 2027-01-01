import json
from pathlib import Path

from PySide6.QtCore import Qt

from test_saving import replace
from test_shelf import desktop, editor, script


# 使用真实 WebChannel 等待本次查询，不接受上一次相同的显示数量。
def find(qtbot, panel, text, count):
    with qtbot.waitSignal(panel.view.bridge.found):
        panel.query.setText(text)
    assert panel.count.text() == count


# 检查当前高亮的实际文本，跨样式片段按绘制顺序拼回。
def highlighted(qtbot, view):
    return script(qtbot, view, "Array.from(CSS.highlights.get('find-active')||[],r=>r.toString()).join('')")


# 验证未保存缓冲中两种查找表面的精确区间、真实控件焦点和状态隔离。
def test_find_both(desktop, qtbot):
    shelf, _ = desktop(True)
    key = shelf.model.items[0].uuid
    view = editor(qtbot, shelf, key)
    bridge = view.bridge
    text = "📚 [SQLite 官方文档](https://sqlite.org) 中文**样式**与 `allocator`。\n\n```cpp\nallocator x;\n```\n"
    replace(qtbot, view, text)
    panel = shelf.workspace.page.find
    script(qtbot, view, "document.getElementById('find').click()")
    qtbot.waitUntil(panel.isVisible)
    find(qtbot, panel, "sqlite", "1 / 2")
    panel.case.click()
    qtbot.waitUntil(lambda: panel.count.text() == "1 / 1")
    assert highlighted(qtbot, view) == "sqlite"
    panel.case.click()
    find(qtbot, panel, "cpp", "1 / 1")
    assert highlighted(qtbot, view) == "cpp"
    find(qtbot, panel, "https://sqlite.org", "1 / 1")
    script(qtbot, view, "document.getElementById('rendered').click()")
    qtbot.waitUntil(lambda: bridge.mode == "ir" and panel.count.text() == "0 / 0")
    assert not highlighted(qtbot, view)
    for word, count in (("cpp",0),("**",0),("行号",0),("📚",1),("SQLite 官方文档",1),("中文样式",1),("allocator",2)):
        find(qtbot, panel, word, f"{int(bool(count))} / {count}")
        assert highlighted(qtbot, view) == (word if count else "")
    panel.whole.click()
    qtbot.waitUntil(lambda: panel.count.text() == "1 / 2")
    panel.query.setFocus()
    qtbot.keyClick(panel.query, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: panel.count.text() == "2 / 2")
    assert script(qtbot, view, "!![...CSS.highlights.get('find-active')][0].startContainer.parentElement.closest('pre code')")
    script(qtbot, view, "document.getElementById('plain').click()")
    qtbot.waitUntil(lambda: bridge.mode == "source" and panel.count.text() == "2 / 2")
    assert highlighted(qtbot, view) == "allocator"
    panel.query.setFocus()
    qtbot.keyClick(panel.query, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    qtbot.waitUntil(lambda: panel.count.text() == "1 / 2")
    find(qtbot, panel, "alloc", "0 / 0")
    panel.whole.click()
    qtbot.waitUntil(lambda: panel.count.text() == "1 / 2")
    find(qtbot, panel, "中文样式", "1 / 1")
    assert highlighted(qtbot, view) == "中文样式"
    find(qtbot, panel, "", "0 / 0")
    assert not highlighted(qtbot, view)
    qtbot.keyClick(panel.query, Qt.Key.Key_Escape)
    qtbot.waitUntil(panel.isHidden)
    assert bridge.markdown == text and bridge.edit_seq == 1 and bridge.dirty
    assert shelf.docs.get(key).revision == 1


# 编辑后重新查询；过期、重复或错误身份的回包均不得覆盖可见计数。
def test_find_live(desktop, qtbot):
    shelf, _ = desktop(True)
    a, b = [row.uuid for row in shelf.model.items[:2]]
    view = editor(qtbot, shelf, a)
    replace(qtbot, view, "word")
    bridge = view.bridge
    panel = shelf.workspace.page.find
    shelf.workspace.find()
    find(qtbot, panel, "word", "1 / 1")
    replace(qtbot, view, "word word")
    qtbot.waitUntil(lambda: panel.count.text() == "1 / 2")
    event = json.loads((Path(__file__).parents[1] / "contracts/find.v1.json").read_text())
    event.update(bridge._identity, edit_seq=2)
    bridge.find("word")
    for bad in (dict(request_id=1),dict(edit_seq=1),dict(mode="ir"),dict(current=True),dict(editor_generation=0)):
        assert not bridge.post(json.dumps({**event,"request_id":bridge.find_request,**bad}))
    assert bridge.find("📚"*257) is False
    editor(qtbot, shelf, b)
    assert not panel.view and panel.isHidden()
