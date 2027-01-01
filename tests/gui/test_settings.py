import sqlite3
from contextlib import closing

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QLabel, QStyle

from _markdownshelf_core import SortSpec
from markdownshelf.app.commands import COMMANDS
from markdownshelf.app.config import configuration
from markdownshelf.app.diagnostics import Event, Level, new_operation_id
from markdownshelf.app.log_files import LogResult
from markdownshelf.ui.components.base import Button
from markdownshelf.ui.window import visible_geometry
from test_saving import replace
from test_shelf import desktop, editor, settle


# 在真实书架上进入独立设置页，默认排序需要等待本库异步读取。
def preferences(shelf, qtbot):
    shelf.page.nav.settings.click()
    settle(qtbot, shelf)
    page = shelf.preferences.page
    assert page.isVisible() and not shelf.page.outer.isVisible()
    return page


# 用实际激活信号提交选择，回填组合框不应自己产生写入。
def choose(combo, value):
    combo.setCurrentIndex(combo.findData(value))
    combo.activated.emit(combo.currentIndex())


# 核对设计稿的五类常规设置与单独高级区、明暗预览、键位来源及日志等级实效。
def test_preference_page(desktop, qtbot, monkeypatch):
    shelf, _ = desktop(True)
    page = preferences(shelf, qtbot)
    assert [b.text() for b in page.entries] == ["外观", "文档库", "保存与备份", "快捷键", "关于", "高级"]
    assert page.themes["light"].isChecked() and not page.switches["debug_log"].isVisible()
    page.themes["dark"].click()
    assert configuration(shelf.config)["theme"] == "dark" and page.themes["dark"].isChecked()
    shelf.window.resize(960, 640)
    qtbot.wait(50)
    for index, button in enumerate(page.entries):
        button.click()
        assert page.pages.currentIndex() == index
        assert page.pages.currentWidget().horizontalScrollBar().maximum() == 0
        assert not page.grab().isNull()
    labels = [label.text() for label in page.pages.widget(3).findChildren(QLabel)]
    assert all(c.description() in labels and c.key in labels for c in COMMANDS)
    logger = shelf.window.logger
    event = dict(op_id=new_operation_id(), level=Level.DEBUG)
    assert logger.record(Event.OPERATION_STARTED, **event) == LogResult.FILTERED
    page.switches["debug_log"].click()
    assert logger.record(Event.OPERATION_STARTED, **event) == LogResult.WRITTEN
    page.entries[4].click()
    paths = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: paths.append(url.toLocalFile()) or True)
    next(b for b in page.pages.widget(4).findChildren(Button) if b.text() == "打开日志目录").click()
    assert paths == [logger.directory.as_posix()]
    page.exit.click()
    settle(qtbot, shelf)
    assert shelf.page.inner.isVisible()


# 已有库保留自己的视图与侧栏设置，重开时按当前屏幕恢复保存的窗口矩形。
def test_appearance_restore(desktop, qtbot, tmp_path):
    configuration(tmp_path / "config.json", default_view="list", window=[90000, -8000, 1140, 740])
    shelf, session = desktop(True)
    assert not shelf.page.view.grid
    assert shelf.window.screen().availableGeometry().contains(shelf.window.geometry())
    page = preferences(shelf, qtbot)
    choose(page.default, "grid")
    for name, width in (("left_width", 265), ("right_width", 304)):
        page.numbers[name].setValue(width)
    page.switches["right_visible"].click()
    page.exit.click()
    settle(qtbot, shelf)
    assert not shelf.page.view.grid and shelf.page.details.isVisible()
    assert abs(shelf.page.nav.width() - 265) <= 3
    assert abs(shelf.page.details.width() - 304) <= 3
    shelf.window.resize(1120, 714)
    shelf.window.move(45, 54)
    qtbot.wait(50)
    normal = shelf.window.geometry()
    assert shelf.window.close()
    session.close()
    saved = configuration(shelf.config)
    assert saved["default_view"] == "grid" and saved["window"] == list(normal.getRect())
    other, _ = desktop()
    assert not other.page.view.grid and other.page.details.isVisible()
    # 保存的是关窗时的矩形，重开时须按可用工作区及标题栏高度校正。
    margin = other.window.style().pixelMetric(QStyle.PixelMetric.PM_TitleBarHeight)
    screens = [QApplication.primaryScreen(), *QApplication.screens()]
    areas = [screen.availableGeometry().adjusted(0, margin, 0, 0) for screen in screens if screen]
    restored = other.window.geometry()
    assert restored == visible_geometry(saved["window"], areas)
    assert any(area.contains(restored) for area in areas)


