import json
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from markdownshelf.app.config import configuration
from markdownshelf.ui.components.base import Button, Dialog, bar, chip, field, menu
from markdownshelf.ui.theme import ThemeManager
from markdownshelf.ui.theme.qt_theme_adapter import QtThemeAdapter
from markdownshelf.ui.theme.tokens import COLORS, snapshot
from markdownshelf.ui.theme.web_theme_adapter import WebThemeAdapter


# 主题两列使用同一契约，任一缺失或非法时禁止下发半套样式。
def test_theme_contract():
    theme = snapshot("dark", 2)
    with pytest.raises(TypeError):
        theme.tokens["accent"] = ""
    for bad in ({}, {**COLORS, "accent": ("#ffffff", "url(x)")}):
        with pytest.raises(ValueError):
            snapshot("light", 1, bad)
    fixture = Path(__file__).parents[1] / "contracts/theme.v2.json"
    assert WebThemeAdapter.payload(theme) == json.loads(fixture.read_text("utf-8"))


# 两个独立订阅者通过真实目录通知观察替换，其他实例的字段得到保留。
def test_theme_sync(qtbot, tmp_path):
    host = QWidget()
    qtbot.addWidget(host)
    path = tmp_path / "config.json"
    first = ThemeManager(host, path)
    other = ThemeManager(host, path)
    configuration(path, backup="02:00")
    first.toggle()
    qtbot.waitUntil(lambda: other.current == first.current)
    assert other.current.generation == 2
    assert configuration(path)["backup"] == "02:00"
    other.toggle()
    qtbot.waitUntil(lambda: first.current.theme_id == "light")


# 坏配置备份并回到默认值，未来版本不可被当前写入覆盖。
def test_bad_theme(qtbot, tmp_path):
    host = QWidget()
    qtbot.addWidget(host)
    path = tmp_path / "config.json"
    path.write_text('{"version":1,"theme":"bad"}')
    service = ThemeManager(host, path)
    assert service.current.theme_id == "light" and list(tmp_path.glob("*.broken-*.json"))
    path.write_text('{"version":2}')
    with pytest.raises(OSError):
        configuration(path, theme="dark")
    assert json.loads(path.read_bytes()) == {"version": 2}


# 同一个弹窗在替换语义色和切换主题时保留输入与键盘顺序。
def test_components(qtbot):
    dialog = Dialog(None, "测试", "确定")
    qtbot.addWidget(dialog)
    edit = field("标题", "内容")
    toolbar = bar("工具栏")
    button = Button("文件", "flat", "folder")
    button.setMenu(menu(button, "菜单"))
    toolbar.layout().addWidget(button)
    tag = chip("测试标签")
    for item in (edit, tag, toolbar):
        dialog.body.addWidget(item)
    dialog.confirm.setDisabled(True)
    QtThemeAdapter.apply(snapshot("dark", 1, {**COLORS, "accent": ("#ffffff", "#CCDDEE")}))
    dialog.show()
    dialog.activateWindow()
    edit.setFocus()
    qtbot.waitUntil(edit.hasFocus)
    qtbot.keyClick(edit, Qt.Key.Key_Tab)
    assert tag.hasFocus() and tag.accessibleName() == "测试标签"
    qtbot.keyClick(tag, Qt.Key.Key_Space)
    assert tag.isChecked() and not button.icon().isNull()
    QtThemeAdapter.apply(snapshot("light", 2))
    assert edit.text() == "内容" and not dialog.confirm.isEnabled()
