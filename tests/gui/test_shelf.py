import json
import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest
from shiboken6 import isValid
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QComboBox

from _markdownshelf_core import Search, Document, EditToken, Library, LibraryLease, Taxonomy
from markdownshelf.app.bootstrap import create_window
from markdownshelf.app.diagnostics import new_operation_id
from markdownshelf.controllers.shelf import ShelfController
from markdownshelf.models.shelf import Scope
from markdownshelf.ui.components.base import Button
from markdownshelf.ui.components.documents import cover_key
from markdownshelf.ui.components.tag_picker import TagLink, TagPicker
from markdownshelf.ui.pages.search import lines
from markdownshelf.ui.theme import ThemeManager


# 真实事件循环等到包括后续刷新在内的所有窗口任务交付。
def settle(qtbot, shelf):
    qtbot.waitUntil(lambda: not shelf.pending and shelf.model.epoch >= 0, timeout=10000)


# 生成多级分类、空分类、非 BMP 标题和跨范围的摘要夹具。
@pytest.fixture
def desktop(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    root = Library.create(tmp_path, "技术笔记库").root
    windows = []
    monkeypatch.setattr("markdownshelf.controllers.workspace.ask_save", lambda *args: "discard")

    # 可在同一用例里重开库，所有窗口拥有各自的状态、队列和配置订阅。
    def open_shelf(seed=False):
        session = Library.open(root, LibraryLease.acquire(root))
        if seed:
            tree = Taxonomy(session)
            first = tree.create_category("语言")
            child = tree.create_category("C++", first.uuid)
            tree.create_category("空分类")
            tag = tree.create_tag("C++17")
            docs = Document(session)
            doc = docs.create("对象生命周期", child.uuid, [tag.uuid])
            docs.save(doc.uuid, 1, "**分配内存**", "manual", EditToken(str(uuid4()), 1))
            docs.create("A 文档", first.uuid)
            docs.create("📚 独立文档")
        window = create_window(tmp_path / "app.exe", new_operation_id())
        qtbot.addWidget(window)
        window.resize(1280, 800)
        service = ShelfController(window, session, ThemeManager(window, tmp_path / "config.json"),
                                  Button(session.info.display_name))
        window.show()
        windows.append((window, session))
        settle(qtbot, service)
        return service, session

    try:
        yield open_shelf
    finally:
        for window, session in windows:
            if isValid(window):
                window.close()
            session.close()


# 网格和列表复用同一页，焦点下 Esc 只清选择，查看属性不会误写阅读。
def test_views_and_selection(desktop, qtbot):
    s, _ = desktop(True)
    page = s.page
    view = page.view
    assert view.grid and s.model.rowCount() == 3 and view.visualRect(s.model.index(0)).top() == 0
    index = next(i for i, row in enumerate(s.model.items) if row.tags)
    item = s.model.items[index]
    assert (item.title, item.category.name, item.tags[0].name, item.summary, cover_key(item)[1]) == (
        "对象生命周期", "C++", "C++17", "分配内存", "对")
    view.setCurrentIndex(s.model.index(index))
    page.switches[1].click()
    page.modes[1].click()
    assert not view.grid and page.header.isVisible() and view.currentIndex().row() == index
    assert view.model() is s.model and s.docs.get(item.uuid).last_read_at is None
    assert not s.window.grab().isNull()
    page.view.themes.toggle()
    assert not page.grab().isNull()
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    assert not view.selectedIndexes() and not view.currentIndex().isValid()
    view.setCurrentIndex(s.model.index(index))
    qtbot.keyClick(view, Qt.Key.Key_Return)
    settle(qtbot, s)
    reader = s.workspace.tabs[item.uuid].view
    qtbot.waitUntil(lambda: reader.bridge.loaded, timeout=15000)
    assert reader.bridge.markdown == "**分配内存**" and not reader.bridge.dirty
    s.workspace.remove([item.uuid])
    s.navigate(Scope("recent"))
    settle(qtbot, s)
    assert [r.uuid for r in s.model.items] == [item.uuid]
    assert page.sort == ("last_read_at", "desc")
    s.favorite(item.uuid, True)
    settle(qtbot, s)
    page.nav.buttons[Scope("favorites")].click()
    settle(qtbot, s)
    assert len(s.model.items) == 1 and s.model.items[0].favorite
    s.page.nav.buttons[Scope("tag", item.tags[0].uuid)].click()
    settle(qtbot, s)
    assert s.page.title.text() == "# C++17" and s.model.items[0].uuid == item.uuid


# 分类排序在写入时捕获 UUID；切换、失败、改名和移动都不能串写。
def test_category_sort_and_restart(desktop, qtbot):
    s, session = desktop(True)
    by_name = {row.name: row.uuid for row in s.categories.values()}
    a, child, empty = by_name["语言"], by_name["C++"], by_name["空分类"]
    s.navigate(Scope("category", a))
    settle(qtbot, s)
    assert s.model.rowCount() == 2
    s.sort("title", "asc")
    s.navigate(Scope("category", child))
    settle(qtbot, s)
    assert s.page.sort == ("modified_at", "desc")
    s.sort("created_at", "desc")
    settle(qtbot, s)
    s.sort("invalid", "asc")
    settle(qtbot, s)
    assert s.page.sort == ("created_at", "desc") and s.page.order.isEnabled()
    s.navigate(Scope("category", empty))
    settle(qtbot, s)
    assert s.page.empty.isVisible() and s.page.sort == ("modified_at", "desc")
    s.navigate(Scope("uncategorized"))
    settle(qtbot, s)
    s.sort("title", "desc")
    settle(qtbot, s)
    assert s.settings.get_shelf_sort().field == "modified_at"
    s.taxonomy.rename_category(child, "语言子项")
    s.category("move", child, None, 1)
    settle(qtbot, s)
    s.navigate(Scope("category", child))
    settle(qtbot, s)
    s.page.set_grid(False)
    s.page.view.setCurrentIndex(s.model.index(0))
    s.page.toggle(1)
    s.page.inner.setSizes([660, 360])
    s.page.toggle(0)
    qtbot.waitUntil(s.page.nav.isHidden)
    assert s.page.details.isVisible()
    width = s.page.details.width()
    s.window.close()
    session.close()
    other, _ = desktop()
    assert other.scope == Scope("category", child) and other.page.sort == ("created_at", "desc")
    assert other.page.title.text() == "语言子项" and not other.page.view.grid
    assert other.page.view.currentIndex().row() == 0
    assert other.page.nav.isHidden() and other.page.details.isVisible()
    assert abs(other.page.details.width() - width) <= 3
    other.navigate(Scope("category", a))
    settle(qtbot, other)
    assert other.page.sort == ("title", "asc")


# 两页之间核心有变更时旧游标不能混页；旧查询迟到即使直接投递也不得改新范围。
def test_paging_and_stale_result(desktop, qtbot):
    s, _ = desktop(True)
    for i in range(64):
        s.docs.create(f"追加 {i}")
    s.navigate(Scope())
    stale = s.pending[s.reading][0]
    s.navigate(Scope("favorites"))
    settle(qtbot, s)
    stale((("title", "asc"), s.docs.list()))
    assert not s.model.items and s.scope.kind == "favorites"
    s.go(-1)
    settle(qtbot, s)
    assert len(s.model.items) == 60 and s.model.cursor
    s.docs.create("更新版本")
    s._load(s.model.cursor)
    settle(qtbot, s)
    assert s.model.items[0].title == "更新版本"
    scroll = s.page.view.verticalScrollBar()
    scroll.setValue(scroll.maximum())
    settle(qtbot, s)
    assert len({item.uuid for item in s.model.items}) == 68 and s.model.cursor is None


# 删除预览发现重名时不进入确认；用户取消或核心拒绝时保留分类与文档。
def test_category_preview_and_delete(desktop, qtbot, monkeypatch):
    s, _ = desktop(True)
    by_name = {row.name: row.uuid for row in s.categories.values()}
    a, child, empty = by_name["语言"], by_name["C++"], by_name["空分类"]
    extra = s.taxonomy.create_category("C++")
    s.category("delete", a)
    settle(qtbot, s)
    assert "C++" in s.window.statusBar().currentMessage()
    s.taxonomy.delete_category(extra.uuid)
    monkeypatch.setattr("markdownshelf.controllers.shelf.confirm", lambda *args: False)
    s.category("delete", a)
    settle(qtbot, s)
    assert len(s.taxonomy.list_categories()) == 3
    monkeypatch.setattr("markdownshelf.controllers.shelf.confirm", lambda *args: True)
    s.category("delete", a)
    settle(qtbot, s)
    assert a not in s.categories and s.categories[child].parent_uuid is None
    assert len(s.model.items) == 3
    assert next(r for r in s.model.items if r.title == "A 文档").category is None


# Ctrl 和 Shift 以模型顺序跨列选择，Esc 清除起点，后续连选不能复用旧位置。
@pytest.mark.parametrize("grid", [True, False])
def test_multi_keys(desktop, qtbot, grid):
    s, _ = desktop(True)
    view = s.page.view
    s.page.set_grid(grid)

    # 真实命中卡片左侧，避开独立的标签按钮。
    def click(index, modifier=Qt.KeyboardModifier.NoModifier):
        rect = view.visualRect(s.model.index(index))
        point = rect.center()
        point.setX(rect.x() + 20)
        qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, modifier, pos=point)

    click(0)
    click(2, Qt.KeyboardModifier.ControlModifier)
    assert len(view.selectedIndexes()) == 2 and s.page.batch.isVisible()
    click(0, Qt.KeyboardModifier.ShiftModifier)
    assert len(view.selectedIndexes()) == 3
    qtbot.keyClick(view, Qt.Key.Key_Escape)
    assert not view.selectedIndexes() and not s.page.batch.isVisible() and view.anchor is None
    click(2, Qt.KeyboardModifier.ShiftModifier)
    assert [i.row() for i in view.selectedIndexes()] == [2]