# 从不同显示器大小、负坐标和已经移除的显示器恢复，原屏不足时允许缩小。
def test_screen_removed():
    a, b = QRect(0, 0, 1280, 760), QRect(-1600, 0, 1600, 860)
    small = QRect(0, 31, 1024, 697)
    assert visible_geometry([45, 85, 1028, 714], [small]) == small
    assert visible_geometry([-1500, 30, 1000, 700], [a, b]) == QRect(-1500, 30, 1000, 700)
    assert a.contains(visible_geometry([-1500, 30, 1000, 700], [a]))
    assert visible_geometry([20, 80, 2048, 1600], [a]) == a
    assert visible_geometry([0, 0, 1, 1], [QRect(0, 0, 800, 540)]) == QRect(0, 0, 800, 540)


# 实际库事务只改变默认值。有偏好的分类不受影响，触发器强制回滚后控件也恢复。
def test_default_sort(desktop, qtbot):
    shelf, session = desktop(True)
    a, b = list(shelf.categories)[:2]
    shelf.settings.set_category_sort(a, SortSpec("created_at", "desc"))
    page = preferences(shelf, qtbot)
    page.entries[1].click()
    choose(page.order, "title")
    settle(qtbot, shelf)
    choose(page.direction, "asc")
    settle(qtbot, shelf)
    assert shelf.settings.get_shelf_sort(a).field == "created_at"
    assert shelf.settings.get_shelf_sort(b).field == "title"
    with closing(sqlite3.connect(session.info.root / "library.db", isolation_level=None)) as db:
        db.execute("CREATE TRIGGER stop BEFORE UPDATE ON library_settings BEGIN SELECT raise(ABORT,'fail'); END")
        choose(page.direction, "desc")
        settle(qtbot, shelf)
        assert page.warning.isVisible() and page.direction.currentData() == "asc"
        assert shelf.settings.get_shelf_sort().direction == "asc"
        db.execute("DROP TRIGGER stop")
    page.exit.click()
    settle(qtbot, shelf)
    assert shelf.page.sort == ("title", "asc")


# 仅聚焦数值框不视为编辑。接收别处提交的间隔后，通过键盘返回书架不能覆盖它。
def test_focused_update(desktop, qtbot):
    shelf, _ = desktop(True)
    page = preferences(shelf, qtbot)
    page.entries[2].click()
    seconds = page.numbers["autosave_seconds"]
    seconds.setFocus()
    qtbot.waitUntil(seconds.hasFocus)
    changes = []
    page.change.connect(lambda key, value: changes.append((key, value)))
    configuration(shelf.config, autosave_seconds=24)
    qtbot.waitUntil(lambda: seconds.value() == 24)
    qtbot.keyClick(seconds, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    settle(qtbot, shelf)
    assert shelf.page.inner.isVisible() and not changes
    assert configuration(shelf.config)["autosave_seconds"] == 24
    assert preferences(shelf, qtbot) is page
    seconds.setFocus()
    seconds.selectAll()
    qtbot.keyClicks(seconds, "16")
    assert not changes
    qtbot.keyClick(seconds, Qt.Key.Key_Return)
    assert changes == [("autosave_seconds", 16)]
    assert configuration(shelf.config)["autosave_seconds"] == 16


# 关闭正式保存后修改仍在内存和草稿。配置故障回滚开关，跨窗口通知只改变未来计时。
def test_policy_updates(desktop, qtbot, monkeypatch):
    shelf, _ = desktop(True)
    key = shelf.model.items[0].uuid
    view = editor(qtbot, shelf, key)
    page = preferences(shelf, qtbot)
    page.entries[2].click()
    seconds = page.numbers["autosave_seconds"]
    seconds.setValue(17)
    save = shelf.workspace.tabs[key].save
    assert save.timer.interval() == 17000
    with monkeypatch.context() as patch:
        # 模拟只读配置，不影响已持有的全局快照。
        def fail(*args, **kwargs):
            raise OSError("config.write")

        patch.setattr("markdownshelf.ui.theme.configuration", fail)
        page.switches["autosave"].click()
        assert page.warning.isVisible() and page.switches["autosave"].isChecked()
        assert shelf.workspace.autosave
        seconds.setValue(29)
        assert seconds.value() == 17 and save.timer.interval() == 17000
    page.switches["autosave"].click()
    page.exit.click()
    settle(qtbot, shelf)
    shelf.workspace.open(key)
    replace(qtbot, view, "继续编辑")
    assert not save.timer.isActive() and save.protection.interval() == 3000
    configuration(shelf.config, autosave_seconds=21, autosave=True, theme="dark", window=[100, 100, 960, 640])
    original = shelf.window.geometry()
    qtbot.waitUntil(lambda: save.timer.interval() == 21000)
    assert save.timer.isActive() and view.bridge.dirty and shelf.window.geometry() == original
    assert shelf.docs.get(key).body_md == "" and view.bridge.markdown == "继续编辑"
