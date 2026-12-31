from uuid import UUID, uuid4

from PySide6.QtCore import Qt
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QWidget

from ..app.diagnostics import EventLogger
from ..i18n import LOCALE
from ..ui.theme import ThemeManager
from .bridge import EditorBridge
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
                 themes: ThemeManager | None = None, mode: str = "ir", selection=None, scroll: int = 0, managed=False):
        super().__init__(parent)
        files = resources()
        self.profile = QWebEngineProfile()
        page = EditorPage(self.profile, self)
        self.profile.setParent(self)
        self.profile.setHttpAcceptLanguage(LOCALE.replace("_", "-"))
        self._filter = RequestFilter(files, self.profile)
        self.profile.setUrlRequestInterceptor(self._filter)
        self._handler = LocalFiles(files, self.profile)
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
        self.setAcceptDrops(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        channel = QWebChannel(page)
        self.bridge = EditorBridge(channel, doc_uuid or uuid4(), generation, markdown, logger, themes,
                                   mode=mode, selection=selection, scroll=scroll, managed=managed)
        self.bridge.copy_requested.connect(self._copy)
        channel.registerObject("editor", self.bridge)
        page.setWebChannel(channel)
        self.setPage(page)
        self.load(ENTRY)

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