# 全选跨过首屏，仅修改筛选范围，随后失效的选择必须拒绝写入。
def test_select_all_filtered(desktop, qtbot):
    s, _ = desktop(True)
    for i in range(61):
        s.docs.create(str(i))
    s.navigate(Scope("uncategorized"))
    settle(qtbot, s)
    view = s.page.view
    qtbot.keyClick(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    settle(qtbot, s)
    assert len(view.selectedIndexes()) == 62
    s.page.commands["favorite"].click()
    settle(qtbot, s)
    assert all(item.favorite for item in s.model.items)
    s.navigate(Scope("category", next(iter(s.categories))))
    settle(qtbot, s)
    assert not any(item.favorite for item in s.model.items)
    s.select_all()
    s.docs.create("版本改变")
    s.batch("favorite")
    settle(qtbot, s)
    assert len(view.selectedIndexes()) == 2
    assert "2 篇未更改" in s.window.statusBar().currentMessage()
    assert all(not s.docs.get(item.uuid).favorite for item in s.model.items)


# 通过真实表单移动和增删，移动后原分类、标签关系和选择栏同步刷新。
def test_batch_commands(desktop, qtbot):
    s, _ = desktop(True)
    target = next(c.uuid for c in s.categories.values() if c.name == "空分类")
    tag = next(iter(s.tags))
    s.page.multiple.click()
    s.page.commands["all"].click()

    # 将混合标签设置为共同标签。
    def check():
        dialog = QApplication.activeModalWidget()
        dialog.findChild(TagPicker).rows[tag].setCheckState(Qt.CheckState.Checked)
        dialog.confirm.click()

    # 使用目标标识而非分类名称进行移动。
    def move():
        dialog = QApplication.activeModalWidget()
        box = dialog.findChild(QComboBox)
        box.setCurrentIndex(box.findData(target))
        dialog.confirm.click()

    QTimer.singleShot(0, check)
    s.page.commands["tags"].click()
    settle(qtbot, s)
    assert s.tags[tag].active_documents == 3
    s.select_all()
    QTimer.singleShot(0, move)
    s.page.commands["move"].click()
    settle(qtbot, s)
    assert all(item.category.uuid == target for item in s.model.items)
    assert not s.page.batch.isVisible() and "已更改 3 篇" in s.window.statusBar().currentMessage()


# 输入搜索并等待请求终态，避免测试把排队误判为无结果。
def lookup(qtbot, search, text):
    search.edit.setText(text)
    qtbot.keyClick(search.edit, Qt.Key.Key_Return)
    assert not search.timer.isActive()
    qtbot.waitUntil(lambda: search.ticket is None and search.page.results.isEnabled())


# 祖先与正文合取，UTF-16 区间含代理对，切换主题也不改变来源和得分。
def test_global_results(desktop, qtbot):
    s, session = desktop(True)
    item = next(i for i in s.model.items if i.tags)
    body = "📚 allocator\n\n`allocator`\n\n~~~cpp\nallocator\n~~~"
    s.docs.save(item.uuid, 2, body, "manual", EditToken(str(uuid4()), 2))
    Search(session).rebuild()
    s.page.set_grid(False)
    s.navigate(Scope("category", item.category.uuid))
    settle(qtbot, s)
    s.page.view.setCurrentIndex(s.model.index(0))
    search = s.search
    qtbot.mouseClick(search.edit, Qt.MouseButton.LeftButton)
    lookup(qtbot, search, "语言 allocator")
    hit, = search.model.items
    assert hit.uuid == item.uuid and hit.relevance_score > 0
    assert set(hit.matches) == {"body", "category_path"}
    rows = {k: (v, m) for k, v, m in lines(hit)}
    assert rows["body_text"] == ("📚 allocator", [[3, 12]])
    assert all(rows[k][1] for k in ("inline_code", "code_block", "category_path"))
    search.page.order.setCurrentIndex(2)
    qtbot.waitUntil(lambda: search.ticket is None)
    assert search.model.items[0].relevance_score == hit.relevance_score
    s.page.view.themes.toggle()
    assert not search.page.results.grab().isNull()
    search.page.results.setCurrentIndex(search.model.index(0))
    qtbot.keyClick(search.page.results, Qt.Key.Key_Return)
    settle(qtbot, s)
    assert s.docs.get(item.uuid).last_read_at is not None
    search.show()
    assert search.edit.text() == "语言 allocator"
    search.edit.clear()
    settle(qtbot, s)
    assert not search.active() and not s.page.view.grid
    assert s.scope.uuid == item.category.uuid and s.page.view.currentIndex().row() == 0


# 空白筛选不依赖索引，多个标签必须同时关联，修改排序不写入分类。
def test_global_filters(desktop, qtbot):
    s, session = desktop(True)
    item = next(i for i in s.model.items if i.tags)
    second = s.taxonomy.create_tag("第二")
    s.docs.create("交集", item.category.uuid, [second.uuid, item.tags[0].uuid])
    s.refresh_navigation()
    settle(qtbot, s)
    search = s.search
    search.show()
    page = search.page
    page.category.setCurrentIndex(page.category.findData(item.category.uuid))
    for action in page.tags.menu().actions():
        action.trigger()
    qtbot.waitUntil(lambda: search.ticket is None)
    hit, = search.model.items
    assert hit.title == "交集" and hit.relevance_score is None
    assert len(page.keys()) == 2 and not search.typed
    page.clear.click()
    assert not search.active() and not page.keys()


# 每次输入在防抖之前立即撤销前一票据，迟到成功不得改变新结果。
def test_global_cancel_late(desktop, qtbot, monkeypatch):
    from markdownshelf.jobs import JobState
    from markdownshelf.jobs.protocol import JobUpdate, Progress
    s, session = desktop(True)
    Search(session).rebuild()
    search = s.search
    cancelled = []
    original = s.window.jobs.cancel
    monkeypatch.setattr(s.window.jobs, "cancel", lambda ticket: cancelled.append(ticket) or original(ticket))
    search.show()
    first = search.ticket
    search.edit.setText("对象")
    assert first in cancelled and search.timer.isActive() and search.ticket is None
    qtbot.waitUntil(lambda: not search.timer.isActive() and not search.ticket)
    assert len(search.model.items) == 1
    lookup(qtbot, search, "!!!")
    search.update(JobUpdate(first, JobState.COMPLETED, Progress(), Search(session).query()))
    assert not search.model.items
    search.request()
    last = search.ticket
    s.navigate(Scope())
    assert last in cancelled and not search.active()


# 分页过程中内容版本变化时必须从新首屏开始。
def test_global_cursor(desktop, qtbot):
    s, session = desktop(True)
    for i in range(30):
        s.docs.create(f"文档 {i}")
    search = s.search
    search.show()
    qtbot.waitUntil(lambda: search.ticket is None)
    assert len(search.model.items) == 30 and search.model.cursor
    s.docs.create("后来")
    search.page.more.click()
    qtbot.waitUntil(lambda: search.ticket is None)
    assert len(search.model.items) == 30 and search.model.items[0].title == "后来"
    search.page.more.click()
    qtbot.waitUntil(lambda: search.ticket is None)
    assert len(search.model.items) == 34 and not search.model.cursor


# 等到活动页的 WebChannel 和主题都完成，避免把仅创建窗口当作可编辑。
def editor(qtbot, shelf, key):
    shelf.open_document(key)
    settle(qtbot, shelf)
    workspace = shelf.workspace
    assert workspace.current == key
    view = workspace.tabs[key].view
    qtbot.waitUntil(lambda: view.bridge.loaded and bool(view.bridge.theme_applied), timeout=15000)
    return view


# 仅用于真实 WebEngine 测试，等待脚本与异步桥接分别完成。
def script(qtbot, view, expression):
    result = []
    view.page().runJavaScript(expression, result.append)
    qtbot.waitUntil(lambda: bool(result))
    return result[0]


# 两篇同名文档不能复用同一页；脏页跨书架、属性标签、关闭取消和主题变化保持内存。
def test_workspace_dirty(desktop, qtbot, monkeypatch):
    s, session = desktop(True)
    ws = s.workspace
    ws.set_autosave(False)
    doc = next(item for item in s.model.items if item.tags)
    other = s.docs.create(doc.title)
    view = editor(qtbot, s, doc.uuid)
    script(qtbot, view, "document.getElementById('plain').click()")
    qtbot.waitUntil(lambda: view.bridge.mode == "source")
    script(qtbot, view, """
        const area = document.querySelector("#source textarea");
        area.focus(); area.select();
        document.execCommand("insertText", false, "只在内存📚");
    """)
    qtbot.waitUntil(lambda: view.bridge.dirty)
    second = editor(qtbot, s, other.uuid)
    assert second != view and len(ws.tabs) == 2
    assert "未保存" in ws.page.tabs.accessibleTabName(0)
    assert "未保存" not in ws.page.tabs.accessibleTabName(1)
    s.page.view.themes.toggle()
    ws.cycle(-1)
    settle(qtbot, s)
    assert ws.current == doc.uuid and ws.tabs[doc.uuid].view == view
    ws.page.outline.more.click()
    ws.page.details.findChild(TagLink).click()
    settle(qtbot, s)
    assert s.scope.tags == (doc.tags[0].uuid,) and not ws.active()
    assert editor(qtbot, s, doc.uuid) == view
    assert view.bridge.markdown == "只在内存📚" and s.docs.get(doc.uuid).body_md == "**分配内存**"
    assert ws.page.tabs.count() == 2
    with monkeypatch.context() as patch:
        patch.setattr("markdownshelf.controllers.workspace.ask_save", lambda *args: "cancel")
        ws.remove(list(ws.tabs))
        assert len(ws.tabs) == 2 and not s.window.close()
    ws.remove([doc.uuid])
    assert ws.current == other.uuid and len(ws.tabs) == 1
    ws.remove([other.uuid])
    settle(qtbot, s)
    assert not ws.active() and not ws.tabs


# 正常退出只保存身份和布局。恢复原顺序及当前选区，跳过已回收文档并延迟后台加载。
def test_workspace_reopen(desktop, qtbot):
    s, session = desktop(True)
    keys = [row.uuid for row in s.model.items]
    key = keys[-1]
    s.docs.save(key, s.docs.get(key).revision, "笔记📚模板\n" * 120, "manual", EditToken(str(uuid4()), 3))
    for current in keys:
        view = editor(qtbot, s, current)
    script(qtbot, view, "document.getElementById('plain').click()")
    qtbot.waitUntil(lambda: view.bridge.mode == "source")
    script(qtbot, view, """
        const area = document.querySelector("#source textarea");
        area.setSelectionRange(2,4); area.scrollTop=300;
    """)
    s.workspace.page.outline.more.click()
    assert s.window.close()
    raw = s.settings.get_workspace_state()
    assert "笔记" not in raw and json.loads(raw)["active"] == key
    with closing(sqlite3.connect(session.info.root / "library.db", isolation_level=None)) as db:
        db.execute("UPDATE documents SET deleted_at=1 WHERE uuid=?", (keys[1],))
    session.close()
    s, _ = desktop()
    ws = s.workspace
    assert list(ws.tabs) == [keys[0], key] and ws.active() and ws.current == key
    assert ws.tabs[keys[0]].view is None and ws.page.details.isVisible()
    view = ws.tabs[key].view
    qtbot.waitUntil(lambda: view.bridge.loaded, timeout=15000)
    assert view.bridge.viewport == {"mode": "source", "selection": [2, 4], "scroll": 300}
    assert not view.bridge.dirty
    ws.remove([keys[0]])
    assert list(ws.tabs) == [key]


# 动态关闭当前页和批量关闭，确认失败的刷新不会释放原编辑器。
def test_workspace_close_group(desktop, qtbot, monkeypatch):
    s, _ = desktop(True)
    ws = s.workspace
    keys = [row.uuid for row in s.model.items]
    for key in keys:
        view = editor(qtbot, s, key)
    with monkeypatch.context() as patch:
        patch.setattr(view.bridge, "flush", lambda: 999)
        ws.open(keys[0])
        assert ws.current == keys[-1] and "保留原页" in s.window.statusBar().currentMessage()
    ws.page.tabs.closing.emit(keys[1:])
    assert ws.current == keys[0] and list(ws.tabs) == keys[:1]
    s.page.tab.click()
    settle(qtbot, s)
    assert not ws.active()
    ws.page.tabs.tabBarClicked.emit(0)
    assert ws.active() and ws.current == keys[0]
