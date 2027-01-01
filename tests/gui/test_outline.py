import json
from uuid import uuid4

import pytest
from PySide6.QtCore import Qt

from _markdownshelf_core import EditToken
from test_saving import replace
from test_shelf import desktop, editor, script, settle


# 以双模式均可无损显示的长文构造跳级、重复标题和伪标题。
def long_note():
    gap = "这里是阅读段落。\n\n" * 18
    return ("开场📚\n\n# 第一章\n\n" + gap + "### 同名\n\n```python\n# 代码\n```\n\n" + gap
            + "### 同名\n\n" + gap + "## 收尾\n")


# 等待对应编辑序号的整组标题和右栏更新，避免仅等编辑器 ready。
def open_note(qtbot, shelf, key, text):
    doc = shelf.docs.get(key)
    shelf.docs.save(key, doc.revision, text, "manual", EditToken(str(uuid4()), 1))
    view = editor(qtbot, shelf, key)
    qtbot.waitUntil(lambda: view.bridge.outline_seq == 0)
    return view


# 展开后使用真实树行中心位置触发跳转。
def choose(qtbot, pane, index):
    item = pane.items[index]
    rect = pane.tree.visualItemRect(item)
    assert rect.isValid()
    qtbot.mouseClick(pane.tree.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())


# 两个同名标题对应不同位置，点击和真实滚动都应改变阅读高亮；首节上方无选中。
@pytest.mark.parametrize("mode", ["ir", "source"])
def test_outline_navigation(desktop, qtbot, mode):
    shelf, _ = desktop(True)
    key = shelf.model.items[0].uuid
    view = open_note(qtbot, shelf, key, long_note())
    pane = shelf.workspace.page.outline
    bridge = view.bridge
    assert bridge.mode == "ir" and bridge.current_heading is None
    if mode == "source":
        script(qtbot, view, "document.getElementById('plain').click()")
        qtbot.waitUntil(lambda: bridge.mode == "source")
    assert [item.text(0) for item in pane.items] == ["第一章", "同名", "同名", "收尾"]
    assert pane.items[0].childCount() == 3 and pane.items[1].parent() is pane.items[0]
    assert not pane.tree.selectedItems()
    heights = []
    for i in (1, 2, 3):
        choose(qtbot, pane, i)
        qtbot.waitUntil(lambda: bridge.current_heading == i)
        assert pane.tree.selectedItems() == [pane.items[i]]
        heights.append(bridge.viewport["scroll"])
        if mode == "source":
            offset = bridge.headings[i].offset
            assert bridge.viewport["selection"] == [offset, offset]
    assert 0 < heights[0] < heights[1] < heights[2]
    selector = "#source textarea" if mode == "source" else "#ir .vditor-ir > pre"
    script(qtbot, view, f"document.querySelector('{selector}').scrollTop = {heights[1] + 20}")
    qtbot.waitUntil(lambda: bridge.current_heading == 2)
    script(qtbot, view, f"document.querySelector('{selector}').scrollTop = 0")
    qtbot.waitUntil(lambda: bridge.current_heading is None)
    assert not pane.tree.selectedItems()
    choose(qtbot, pane, 1)
    qtbot.waitUntil(lambda: bridge.current_heading == 1)
    other = "rendered" if mode == "source" else "plain"
    script(qtbot, view, f"document.getElementById('{other}').click()")
    qtbot.waitUntil(lambda: bridge.mode != mode)
    qtbot.wait(180)
    assert bridge.current_heading == 1 and not bridge.dirty and bridge.markdown == long_note()
    assert shelf.docs.get(key).revision == 2


# 未保存的编辑经防抖更新，后台页签、主题、空态和属性切换不污染当前树。
def test_outline_live_and_isolation(desktop, qtbot):
    shelf, _ = desktop(True)
    a, b = [item.uuid for item in shelf.model.items[:2]]
    ws = shelf.workspace
    ws.set_autosave(False)
    pane = ws.page.outline
    first = open_note(qtbot, shelf, a, "普通正文\n")
    assert pane.empty.isVisible() and pane.empty.text() == "本文档没有标题"
    replace(qtbot, first, "    # 缩进代码\n\n# 根\n\n###### 子节\n")
    qtbot.waitUntil(lambda: len(pane.items) == 2)
    assert first.bridge.dirty and shelf.docs.get(a).body_md == "普通正文\n"
    assert pane.items[1].parent() is pane.items[0]
    second = open_note(qtbot, shelf, b, "# 第二篇\n")
    assert len(pane.items) == 1 and pane.items[0].text(0) == "第二篇"
    first.bridge.outline_changed.emit()
    assert pane.items[0].text(0) == "第二篇"
    pane.more.click()
    assert ws.page.details.isVisible()
    ws.page.details.dismissed.emit()
    assert pane.isVisible()
    shelf.page.view.themes.toggle()
    replace(qtbot, second, "~~~md\n# 伪标题\n~~~\n")
    qtbot.waitUntil(pane.empty.isVisible)
    ws.open(a)
    settle(qtbot, shelf)
    assert len(pane.items) == 2 and first.bridge.dirty


# 折叠状态、右栏宽度、显隐和活动模式随工作区恢复，不抢占书架属性设置。
@pytest.mark.parametrize("mode", ["ir", "source"])
def test_outline_reopen(desktop, qtbot, mode):
    shelf, session = desktop(True)
    key = shelf.model.items[0].uuid
    view = open_note(qtbot, shelf, key, long_note())
    page = shelf.workspace.page
    if mode == "source":
        script(qtbot, view, "document.getElementById('plain').click()")
        qtbot.waitUntil(lambda: view.bridge.mode == "source")
    choose(qtbot, page.outline, 3)
    qtbot.waitUntil(lambda: view.bridge.current_heading == 3 and view.bridge.viewport["scroll"] > 0)
    page.outline.items[0].setExpanded(False)
    page.splitter.moveSplitter(page.splitter.width() - 272, 1)
    width = page.sidebar.width()
    shelf.page.switches[1].click()
    assert page.sidebar.isHidden()
    assert shelf.window.close()
    layout = json.loads(shelf.settings.get_workspace_state())
    assert layout["tabs"][0]["collapsed"] == [0] and not layout["right_visible"]
    assert abs(layout["right_width"] - width) <= 1
    session.close()
    shelf, _ = desktop()
    page = shelf.workspace.page
    qtbot.waitUntil(lambda: bool(page.outline.items), timeout=15000)
    assert page.sidebar.isHidden()
    restored = shelf.workspace.tabs[key].view.bridge
    qtbot.waitUntil(lambda: restored.current_heading == 3, timeout=2500)
    assert restored.mode == mode
    saved = layout["tabs"][0]["viewport"]["scroll"]
    selector = "#source textarea" if mode == "source" else "#ir .vditor-ir > pre"
    actual = script(qtbot, shelf.workspace.tabs[key].view, f"document.querySelector('{selector}').scrollTop")
    assert abs(actual - saved) <= 1 and abs(restored.viewport["scroll"] - saved) <= 1
    shelf.page.switches[1].click()
    assert page.sidebar.isVisible() and not page.outline.items[0].isExpanded()
    qtbot.waitUntil(lambda: page.sidebar.width() > 0)
    assert abs(page.sidebar.width() - width) <= 2
    page.outline.items[0].setExpanded(True)
    choose(qtbot, page.outline, 2)
    qtbot.waitUntil(lambda: shelf.workspace.tabs[key].view.bridge.current_heading == 2)
