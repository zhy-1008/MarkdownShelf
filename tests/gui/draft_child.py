import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from _markdownshelf_core import Library, LibraryLease
from markdownshelf.app.bootstrap import create_window
from markdownshelf.app.diagnostics import new_operation_id
from markdownshelf.controllers.shelf import ShelfController
from markdownshelf.editor.resources import register_schemes
from markdownshelf.ui.components.base import Button
from markdownshelf.ui.theme import ThemeManager


# 在隔离库中走真实页面、三秒时钟和后台事务，父进程将在收到确认后强制终止本进程。
def main():
    register_schemes()
    app = QApplication([])
    root = Path(sys.argv[1])
    session = Library.open(root, LibraryLease.acquire(root))
    window = create_window(root.parent / "app.exe", new_operation_id())
    shelf = ShelfController(window, session, ThemeManager(window, root.parent / "config.json"), Button("草稿库"))
    window.show()
    ws = shelf.workspace
    ws.set_autosave(False)
    key = shelf.docs.create("异常退出").uuid
    step = 0

    # 每步只发一次输入，写入标记文件后继续保持库租约和未关闭的编辑窗口。
    def check():
        nonlocal step
        if step == 0 and ws.restored:
            step = 1
            ws.open(key)
        elif step == 1 and ws.current == key and ws.tabs[key].view.bridge.loaded:
            step = 2
            ws.tabs[key].view.page().runJavaScript("document.getElementById('plain').click()")
        elif step == 2 and ws.tabs[key].view.bridge.mode == "source":
            step = 3
            ws.tabs[key].view.page().runJavaScript("""
                document.querySelector('#source textarea').focus();
                document.execCommand('insertText', false, '异常退出📚');
            """)
        elif step == 3 and ws.tabs[key].save.protected:
            step = 4
            (root.parent / "ready").write_text(key, "utf-8")

    timer = QTimer(interval=40)
    timer.timeout.connect(check)
    timer.start()
    QTimer.singleShot(30000, app.quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
