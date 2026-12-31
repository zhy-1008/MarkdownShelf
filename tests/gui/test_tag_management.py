import sqlite3
from contextlib import closing

import pytest
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit

from _markdownshelf_core import Document, Library, LibraryLease, Taxonomy
from markdownshelf.app.bootstrap import create_window
from markdownshelf.app.diagnostics import new_operation_id
from markdownshelf.controllers.shelf import ShelfController
from markdownshelf.models.shelf import Scope
from markdownshelf.ui.components.base import Button
from markdownshelf.ui.components.tag_picker import TagLink, TagPicker
from markdownshelf.ui.theme import ThemeManager


# 等待预览、事务及关联刷新完整交付。
def settle(qtbot, shelf):
    qtbot.waitUntil(lambda: not shelf.pending and shelf.model.epoch >= 0, timeout=10000)


# 准备来源、目标重叠与回收站文档，测试夹具才允许直接模拟回收状态。
@pytest.fixture
def manager(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    root = Library.create(tmp_path, "标签").root
    session = Library.open(root, LibraryLease.acquire(root))
    tax, docs = Taxonomy(session), Document(session)
    a, b = (tax.create_tag(name).uuid for name in ("alpha", "Beta"))
    docs.create("重叠", tag_uuids=[a, b])
    docs.create("来源", tag_uuids=[a])
    docs.create("目标", tag_uuids=[b])
    trash = docs.create("已回收", tag_uuids=[a])
    window = create_window(tmp_path / "app.exe", new_operation_id())
    qtbot.addWidget(window)
    window.resize(1280, 800)
    try:
        with closing(sqlite3.connect(root / "library.db", isolation_level=None)) as db:
            db.execute("UPDATE documents SET deleted_at=1 WHERE uuid=?", (trash.uuid,))
            shelf = ShelfController(window, session, ThemeManager(window, tmp_path / "config.json"),
                                    Button(session.info.display_name))
            window.show()
            settle(qtbot, shelf)
            shelf.page.nav.manage_button.click()
            yield shelf, shelf.tag_manager.page, a, b, db
    finally:
        window.close()
        session.close()


# 跨越核心每页 200 项的上限，末页的空标签也能按 UUID 进入空书架。
def test_management_last_page(manager, qtbot):
    shelf, page, a, b, _ = manager
    for i in range(199):
        last = shelf.taxonomy.create_tag(f"末页标签{i:03}")
    shelf.refresh_navigation()
    settle(qtbot, shelf)
    assert len(page.rows) == 201 and page.rows[last.uuid]["count"].text() == "0 篇"
    page.rows[last.uuid]["name"].click()
    settle(qtbot, shelf)
    assert shelf.page.empty.isVisible() and shelf.scope == Scope("tag", last.uuid)


# 按真实行按钮切换，名称与计数都按 UUID 过滤，绝不触发阅读。
def test_tags_to_shelf(manager, qtbot):
    shelf, page, a, b, _ = manager
    for key, control in ((a, "name"), (b, "count")):
        assert page.isVisible() and page.rows[key]["count"].text() == "2 篇"
        assert "2 篇关联文档" in shelf.page.nav.buttons[Scope("tag", key)].accessibleName()
        page.rows[key][control].click()
        settle(qtbot, shelf)
        assert shelf.scope == Scope("tag", key) and len(shelf.model.items) == 2
        assert all(key in {tag.uuid for tag in d.tags} and d.last_read_at is None for d in shelf.model.items)
        shelf.page.nav.manage_button.click()
    shelf.page.view.themes.toggle()
    assert not page.grab().isNull()


# 填写真实创建和改名表单，验证大小写冲突时界面与导航继续使用原值。
def test_manage_names(manager, qtbot):
    shelf, page, a, b, _ = manager

    # 通过活动对话框录入，实际确认按钮应在输入有效后启用。
    def enter(value):
        dialog = QApplication.activeModalWidget()
        dialog.findChild(QLineEdit).setText(value)
        dialog.confirm.click()

    QTimer.singleShot(0, lambda: enter("  新标签  "))
    page.create.click()
    settle(qtbot, shelf)
    new = next(t for t in shelf.tags.values() if t.name == "新标签")
    assert page.rows[new.uuid]["count"].text() == "0 篇"
    QTimer.singleShot(0, lambda: enter("ALPHA"))
    page.rows[a]["rename"].click()
    settle(qtbot, shelf)
    assert page.rows[a]["name"].text() == "ALPHA" and shelf.tags[a].active_documents == 2
    QTimer.singleShot(0, lambda: enter("beta"))
    page.rows[a]["rename"].click()
    settle(qtbot, shelf)
    assert "已存在" in page.notice.text() and shelf.tags[a].name == "ALPHA"
    assert shelf.tags[b].name == "Beta" and page.isEnabled()


# 真实下拉框排除来源，预览显示两类数量，合并以目标 UUID 替换当前和历史范围。
def test_merge_preview_and_navigation(manager, qtbot, monkeypatch):
    shelf, page, a, b, db = manager
    page.rows[a]["name"].click()
    settle(qtbot, shelf)
    shelf.page.nav.manage_button.click()
    prompts = []

    # 确认唯一有效目标，检查选项使用 UUID。
    def select():
        dialog = QApplication.activeModalWidget()
        box = dialog.findChild(QComboBox)
        assert box.count() == 1 and box.currentData() == b
        dialog.confirm.click()

    monkeypatch.setattr("markdownshelf.controllers.tags.confirm",
                        lambda parent, title, message, action: prompts.append(message) or True)
    QTimer.singleShot(0, select)
    page.rows[a]["merge"].click()
    settle(qtbot, shelf)
    assert all(text in prompts[0] for text in ("alpha", "Beta", "UUID", "活跃文档 2 篇", "回收站文档 1 篇"))
    assert page.isVisible() and a not in page.rows and page.rows[b]["count"].text() == "3 篇"
    assert not page.rows[b]["merge"].isEnabled()
    assert db.execute("SELECT count(*) FROM document_tags").fetchone() == (4,)
    assert Scope("tag", a) not in shelf.history and Scope("tag", a) not in shelf.page.nav.buttons
    shelf.page.tab.click()
    settle(qtbot, shelf)
    assert shelf.scope == Scope("tag", b) and len(shelf.model.items) == 3


# 删除前取消、提交末尾失败与成功路径，逐次核对管理行和原文档。
def test_delete_preview_and_rollback(manager, qtbot, monkeypatch):
    shelf, page, a, b, db = manager
    prompts = []
    before = db.execute("SELECT * FROM documents ORDER BY id").fetchall()
    monkeypatch.setattr("markdownshelf.controllers.tags.confirm",
                        lambda parent, title, message, action: prompts.append(message) or False)
    page.rows[a]["delete"].click()
    settle(qtbot, shelf)
    assert "回收站文档 1 篇" in prompts[0] and "活跃文档 2 篇" in prompts[0] and a in page.rows
    db.execute("CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END")
    monkeypatch.setattr("markdownshelf.controllers.tags.confirm", lambda *args: True)
    page.rows[a]["delete"].click()
    settle(qtbot, shelf)
    assert page.notice.property("role") == "error" and page.rows[a]["count"].text() == "2 篇"
    assert shelf.taxonomy.preview_delete_tag(a).trashed_documents == 1
    db.execute("DROP TRIGGER fail")
    page.rows[a]["delete"].click()
    settle(qtbot, shelf)
    assert list(page.rows) == [b] and a not in shelf.tags
    assert db.execute("SELECT * FROM documents ORDER BY id").fetchall() == before
    assert db.execute("SELECT count(*) FROM document_tags").fetchone() == (2,)


# 预览和确认之间实际提交新内容，验证用户看到重新预览提示，旧计数不被假定为成功。
@pytest.mark.parametrize("action", ["merge", "delete"])
def test_preview_changed(manager, qtbot, monkeypatch, action):
    shelf, page, a, b, _ = manager
    monkeypatch.setattr("markdownshelf.controllers.tags.choose_target", lambda *args: b)

    # 模拟另一条已经排队的写入在用户阅读影响范围期间抵达。
    def change(*args):
        shelf.docs.create("迟到关联", tag_uuids=[a])
        return True

    monkeypatch.setattr("markdownshelf.controllers.tags.confirm", change)
    page.rows[a][action].click()
    settle(qtbot, shelf)
    assert "重新预览" in page.notice.text() and set(page.rows) == {a, b}
    assert shelf.taxonomy.preview_delete_tag(a).active_documents == 3


# 退出管理页后，即使预览回包可达也不得弹出确认或执行删除。
def test_late_tag_preview(manager, qtbot, monkeypatch):
    shelf, page, a, b, _ = manager
    prompts = []
    monkeypatch.setattr("markdownshelf.controllers.tags.confirm", lambda *args: prompts.append(args))
    page.rows[a]["delete"].click()
    shelf.page.tab.click()
    settle(qtbot, shelf)
    assert not prompts and set(shelf.tags) == {a, b} and not page.isVisible()


# 对部分关系只处理明确指定的项，提交失败整批保持原状。
@pytest.mark.parametrize("fail", [False, True])
def test_pick_relations(manager, qtbot, fail):
    s, _, a, b, db = manager
    s.page.tab.click()
    settle(qtbot, s)
    items = [item for item in s.model.items if len(item.tags) == 1]

    # 使用同一选择器检查部分选中、差集预览与筛选后的保留关系。
    def pick():
        dialog = QApplication.activeModalWidget()
        picker = dialog.findChild(TagPicker)
        assert picker.rows[b].checkState() == Qt.CheckState.PartiallyChecked
        picker.rows[a].setCheckState(Qt.CheckState.Checked)
        picker.findChild(QLineEdit).setText("Beta")
        assert picker.add == [a] and not picker.remove and "新增 1" in picker.preview.text()
        dialog.confirm.click()

    if fail:
        db.execute("CREATE TRIGGER stop BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END")
    QTimer.singleShot(0, pick)
    s.edit_tags(items)
    settle(qtbot, s)
    assert s.tags[a].active_documents == (2 if fail else 3)
    assert s.tags[b].active_documents == 2
    assert sum(len(s.docs.get(item.uuid).tags) for item in items) == (2 if fail else 3)


# 真正的卡片和属性按钮使用键鼠进入交集，回退不依赖旧页。
@pytest.mark.parametrize("grid", [False, True])
def test_chip_return(manager, qtbot, grid):
    s, _, a, b, db = manager
    s.page.tab.click()
    settle(qtbot, s)
    s.page.set_grid(grid)
    view = s.page.view
    opened = []
    view.opened.connect(opened.append)
    index = next(i for i, item in enumerate(s.model.items) if len(item.tags) == 2)
    key = s.model.items[index].uuid
    view.setCurrentIndex(s.model.index(index))
    s.page.toggle(1)
    qtbot.waitUntil(lambda: (key, a) in view.links)
    link = view.links[key, a]
    qtbot.mouseDClick(link, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(link, Qt.MouseButton.LeftButton)
    settle(qtbot, s)
    assert s.scope == Scope("tag", a) and not opened
    index = next(i for i, item in enumerate(s.model.items) if item.uuid == key)
    view.setCurrentIndex(s.model.index(index))
    link = next(v for v in s.page.details.findChildren(TagLink) if v.key == b)
    qtbot.keyClick(link, Qt.Key.Key_Return)
    settle(qtbot, s)
    assert s.scope.tags == (a, b) and [i.uuid for i in s.model.items] == [key]
    assert not opened and s.docs.get(key).last_read_at is None
    s.page.set_grid(not grid)
    for scope in (Scope("tag", a), Scope()):
        s.page.back.click()
        settle(qtbot, s)
        assert s.scope == scope and view.grid == grid
        assert view.currentIndex().data(Qt.ItemDataRole.UserRole).uuid == key


# 合并替换当前和待返回状态的 UUID，删除清理最后的筛选。
def test_remap_sources(manager, qtbot):
    s, _, a, b, db = manager
    s.page.tab.click()
    settle(qtbot, s)
    for key in (a, b):
        s.tag(key)
        settle(qtbot, s)
    s.tag_manager._saved(s.taxonomy.merge_tags(a, b))
    settle(qtbot, s)
    assert s.scope.tags == (b,) and s.decode(s.sources[-1]).tags == (b,)
    s.tag_manager._saved(s.taxonomy.delete_tag(b))
    settle(qtbot, s)
    assert s.scope == Scope() and "删除标签" in s.window.statusBar().currentMessage()
