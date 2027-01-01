from uuid import uuid4

from _markdownshelf_core import EditToken
from test_saving import replace
from test_shelf import desktop, editor, script, settle


# 固定尾标记与非 BMP 字符，保留空行和行尾空白供原样回读。
def sample(size, mixed=False):
    head = "# 长文\n\n"
    blocks = ("```cpp\nint i = 0;\n```\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\n![图](local.png)\n\n" if mixed else "")
    line = ("中文与 English 记录 " * 32).rstrip() + "\n\n"
    tail = "\n\n## 末节\n\n查找目标📚  \n"
    n, extra = divmod(size - len((head + blocks + tail).encode()), len(line.encode()))
    return head + line * (n // 2) + blocks + line * (n - n // 2) + "x" * extra + tail


# 将样本写入新建的隔离文档，保留真实 revision 和索引。
def create(shelf, text):
    key = shelf.docs.create("长文").uuid
    shelf.docs.save(key, 1, text, "manual", EditToken(str(uuid4()), 1))
    return key


# 大文档在最后一个分段完成布局之前不进入标签列表。
def large(qtbot, shelf, key):
    ws = shelf.workspace
    ws.open(key)
    qtbot.waitUntil(lambda: ws.current == key and ws.tabs[key].view.bridge.loaded, timeout=30000)
    return ws.tabs[key].view


# 真实分段装载中取消，保留原活动页及脏缓冲，不误记目标阅读时间。
def test_cancel_open(qtbot, desktop):
    shelf, _ = desktop(True)
    ws = shelf.workspace
    current = shelf.model.items[0].uuid
    original = editor(qtbot, shelf, current)
    replace(qtbot, original, "未保存")
    ws.set_autosave(False)
    key = create(shelf, sample(1024**2))
    ws.open(key)
    assert ws.page.cancel_open.isVisible()
    qtbot.waitUntil(lambda: ws.preparing is not None, timeout=10000)
    ws.page.cancel_open.click()
    settle(qtbot, shelf)
    assert ws.current == current and list(ws.tabs) == [current] and original.bridge.dirty
    assert shelf.docs.get(key).last_read_at is None and not ws.page.loading.isVisible()
    assert original.bridge.markdown == "未保存"


# 保护路径按需解析标题，跳到末段编辑后验证草稿和正式正文都含首段及中段。
def test_large_save(qtbot, desktop):
    shelf, _ = desktop(True)
    ws = shelf.workspace
    ws.set_autosave(False)
    text = sample(10 * 1024**2, True)
    key = create(shelf, text)
    view = large(qtbot, shelf, key)
    bridge = view.bridge
    assert bridge.mode == "source" and bridge.segments.protected and view.isVisible()
    assert not bridge.dirty and bridge.markdown == text and not ws.page.loading.isVisible()
    script(qtbot, view, "document.querySelector('#rendered').click()")
    assert "仅渲染当前段" in script(qtbot, view, "document.querySelector('#notice').textContent")
    script(qtbot, view, "document.querySelector('#outline').click()")
    qtbot.waitUntil(lambda: len(bridge.headings) == 2, timeout=10000)
    ws.find()
    ws.page.find.query.setText("查找目标")
    qtbot.waitUntil(lambda: ws.page.find.count.text() == "1 / 1", timeout=10000)
    ws.page.find.step("clear")
    last = bridge.segments.parts[-1]
    assert script(qtbot, view, "document.querySelector('#source textarea').value") == last
    script(qtbot, view, """{
        const a = document.querySelector('#source textarea');
        a.focus(); a.setSelectionRange(a.value.length, a.value.length);
        document.execCommand('insertText', false, '尾注');
    }""")
    qtbot.waitUntil(lambda: bridge.dirty)
    updated = text + "尾注"
    assert bridge.markdown == updated
    editor(qtbot, shelf, shelf.model.items[0].uuid)
    draft = shelf.docs.list_drafts()[0]
    assert shelf.docs.preview_draft(key, draft.edit_token) == updated
    assert shelf.docs.get(key).body_md == text
    ws.open(key)
    ws.manual()
    qtbot.waitUntil(lambda: not bridge.dirty, timeout=30000)
    assert shelf.docs.get(key).body_md.encode() == updated.encode()


# 常规长文仍可即时渲染和源码往返，翻段不标脏，首段变更不能截去后续内容。
def test_long_modes(qtbot, desktop):
    shelf, _ = desktop(True)
    text = sample(1024**2)
    key = create(shelf, text)
    view = large(qtbot, shelf, key)
    bridge = view.bridge
    assert bridge.mode == "ir" and not bridge.segments.protected
    first = bridge.segments.parts[0]
    script(qtbot, view, "document.querySelector('#next').click()")
    bridge.toggle_mode()
    qtbot.waitUntil(lambda: bridge.mode == "source")
    assert not bridge.dirty
    script(qtbot, view, "document.querySelector('#previous').click()")
    script(qtbot, view, """{
        const a = document.querySelector('#source textarea');
        a.focus(); a.setSelectionRange(0, 0);
        document.execCommand('insertText', false, '📚');
    }""")
    qtbot.waitUntil(lambda: bridge.dirty)
    assert bridge.segments.parts[0] == "📚" + first
    shelf.workspace.manual()
    qtbot.waitUntil(lambda: not bridge.dirty, timeout=15000)
    assert shelf.docs.get(key).body_md == "📚" + text
