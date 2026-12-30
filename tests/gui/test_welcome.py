import os
import shutil
import subprocess
import sys

import pytest
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from _markdownshelf_core import Library, LibraryLease
from markdownshelf.app.bootstrap import create_window
from markdownshelf.app.diagnostics import new_operation_id
from markdownshelf.app.registry import LibraryRegistry
from markdownshelf.controllers.libraries import Libraries
from markdownshelf.ui.components.base import Button
from markdownshelf.ui.pages.welcome import Welcome
from markdownshelf.ui.theme import ThemeManager


# 各用例在临时安装配置里启动空窗口，结束时显式关闭任务、进程端点和租约。
@pytest.fixture
def navigation(qtbot, tmp_path, monkeypatch):
    for key in ("APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(key, str(tmp_path))
    app = tmp_path / "app.exe"
    window = create_window(app, new_operation_id())
    qtbot.addWidget(window)
    service = Libraries(window, app, ThemeManager(window, tmp_path / "config.json"))
    yield service
    service.close()
    window.close()


# 自动填写真实模态表单并点击确认，取消不发布，非空目录不覆盖。
def test_create_from_welcome(navigation, tmp_path, qtbot):
    nav = navigation
    nav.start([])
    nav.window.show()
    buttons = nav.window.centralWidget().findChildren(Button)
    create = next(b for b in buttons if b.text() == "创建新文档库")
    QTimer.singleShot(0, lambda: QApplication.activeModalWidget().reject())
    create.click()
    assert not LibraryRegistry(nav.executable).recent()
    folder = tmp_path / "已有"
    folder.mkdir()
    (folder / "test.txt").write_text("keep")
    nav.create_at(tmp_path, "已有")
    assert "非空" in nav.window.statusBar().currentMessage()
    assert (folder / "test.txt").read_text() == "keep"

    # 名称和父目录全部有效后才可以确认。
    def fill():
        box = QApplication.activeModalWidget()
        assert not box.confirm.isEnabled()
        box.name.setText("技术笔记库")
        box.folder.setText(str(tmp_path))
        box.confirm.click()

    QTimer.singleShot(0, fill)
    qtbot.mouseClick(create, Qt.MouseButton.LeftButton)
    entry = LibraryRegistry(nav.executable).recent()[0]
    assert nav.owner.session.info.library_uuid == entry.library_uuid and entry.opened_at > 0
    assert nav.window.windowTitle().startswith("技术笔记库")
    nav.close()
    assert LibraryLease.acquire(entry.root).valid


# 启动时遇到失联库仍显示最近列表，允许点击其他真实条目并验证预期身份。
def test_recent_recovery(navigation, tmp_path):
    nav = navigation
    registry = LibraryRegistry(nav.executable)
    for name in ("甲", "乙"):
        registry.open(Library.create(tmp_path, name).root).close()
    (tmp_path / "乙").rename(tmp_path / "移动")
    nav.start([])
    page = nav.window.centralWidget()
    assert isinstance(page, Welcome) and nav.failed
    button = next(b for b in page.findChildren(Button) if b.accessibleName() == "甲")
    assert button.height() >= 70
    button.click()
    assert nav.owner.session.info.display_name == "甲" and not nav.failed
    nav.open(tmp_path / "甲")
    assert not nav.forwarded


# 副本必须经手工选择并确认，拒绝时不能改登记。
def test_confirm_copy(navigation, tmp_path, monkeypatch):
    registry = LibraryRegistry(navigation.executable)
    root = Library.create(tmp_path, "原库").root
    registry.open(root).close()
    copy = shutil.copytree(root, tmp_path / "副本")
    navigation.start(["--library", str(copy)])
    assert navigation.failed and not navigation.owner
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    navigation.open(copy, manual=True)
    assert registry.recent()[0].root == root
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    navigation.open(copy, manual=True)
    assert registry.recent()[0].root == copy


# 已打开的窗口只为另一库分发启动请求，真实第二解释器验证并行开库和错 UUID 拒绝。
def test_parallel_windows(navigation, tmp_path, monkeypatch):
    nav = navigation
    a, b = (Library.create(tmp_path, n) for n in ("A", "B"))
    nav.start(["--library", str(a.root)])
    calls = []
    monkeypatch.setattr("markdownshelf.controllers.libraries.launch",
                        lambda root, expected: calls.append((root, expected)) or True)
    nav.open(b.root, b.library_uuid)
    assert calls == [(b.root, b.library_uuid)]
    for expected, code in ((b.library_uuid, 0), (a.library_uuid, 1)):
        child = subprocess.run([sys.executable, "-m", "markdownshelf", "--smoke-test",
                                "--library", str(b.root), "--expected-uuid", expected],
                               env=os.environ.copy(), capture_output=True, timeout=20)
        assert child.returncode == code, child.stderr
        assert nav.owner.session.is_open
    assert LibraryRegistry(nav.executable).recent()[0].library_uuid == b.library_uuid
