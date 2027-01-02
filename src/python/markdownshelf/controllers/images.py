import re
from pathlib import Path
from xml.etree import ElementTree

from PySide6.QtCore import QBuffer, QIODevice, QObject
from PySide6.QtGui import QImage, QImageReader
from PySide6.QtWidgets import QFileDialog
from shiboken6 import isValid

from _markdownshelf_core import LibraryError


# 输入上限与核心一致，防止超大文件在内存中复制多次。
LIMIT = 64 * 1024 * 1024
# SVG 仅允许静态图形和文字，排除脚本、动画、外部资源及内嵌 HTML。
SHAPES = frozenset("svg g path circle ellipse line polyline polygon rect text tspan title desc defs".split())


# 先拒绝声明、引用和非 UTF-8，再对实际 XML 元素和解码后的属性做白名单检查。
def safe_svg(data):
    text = data.decode("utf-8-sig").strip()
    if "<!" in text or "<?" in re.sub(r"^<\?xml\s[^?]*\?>", "", text) or "\x00" in text:
        raise ValueError("image.xml")
    root = ElementTree.fromstring(text)
    if root.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
        raise ValueError("image.svg")
    for node in root.iter():
        if node.tag.removeprefix("{http://www.w3.org/2000/svg}") not in SHAPES:
            raise ValueError("image.element")
        for key, value in node.attrib.items():
            if (key.lower().startswith("on") or key.lower() in ("href", "style", "src") or "}" in key
                    or re.search(r"url\s*\(|:|\\|@", value, re.I)):
                raise ValueError("image.attribute")


# 后台线程按签名选择本地解码器，保留 GIF 等原格式；仅无编码的剪贴板位图转 PNG。
def validated(source):
    if isinstance(source, Path):
        with source.open("rb") as stream:
            data = stream.read(LIMIT + 1)
    elif isinstance(source, QImage):
        output = QBuffer()
        output.open(QIODevice.OpenModeFlag.WriteOnly)
        if not source.save(output, "PNG"):
            raise ValueError("image.encode")
        data = bytes(output.data())
    else:
        data = source
    if not data or len(data) > LIMIT:
        raise ValueError("image.length")
    if data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"BM", b"RIFF")):
        if data.startswith(b"RIFF") and data[8:12] != b"WEBP":
            raise ValueError("image.format")
    else:
        safe_svg(data)
    buffer = QBuffer()
    buffer.setData(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    if bytes(reader.format()) not in (b"png", b"jpeg", b"gif", b"webp", b"bmp", b"svg"):
        raise ValueError("image.format")
    size = reader.size()
    if size.width() * size.height() > 40_000_000 or reader.read().isNull():
        raise ValueError("image.decode")
    return data


# 导入服务在后台逐张复用插图的解码和安全校验，损坏或不支持的格式保留原引用。
def valid_image(data):
    try:
        validated(data)
        return True
    except (ValueError, ElementTree.ParseError, OverflowError):
        return False


# 由窗口在主线程持有，资源服务和作业 ID 按值交给工作线程。
class Images(QObject):
    # 同库工作区，负责提交作业和检查当前页。
    workspace: object

    # 绑定窗口，关窗自动停止结果投递。
    def __init__(self, workspace):
        super().__init__(workspace)
        self.workspace = workspace

    # 只有真实选择产生路径，取消不提交任务。
    def choose(self, tab):
        if not tab.view.isVisible():
            return
        path, _ = QFileDialog.getOpenFileName(tab.view, self.tr("插入本地图片"), "",
            self.tr("图片 (*.png *.jpg *.jpeg *.gif *.webp *.svg *.bmp)"))
        if path:
            self.insert(tab, Path(path))

    # 图片插入与普通编辑走同一序号通道。处理中关闭或切页时不改另一页的缓冲。
    def insert(self, tab, source):
        shelf = self.workspace.shelf
        if self.workspace.waiting or not tab.view.isVisible():
            return
        service, job = shelf.assets, tab.save.identity
        tab.save.images_used = True

        # 读取外部输入并在发布前完整解码，错误不传回路径。
        def stage():
            try:
                return service.stage(validated(source), job)
            except (ValueError, OSError, ElementTree.ParseError):
                return None

        # 编辑器只得到 UUID 地址，租约凭据始终留在桌面。
        def done(ref):
            if self.workspace.tabs.get(tab.item.uuid) is not tab:
                return
            if not ref:
                shelf.window.statusBar().showMessage(self.tr("图片无法解码、超出大小限制或包含不安全的 SVG 内容。"))
            elif tab.view.isVisible() and not self.workspace.waiting:
                tab.save.leases.add(ref.lease_id)
                tab.view.bridge.insert_image(ref.uri)
            else:
                shelf.window.statusBar().showMessage(self.tr("已离开原文档，未插入图片。"))

        shelf.submit(self.tr("插入图片"), stage, done, write=True,
                     failed=lambda _: shelf.window.statusBar().showMessage(self.tr("图片发布失败，请检查文件或磁盘空间。")))

    # 图片协议处理器不在 UI 线程打开文件，响应前复核请求是否仍存活。
    def load(self, tab, key, request):
        shelf = self.workspace.shelf
        service, job = shelf.assets, tab.save.identity

        # 已提交文件和当前作业保留项统一走核心，外来库中的图片仍须通过安全解码。
        def read():
            try:
                mime, data = service.read(key, job)
                return mime, validated(data)
            except (LibraryError, ValueError, ElementTree.ParseError):
                return None

        # 缺图保留原文和替代文字，拒绝通过任意路径查找同名文件。
        def done(result):
            if not isValid(request):
                return
            if not result:
                request.fail(request.Error.UrlNotFound)
                shelf.window.statusBar().showMessage(self.tr("图片缺失或校验失败，已保留原引用。"))
                return
            mime, data = result
            buffer = QBuffer(request)
            buffer.setData(data)
            buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            request.reply(mime.encode("ascii"), buffer)

        shelf.submit(self.tr("读取图片"), read, done, failed=lambda _: done(None))

    # 在同库队列中排在此前发布之后，关闭标签不影响其他作业的同一文件。
    def release(self, tab):
        shelf = self.workspace.shelf
        if tab.save and tab.save.images_used:
            service, job = shelf.assets, tab.save.identity
            shelf.submit(self.tr("释放图片"), lambda: service.release_job(job), lambda _: None)
