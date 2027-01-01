import hashlib
import re
import json
from pathlib import Path

from PySide6.QtCore import QBuffer, QFile, QIODevice, QUrl, Signal
from PySide6.QtWebEngineCore import (
    QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor, QWebEngineUrlRequestJob,
    QWebEngineUrlScheme, QWebEngineUrlSchemeHandler,
)


# 应用入口与静态资源共用一个受控来源。
ORIGIN = "shelf-app://editor/"
# 唯一可导航的页面。
ENTRY = ORIGIN + "index.html"
# 仅样机携带这两个固定的图片样本，不接收来自页面的文件路径。
SVG = "shelf-asset://1874f84d-4377-4574-bac6-3d134a6e83c4"
GIF = "shelf-asset://a8a87dfe-1779-4346-975e-3e8f74c9f97a"
# 源码运行时的静态文件根目录，发布打包另行适配。
ROOT = Path(__file__).resolve().parents[3] / "editor"
# URL 只查预先建立的资源表，响应类型同时约束请求目的。
_TYPES = {
    ".html": (b"text/html", QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame),
    ".js": (b"text/javascript", QWebEngineUrlRequestInfo.ResourceType.ResourceTypeScript),
    ".css": (b"text/css", QWebEngineUrlRequestInfo.ResourceType.ResourceTypeStylesheet),
    ".svg": (b"image/svg+xml", QWebEngineUrlRequestInfo.ResourceType.ResourceTypeImage),
    ".gif": (b"image/gif", QWebEngineUrlRequestInfo.ResourceType.ResourceTypeImage),
}


# 必须在创建 QApplication 之前执行。两个协议均不授予读取 file 或跳过 CSP 的能力。
def register_schemes() -> None:
    for name in (b"shelf-app", b"shelf-asset"):
        if QWebEngineUrlScheme.schemeByName(name).name():
            continue
        scheme = QWebEngineUrlScheme(name)
        scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
        scheme.setFlags(QWebEngineUrlScheme.Flag.SecureScheme)
        QWebEngineUrlScheme.registerScheme(scheme)


# 一方脚本使用显式清单，测试夹具和资源处理器共用。
EDITOR_FILES = ("index.html", "editor.css", "protocol.js", "format.js", "toolbar.js",
                "blocks.js", "code.js", "outline.js", "find.js", "links.js", "statistics.js", "segments.js", "editor.js")


# Chromium 会给仅含主机的地址补一个斜线，拒绝端口、查询、用户信息和任意文件路径。
IMAGE_URI = re.compile(r"shelf-asset://([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/?")


# 只读入固定文件和锁定的上游发行子集，缺失或校验失败时禁止启动页面。
def resources(root: Path = ROOT) -> dict[str, tuple[str, bytes]]:
    files = {}
    for name in EDITOR_FILES:
        files[ORIGIN + name] = (Path(name).suffix, (root / "src" / name).read_bytes())
    lock = json.loads((root / "vendor.lock.json").read_text("utf-8"))
    for name, checksum in lock["sha256"].items():
        data = (root / "vendor" / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != checksum:
            raise ValueError("editor.vendor_integrity")
        if name.startswith("vditor/dist/"):
            files[ORIGIN + name] = (Path(name).suffix, data)
    channel = QFile(":/qtwebchannel/qwebchannel.js")
    if not channel.open(QIODevice.OpenModeFlag.ReadOnly):
        raise RuntimeError("editor.missing_channel")
    files[ORIGIN + "qwebchannel.js"] = (".js", bytes(channel.readAll()))
    for uri, suffix in ((SVG, ".svg"), (GIF, ".gif")):
        data = (root / "src" / ("sample" + suffix)).read_bytes()
        files[uri] = files[uri + "/"] = (suffix, data)
    return files


# 由独立 profile 持有。拦截回调只查只读表，不触碰窗口或记录 URL。
class RequestFilter(QWebEngineUrlRequestInterceptor):
    # URL 与允许的资源请求种类一一对应。
    _allowed: dict[str, QWebEngineUrlRequestInfo.ResourceType]

    # 从载入时已校验的表提取用途，不复制脚本正文。
    def __init__(self, files, parent):
        super().__init__(parent)
        self._allowed = {url: _TYPES[ext][1] for url, (ext, _) in files.items()}

    # 仅接受白名单地址的 GET 以及正确用途，拒绝下载和外发。
    def interceptRequest(self, info: QWebEngineUrlRequestInfo) -> None:
        url = info.requestUrl().toString(QUrl.ComponentFormattingOption.FullyEncoded)
        if (
            info.requestMethod() != b"GET" or info.isDownload()
            or (self._allowed.get(url) != info.resourceType()
                and not (IMAGE_URI.fullmatch(url)
                         and info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeImage))
        ):
            info.block(True)


# profile 拥有的本地协议处理器。请求只借用启动时验证过的内存数据。
class LocalFiles(QWebEngineUrlSchemeHandler):
    # 只传规范 UUID 与请求对象，交给窗口的后台读任务。
    image_requested = Signal(str, object)
    # 正式编辑器查库，独立样机只显示自带的两个资源。
    managed = False
    # 两种协议共用的精确地址映射，内容在该 profile 的生命周期内只读。
    _files: dict[str, tuple[str, bytes]]

    # 绑定本页面的本地资源快照。
    def __init__(self, files, parent):
        super().__init__(parent)
        self._files = files

    # 处理器独立复核地址和方法。缓冲区由请求对象持有直至 WebEngine 完成异步读取。
    def requestStarted(self, job: QWebEngineUrlRequestJob) -> None:
        url = job.requestUrl().toString(QUrl.ComponentFormattingOption.FullyEncoded)
        image = IMAGE_URI.fullmatch(url)
        if self.managed and job.requestMethod() == b"GET" and image:
            self.image_requested.emit(image[1], job)
            return
        if job.requestMethod() != b"GET" or url not in self._files:
            job.fail(QWebEngineUrlRequestJob.Error.RequestDenied)
            return
        suffix, data = self._files[url]
        buffer = QBuffer(job)
        buffer.setData(data)
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        job.reply(_TYPES[suffix][0], buffer)
