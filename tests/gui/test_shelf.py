from uuid import uuid4

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPlainTextEdit

from _markdownshelf_core import Document, EditToken, Library, LibraryLease, Taxonomy
from markdownshelf.app.bootstrap import create_window
from markdownshelf.app.diagnostics import new_operation_id
from markdownshelf.controllers.shelf import ShelfController
from markdownshelf.models.shelf import Scope
from markdownshelf.ui.components.base import Button
from markdownshelf.ui.components.documents import cover_key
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
    reader = s.window.findChild(QPlainTextEdit)
    assert reader.isReadOnly() and reader.toPlainText() == "**分配内存**"
    reader.parentWidget().close()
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
