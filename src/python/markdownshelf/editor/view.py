from pathlib import Path
from time import monotonic
from uuid import UUID, uuid4

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QWidget

from ..app.diagnostics import EventLogger
from ..i18n import LOCALE
from ..ui.theme import ThemeManager
from .bridge import EditorBridge
from .links import browser_url
from .resources import ENTRY, GIF, SVG, LocalFiles, RequestFilter, resources


# 固定的本地样例只引用随附的两幅图片。
SAMPLE = (
    "# 离线编辑体验\n\n在这里试写 **中文** 和 Markdown。📚\n\n"
    f"![山景]({SVG}) ![动画]({GIF})\n\n"
    "切换到源码模式，可以查看这两幅本地图片的引用。\n"
)


# 主线程上的单页导航边界，由编辑器视图先于 profile 销毁。
class EditorPage(QWebEnginePage):
    # 仅允许首次加载受控主页，拒绝重载、子框架及所有外部导航。
    def acceptNavigationRequest(self, url, kind, is_main_frame):
        return is_main_frame and url.toString() == ENTRY and self.url().isEmpty()

    # 禁止脚本和链接创建其它窗口。
    def createWindow(self, kind):
        return None

    # 即使出现文件输入框也不向页面提供本地文件。
    def chooseFiles(self, mode, old_files, accepted_types):
        return []

    # 不让可能包含正文或 URI 的浏览器控制台文本进入进程日志。
    def javaScriptConsoleMessage(self, level, message, line, source):
        pass


