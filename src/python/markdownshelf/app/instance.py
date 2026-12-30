import json
import time
from pathlib import Path
from uuid import UUID, uuid4

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from _markdownshelf_core import Library, LibraryError, LibrarySession

from .registry import IdentityConflict, LibraryRegistry, _unique


# 本机一条命令和一个确认各自使用一行，连接只处理一次。
_LIMIT = 512


# 发送目录物理标识而非路径，避免同 UUID 的另一副本触发错误窗口。
def _identity(root: Path) -> str:
    info = root.stat()
    return f"{info.st_dev:x}-{info.st_ino:x}"


# 编码协议约定的短消息，字符串中的换行只会以转义形式出现。
def _encode(message: dict) -> bytes:
    return json.dumps(message, separators=(",", ":")).encode("ascii") + b"\n"


# 启动阶段仅在期限内等待所有者的端点。已发送后不重放同一请求。
def request_owner(root: Path, key: str, command: str, timeout: float = 1.5) -> bool:
    message = dict(version=1, uuid=key, request_id=str(uuid4()), command=command,
                   identity=_identity(root))
    deadline = time.monotonic() + timeout
    socket = QLocalSocket()
    socket.setReadBufferSize(_LIMIT + 1)
    try:
        while time.monotonic() < deadline:
            socket.connectToServer("MarkdownShelf-" + key)
            if socket.waitForConnected(50):
                break
            socket.abort()
            time.sleep(0.025)
        else:
            return False
        socket.write(_encode(message))
        socket.flush()
        while not socket.canReadLine():
            if time.monotonic() >= deadline or socket.bytesAvailable() > _LIMIT:
                return False
            if socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
                return False
            socket.waitForReadyRead(50)
        response = bytes(socket.readAll())
        if response == _encode(dict(request_id=message["request_id"], status="copy")):
            raise IdentityConflict("registry.copy")
        return response == _encode(dict(request_id=message["request_id"], status="accepted"))
    finally:
        socket.abort()


# 一个应用窗口持有一个此对象。Qt 主线程接收本机同用户请求，关闭端点后再交还会话。
class LibraryInstance(QObject):
    # 收到有效的同路径激活请求。
    activate = Signal()
    # 将请求号交给本库的备份调度器，接收不代表快照已完成。
    request_backup = Signal(str)
    # 生命周期覆盖监听及所有已接入的连接。
    session: LibrarySession
    # 只接受本机当前用户连接的 Qt 本地服务器。
    _server: QLocalServer
    # 监听期间持有的物理目录身份。
    _identity: str

    # 仅在取得真实租约后监听。端点创建失败由 start 收回库会话。
    def __init__(self, session: LibrarySession):
        super().__init__()
        self.session = session
        self._identity = _identity(session.info.root)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._accept)
        if not self._server.listen("MarkdownShelf-" + session.info.library_uuid):
            raise OSError("instance.listen")

    # 返回所有者，成功激活已有窗口时返回 None。未就绪超时保留原有占用错误。
    @classmethod
    def start(cls, registry: LibraryRegistry, root: Path,
              expected_uuid: str | None = None, *, choose_primary=False) -> "LibraryInstance | None":
        info = Library.inspect(root).info
        if expected_uuid is not None and expected_uuid != info.library_uuid:
            raise IdentityConflict("registry.changed")
        try:
            session = registry.open(info.root, expected_uuid=info.library_uuid, choose_primary=choose_primary)
        except LibraryError as error:
            if error.code == "LibraryBusy" and request_owner(info.root, info.library_uuid, "activate"):
                return None
            raise
        try:
            return cls(session)
        except BaseException:
            session.close()
            raise

    # 每条连接限长、限时，复用事件循环处理分片，慢客户端不阻塞窗口。
    def _accept(self) -> None:
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            client.setReadBufferSize(_LIMIT + 1)
            client.disconnected.connect(client.deleteLater)
            client.readyRead.connect(self._ready)
            QTimer.singleShot(1500, client, client.abort)
            self._receive(client)

    # 仅处理触发 readyRead 的本地连接。
    def _ready(self) -> None:
        self._receive(self.sender())

    # 严格检查帧、字段及规范请求号，拒绝额外命令和不匹配的库。
    def _receive(self, client: QLocalSocket) -> None:
        if client.bytesAvailable() > _LIMIT or not self._server.isListening():
            client.abort()
            return
        if not client.canReadLine():
            return
        raw = bytes(client.readAll())
        client.readyRead.disconnect(self._ready)
        try:
            if raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
                raise ValueError
            row = json.loads(raw.decode("ascii"), object_pairs_hook=_unique)
            if (not isinstance(row, dict)
                    or row.keys() != {"version", "uuid", "request_id", "command", "identity"}
                    or type(row["version"]) is not int or row["version"] != 1
                    or row["uuid"] != self.session.info.library_uuid
                    or row["command"] not in ("activate", "request_backup")
                    or not isinstance(row["request_id"], str)
                    or str(UUID(row["request_id"])) != row["request_id"]
                    or not UUID(row["request_id"]).int
                    or not isinstance(row["identity"], str)):
                raise ValueError
        except ValueError:
            client.abort()
            return
        status = "accepted"
        if row["identity"] != self._identity:
            status = "copy"
        elif row["command"] == "activate":
            self.activate.emit()
        else:
            self.request_backup.emit(row["request_id"])
        client.write(_encode(dict(request_id=row["request_id"], status=status)))
        client.disconnectFromServer()

    # 阻止新请求和迟到事件后释放独占权，可重复调用。
    def close(self) -> None:
        self._server.close()
        self.session.close()
