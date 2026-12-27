import json
import os
import subprocess
import sys

from PySide6.QtCore import QThread, Qt, QTimer
from PySide6.QtWidgets import QPushButton

from markdownshelf.app.bootstrap import create_window
from markdownshelf.app.diagnostics import new_operation_id


# 用真实 Qt 事件循环和点击检查窗口线程、中文状态与关闭。
def test_window_lifetime(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    window = create_window(tmp_path / "MarkdownShelf.exe", new_operation_id())
    qtbot.addWidget(window)
    assert window.thread() == QThread.currentThread()
    window.show()
    qtbot.waitUntil(window.isVisible)
    assert window.statusBar().currentMessage() == "已就绪"
    ticks = []
    # 记录一次事件循环回调，证明显示窗口后仍能调度。
    def mark():
        ticks.append(True)

    QTimer.singleShot(0, mark)
    qtbot.waitUntil(lambda: bool(ticks))
    button = window.findChild(QPushButton)
    assert button.text() == "退出"
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(window.isHidden)


# 日志根路径指向普通文件时，不破坏原始文件也不妨碍用户退出。
def test_unwritable_logs(qtbot, tmp_path, monkeypatch):
    blocked = tmp_path / "blocked"
    blocked.write_bytes(b"original")
    monkeypatch.setenv("LOCALAPPDATA", str(blocked))
    window = create_window(tmp_path / "MarkdownShelf.exe", new_operation_id())
    qtbot.addWidget(window)
    window.show()
    assert "无法写入" in window.statusBar().currentMessage()
    assert window.close()
    assert blocked.read_bytes() == b"original"


# 启动独立解释器验证模块入口和最终退出码，确认两条日志关联同一个操作。
def test_module_entry(tmp_path):
    completed = subprocess.run(
        [sys.executable, "-m", "markdownshelf", "--smoke-test"],
        cwd=tmp_path,
        env={**os.environ, "LOCALAPPDATA": str(tmp_path)},
        capture_output=True,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
    log = next((tmp_path / "MarkdownShelf" / "logs").glob("*.jsonl"))
    start, stop = map(json.loads, log.read_text(encoding="utf-8").splitlines())
    assert (start["event"], stop["event"]) == ("app.started", "app.stopped")
    assert start["op_id"] == stop["op_id"]