# 窗口拥有的双模式编辑器，只能在主线程创建。每个实例使用独立的非持久 profile。
class EditorView(QWebEngineView):
    # 真实鼠标释放后的一次性外链授权，超过一秒失效。
    _click_until = 0.0
    # 本地文件、原始图片字节或位图副本，禁止将路径暴露给网页。
    image_input = Signal(object)
    # 只读本地资源和权限策略的所有者，须活过页面。
    profile: QWebEngineProfile
    # profile 借用拦截器，Python 持有强引用以保持虚函数可调用。
    _filter: RequestFilter
    # 两种协议共用的响应处理器。
    _handler: LocalFiles
    # 由页面持有的桥接对象，供控制器查询最近已确认的缓冲。
    bridge: EditorBridge

    # 在导航之前装好协议、拦截器和固定信道。校验失败不加载页面。
    def __init__(self, parent: QWidget, markdown: str = SAMPLE, *, doc_uuid: UUID | None = None,
                 generation: int = 1, logger: EventLogger | None = None,
                 themes: ThemeManager | None = None, mode: str = "ir", selection=None, scroll: int = 0,
                 managed=False, segments=None):
        super().__init__(parent)
        files = resources()
        self.profile = QWebEngineProfile()
        page = EditorPage(self.profile, self)
        self.profile.setParent(self)
        self.profile.setHttpAcceptLanguage(LOCALE.replace("_", "-"))
        self._filter = RequestFilter(files, self.profile)
        self.profile.setUrlRequestInterceptor(self._filter)
        self._handler = LocalFiles(files, self.profile)
        self._handler.managed = managed
        for name in (b"shelf-app", b"shelf-asset"):
            self.profile.installUrlSchemeHandler(name, self._handler)
        self.profile.downloadRequested.connect(self._deny_download)
        page.permissionRequested.connect(self._deny_permission)
        settings = page.settings()
        flags = QWebEngineSettings.WebAttribute
        # Vditor 初始化会探测 localStorage，保留内存实现，关闭组件自身的正文缓存。
        settings.setAttribute(flags.LocalStorageEnabled, True)
        for flag in (
            flags.LocalContentCanAccessFileUrls,
            flags.LocalContentCanAccessRemoteUrls, flags.JavascriptCanOpenWindows,
            flags.JavascriptCanAccessClipboard, flags.JavascriptCanPaste, flags.PluginsEnabled,
            flags.DnsPrefetchEnabled, flags.HyperlinkAuditingEnabled, flags.NavigateOnDropEnabled,
            flags.AutoLoadIconsForPage, flags.ErrorPageEnabled, flags.PdfViewerEnabled,
        ):
            settings.setAttribute(flag, False)
        settings.setUnknownUrlSchemePolicy(QWebEngineSettings.UnknownUrlSchemePolicy.DisallowUnknownUrlSchemes)
        self.setAcceptDrops(managed)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        channel = QWebChannel(page)
        self.bridge = EditorBridge(channel, doc_uuid or uuid4(), generation, markdown, logger, themes,
                                   mode=mode, selection=selection, scroll=scroll, managed=managed, segments=segments)
        self.bridge.copy_requested.connect(self._copy)
        channel.registerObject("editor", self.bridge)
        page.setWebChannel(channel)
        self.setPage(page)
        if managed:
            self.bridge.mode_changed.connect(self._install_input)
            self.bridge.web_requested.connect(self._open_web)
        self.load(ENTRY)

    # WebEngine 的真实键盘目标是渲染代理，重建后重新关联。
    def _install_input(self):
        if self.focusProxy():
            self.focusProxy().installEventFilter(self)

    # 从 Qt 拷贝输入，文件限本机单项，保留可用的编码原文。
    @staticmethod
    def image_source(mime):
        if mime and mime.hasUrls():
            urls = mime.urls()
            if len(urls) == 1 and urls[0].isLocalFile() and not urls[0].host():
                return Path(urls[0].toLocalFile())
        if mime:
            for kind in ("image/gif", "image/webp", "image/svg+xml", "image/png", "image/jpeg", "image/bmp"):
                if mime.hasFormat(kind):
                    return bytes(mime.data(kind))
            if mime.hasImage():
                return mime.imageData().copy()
        return None

    # 网页无法自行导航。仅当前编辑器的一次真实点击能把 HTTP(S) 转交系统。
    def _open_web(self, uri):
        deadline, self._click_until = self._click_until, 0.0
        url = browser_url(uri)
        if url is None or not self.isVisible() or monotonic() > deadline:
            return
        if not QDesktopServices.openUrl(url):
            self.window().statusBar().showMessage(self.tr("无法打开系统浏览器，请检查默认浏览器设置。"))

    # 记录主按钮释放，截获粘贴图片，普通键盘事件继续交给当前控件处理。
    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            self._click_until = monotonic() + 1
        if event.type() == QEvent.Type.KeyPress and event.matches(QKeySequence.StandardKey.Paste):
            source = self.image_source(QApplication.clipboard().mimeData())
            if source is not None:
                self.image_input.emit(source)
                return True
        return super().eventFilter(watched, event)

    # 仅接受能在本地解析的输入，并阻止 Chromium 导航。
    def dragEnterEvent(self, event):
        if self._handler.managed and self.image_source(event.mimeData()) is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    # 拖动中的重复事件不再解码或复制位图。
    def dragMoveEvent(self, event):
        event.acceptProposedAction()

    # 文件数据交给后台读取，网页只在发布成功后收到地址。
    def dropEvent(self, event):
        source = self.image_source(event.mimeData())
        if self._handler.managed and source is not None:
            self.image_input.emit(source)
            event.acceptProposedAction()
        else:
            event.ignore()

    # 后台标签页不改写剪贴板；只接收本页已校验的代码纯文本。
    def _copy(self, text):
        if self.isVisible() and self.isActiveWindow():
            QApplication.clipboard().setText(text)

    # 统一拒绝下载，即使请求使用本地协议。
    @staticmethod
    def _deny_download(download):
        download.cancel()

    # 页面无需相机、定位等系统权限。
    @staticmethod
    def _deny_permission(permission):
        permission.deny()

    # 主窗口关闭时使仍在投递中的消息失效。
    def shutdown(self) -> None:
        self.bridge.close()
        self.stop()
        self.page().setWebChannel(None)
