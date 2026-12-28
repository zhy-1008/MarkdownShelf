import shutil
import subprocess
import sys
from threading import Timer
from uuid import uuid4

import pytest
from PySide6.QtNetwork import QLocalSocket

from _markdownshelf_core import Library, LibraryError, LibraryLease
from markdownshelf.app.instance import LibraryInstance, _encode, _identity, request_owner
from markdownshelf.app.registry import LibraryRegistry
from markdownshelf.app.bootstrap import create_window


# 各进程共享隔离配置，显式传入库目录，避免使用个人登记。
@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return LibraryRegistry(tmp_path / "app.exe")


# 子进程占有真实库直至测试进程终止它，握手文件区分锁已取得和端点已就绪。
_OWNER = """
from pathlib import Path
import sys
from PySide6.QtCore import QCoreApplication, QTimer
from markdownshelf.app.instance import LibraryInstance
from markdownshelf.app.registry import LibraryRegistry
app = QCoreApplication([])
root = Path(sys.argv[1])
folder = root.parent
session = LibraryRegistry(folder / "app.exe").open(root)
(folder / "locked").touch()
# 等待测试方发出就绪信号，保证第二进程先看到占用。
def listen():
    global owner
    if not (folder / 'start').exists():
        QTimer.singleShot(20, listen)
        return
    owner = LibraryInstance(session)
    # 在槽内构造路径，避免 Qt 弱引用临时对象。
    owner.activate.connect(lambda: (folder / "activated").touch())
    owner.request_backup.connect(lambda key: (folder / "backup").write_text(key))
listen()
QTimer.singleShot(20000, app.quit)
app.exec()
"""


# 在真实事件循环等待另一解释器，异常退出时也回收测试子进程。
def test_delayed_ipc_and_crash(qtbot, registry, tmp_path):
    info = Library.create(tmp_path, "A")
    copy = shutil.copytree(info.root, tmp_path / "copy")
    other = Library.create(tmp_path, "B")
    child = subprocess.Popen([sys.executable, "-c", _OWNER, info.root])
    try:
        qtbot.waitUntil((tmp_path / "locked").exists)
        assert not request_owner(info.root, info.library_uuid, "activate", 0.1)
        with pytest.raises(LibraryError) as busy:
            LibraryLease.acquire(copy)
        assert busy.value.code == "LibraryBusy"
        parallel = LibraryInstance.start(registry, other.root)
        assert parallel.session.is_open
        parallel.close()
        timer = Timer(0.15, (tmp_path / "start").touch)
        timer.start()
        assert LibraryInstance.start(registry, info.root) is None
        timer.join()
        assert (tmp_path / "activated").exists()
        assert request_owner(info.root, info.library_uuid, "request_backup")
        assert len((tmp_path / "backup").read_text()) == 36
    finally:
        child.kill()
        child.wait(timeout=10)
    registry.open(info.root).close()


# 从正式模块触发主线程激活，最小化窗口应恢复，且新进程及时退出。
def test_second_module_activates_window(qtbot, registry, tmp_path):
    info = Library.create(tmp_path, "窗口")
    owner = LibraryInstance.start(registry, info.root)
    window = create_window(tmp_path / "app.exe", str(uuid4()))
    qtbot.addWidget(window)
    owner.activate.connect(window.activate_library)
    window.showMinimized()
    qtbot.waitUntil(window.isMinimized)
    child = subprocess.Popen([sys.executable, "-m", "markdownshelf", "--library", info.root])
    try:
        qtbot.waitUntil(lambda: child.poll() is not None, timeout=7000)
        assert child.returncode == 0
        assert window.isVisible() and not window.isMinimized()
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=5)
        owner.close()


# 伪造版本、库、请求号、命令和帧不会触发信号，合法客户端仍可使用。
def test_reject_invalid_requests(qtbot, registry, tmp_path):
    info = Library.create(tmp_path, "协议")
    owner = LibraryInstance.start(registry, info.root)
    seen = []
    owner.activate.connect(lambda: seen.append(True))
    row = dict(version=1, uuid=info.library_uuid, request_id=str(uuid4()), command="activate",
               identity=_identity(info.root))
    packets = [_encode({**row, **bad}) for bad in (
        dict(version=True), dict(version=2), dict(uuid=str(uuid4())), dict(request_id="x"),
        dict(command="unknown"), dict(extra=True), dict(identity="other"),
    )]
    packets += [b"{}\n{}\n", b"x" * 513, b'{"version":1,' + _encode(row)[1:]]
    try:
        for frame in packets + [_encode(row)]:
            sock = QLocalSocket()
            sock.connectToServer("MarkdownShelf-" + info.library_uuid)
            assert sock.waitForConnected(500)
            sock.write(frame)
            sock.flush()
            qtbot.waitUntil(lambda: sock.state() == QLocalSocket.LocalSocketState.UnconnectedState)
        assert seen == [True]
    finally:
        owner.close()
