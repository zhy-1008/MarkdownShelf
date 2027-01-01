import json
from dataclasses import dataclass
from ..app.commands import COMMANDS
from ..i18n import web_language
from .segments import Segments
from .links import browser_url, document_key
from uuid import UUID

from PySide6.QtCore import QObject, Signal, Slot

from ..ui.theme import ThemeManager
from ..ui.theme.tokens import Snapshot, snapshot
from ..ui.theme.web_theme_adapter import WebThemeAdapter
from ..app.diagnostics import EventLogger, new_operation_id


# 单次载入、替换或刷新的一段正文上限，按 UTF-8 原文计。
MAX_BODY = 1_048_576
# 防止异常 JSON 在解析前消耗无界内存，给控制字符转义和信封留出空间。
MAX_MESSAGE = MAX_BODY * 6 + 1024
# Web 消息数字须在 JavaScript 安全整数范围内。
MAX_INT = 2**53 - 1


# 将 UTF-8 半开字节区间转换为 Qt 与 JS 的 UTF-16 区间，落在编码内部时拒绝。
def utf16_range(text: str, start: int, end: int) -> list[int]:
    data = text.encode("utf-8")
    if type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(data):
        raise ValueError("editor.invalid_range")
    return [len(data[:n].decode("utf-8").encode("utf-16-le")) // 2 for n in (start, end)]


# 按 LF 和 UTF-8 字节限制检查正文，拒绝不成对的代理项。
def _valid_body(text: object) -> bool:
    return isinstance(text, str) and "\r" not in text and len(text.encode("utf-8")) <= MAX_BODY


# 位置为空表示 IR 尚无精确映射。源码只接收两个有序、未切开代理对的 UTF-16 边界。
def _valid_position(text: str, position: object) -> bool:
    if position is None:
        return True
    if type(position) is not list or len(position) != 2 or any(type(n) is not int for n in position):
        return False
    raw = text.encode("utf-16-le")
    start, end = position
    if not 0 <= start <= end <= len(raw) // 2:
        return False
    for n in position:
        if n < len(raw) // 2 and 0xDC <= raw[n * 2 + 1] <= 0xDF:
            return False
    return True


# JSON 中出现重复字段时拒绝整条消息，避免解析器覆盖前一个值。
def _unique_fields(pairs: list) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("editor.duplicate_field")
    return result


# 源码位置按 Markdown 校验，IR 位置按独立的渲染文本坐标保存，由 DOM 复核上限。
def valid_view(value, text):
    if not isinstance(value, dict) or value.keys() != {"mode", "selection", "scroll"}:
        return False
    mode, selection, scroll = value["mode"], value["selection"], value["scroll"]
    if mode not in ("ir", "source") or type(scroll) is not int or not 0 <= scroll < 2**31:
        return False
    if mode == "source":
        return _valid_position(text, selection)
    return selection is None or (type(selection) is list and len(selection) == 2
                                 and all(type(n) is int for n in selection)
                                 and 0 <= selection[0] <= selection[1] < 2**31)


# 每个标题保存源码锚点，同名条目通过元组下标和偏移共同区分。
@dataclass(frozen=True)
class Heading:
    # 实际标题深度，取值 1 至 6。
    level: int
    # 仅供显示的纯文本，不用于查找或跳转。
    title: str
    # 标题所在行起点，单位为 UTF-16 代码单元。
    offset: int


# 先验证数量、文本、层级和每个行首锚点，任何异常都拒收整组。
def decode_headings(rows, text):
    if not isinstance(rows, list) or len(rows) > 4096:
        raise ValueError("outline.limit")
    data = text.encode("utf-16-le")
    result = []
    last = -1
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {"level", "title", "offset"}:
            raise ValueError("outline.fields")
        level, title, offset = row["level"], row["title"], row["offset"]
        if (type(level) is not int or not 1 <= level <= 6 or not isinstance(title, str)
                or not title.strip() or len(title) > 512 or len(title.encode()) > 2048
                or type(offset) is not int or not last < offset < len(data) // 2
                or (offset and data[2 * offset - 2:2 * offset] != b"\n\x00")):
            raise ValueError("outline.invalid")
        result.append(Heading(level, title, offset))
        last = offset
    return tuple(result)


# 单个页面在 Qt 主线程持有的会话。只暴露初始化参数和固定 JSON 事件入口，不写业务文件。
class EditorBridge(QObject):
    # 当前缓冲的字数、字符数和行数，尚未收到当前序号数据时为空。
    counts: tuple[int, int, int] | None = None
    # Web 编辑线程完成当前序号的统计，通知可见页刷新。
    counted = Signal()
    # 换行的格式工具栏占用高度，单位为逻辑像素。
    toolbar_height = 0
    # 工具栏实际高度变化时重新锚定查找栏。
    toolbar_resized = Signal()
    # 已校验的外链表单初值与源码编辑区间，均限当前序号。
    edit_external = Signal(str, str, list)
    # 只分发当前缓冲中实际存在的合法网页地址。
    web_requested = Signal(str)
    # 触发当前文档的标题选择器。
    choose_document = Signal()
    # 仅传递已确认的目标 UUID，不把原链接当成文件路径。
    document_requested = Signal(str)
    # 当前链接无效，工作区显示统一错误。
    invalid_link = Signal()
    # 图片按钮只提出意图，文件选择由 Qt 完成。
    choose_image = Signal()
    # 仅由当前编辑器请求打开窗口内的查找面板。
    open_find = Signal()
    # 视图加载或实际模式改变，滚动不触发。
    mode_changed = Signal()
    # 已核对请求号的当前序号、总数和无法映射提示。
    found = Signal(int, int, bool)
    # 本页单调请求号，独立于保存刷新。
    find_request = 0
    # 等待回复的请求号、模式和编辑序号。
    _finding = None
    # 正文确认后通知窗口刷新当前页签的脏标记。
    edited = Signal(int)
    # 刷新结果已与内存正文和序号比对，供工作区切换使用。
    confirmed = Signal(int)
    # 仅允许复制当前已确认缓冲内的纯文本，页面没有剪贴板读取权限。
    copy_requested = Signal(str)
    # 新标题集或当前阅读章节已确认。
    outline_changed = Signal()
    # 最近一次完整大纲的不可变快照。
    headings: tuple[Heading, ...] = ()
    # 最近一次完整大纲匹配的编辑序号。
    outline_seq = -1
    # 当前阅读线之前最近的标题序号，首节上方为空。
    current_heading: int | None = None
    # 标题数量超过本轮导航上限时提示。
    outline_truncated = False
    # 已校验的当前模式、滚动位置和可空的 UTF-16 选区。
    viewport: dict
    # 已载入可见编辑区后才允许工作区切换。
    loaded: bool
    # Python 下发的序列化命令，页面从不执行拼接的脚本字符串。
    command = Signal(str)
    # 当前文档、代次及协议版本，页面重建时须更换代次。
    _identity: dict
    # 页面初始化前一次性读取语言资源，Web 回调不再触发磁盘读取。
    _config: str
    # 仅在页面首次就绪后接受编辑。
    ready: bool
    # 分段时仅在完整正文的消费者读取后缓存，编辑使缓存失效。
    _markdown: str | None
    # 每页的原文片段，不分段时为空。
    segments: Segments | None
    # 已下发的段数，每次只允许确认最新段。
    delivered = 0
    # 所有分段都已由当前页面确认。
    assembled = False
    # 当前段号和总段数，用于加载期间的取消界面。
    progress = Signal(int, int)

    # 保存、草稿与全文校验取同一序号的原文，不让分段成为写入单位。
    @property
    def markdown(self):
        if self._markdown is None:
            self._markdown = "".join(self.segments.parts)
        return self._markdown
    # 已接收的连续编辑序号，初始化和切换不递增。
    edit_seq: int
    # 已由正式写入回执确认的最后序号，草稿和刷新均不改变此值。
    saved_seq: int
    # 最新的刷新请求号，早期回包不能覆盖它。
    _request: int
    # 当前等待确认的请求号和编辑序号。
    _pending: tuple[int, int] | None
    # 最近确认的刷新结果，包含请求号、序号和可空的 UTF-16 区间。
    flushed: tuple[int, int, list[int] | None] | None
    # 持有页面就绪前收到的最新值，延迟到首次载入后下发。
    _theme: Snapshot
    # 最新下发的主题版本号。
    _theme_generation: int
    # 页面已确认的主题版本号。
    theme_applied: int
    # 共享的脱敏日志接口，允许无日志启动。
    _logger: EventLogger | None
    # 仅关联此页面的诊断。
    _op_id: str
    # 关闭后的回包一律不再分发。
    _closed: bool

    # 每个页面只载入一次给定初始缓冲，身份、版本和长度无效时拒绝构造。
    def __init__(self, parent: QObject, doc_uuid: UUID, generation: int, markdown: str,
                 logger: EventLogger | None = None, themes: ThemeManager | None = None, *,
                 mode: str = "ir", selection=None, scroll: int = 0, managed=False, segments=None):
        super().__init__(parent)
        if (
            not isinstance(doc_uuid, UUID) or type(generation) is not int
            or not 1 <= generation <= MAX_INT or (segments is None and not _valid_body(markdown))
        ):
            raise ValueError("editor.invalid_load")
        self.viewport = dict(mode=mode, selection=selection, scroll=scroll)
        if not valid_view(self.viewport, markdown):
            raise ValueError("editor.invalid_view")
        self.loaded = False
        self._identity = {
            "protocol_version": 1, "doc_uuid": str(doc_uuid), "editor_generation": generation,
        }
        language = web_language()
        if managed:
            language["session"] = self.tr("本地文档")
        keys = {c.key: c.name for c in COMMANDS if c.scope == "web"}
        self._config = json.dumps({**self._identity, "language": language, "keys": keys})
        self.ready = self._closed = False
        self.segments, self._markdown = segments, markdown
        self.edit_seq = self.saved_seq = self._request = 0
        self._pending = self.flushed = None
        self._theme = themes.current if themes else snapshot("light", 1)
        if themes:
            themes.theme_changed.connect(self.apply_theme)
        self._theme_generation = self.theme_applied = 0
        self._logger = logger
        self._op_id = new_operation_id()

    # 由最近一次 Web 确认更新，回退源码时不沿用请求的 IR 模式。
    @property
    def mode(self):
        return self.viewport["mode"]

    # 未收到最新序号的正式提交回执时始终显示未保存。
    @property
    def dirty(self):
        return self.edit_seq > self.saved_seq

    # 只分发当前会话的固定身份和版本化本地语言资源。
    @Slot(result=str)
    def bootstrap(self) -> str:
        return "{}" if self._closed else self._config

    # 发送前先确认页面处于活动状态，不能因发送失败提前推进请求或主题版本。
    def _require_ready(self) -> None:
        if self._closed or not self.ready:
            raise RuntimeError("editor.not_ready")

    # 所有命令共享相同信封，调用方只能选择此类内提供的固定操作。
    def _send(self, kind: str, **payload) -> None:
        self.command.emit(json.dumps({
            **self._identity, "edit_seq": self.edit_seq, "kind": kind, **payload,
        }, ensure_ascii=False))

    # 请求页面核对当前缓冲，返回本次请求号，后一次调用取代上一次。
    def flush(self) -> int:
        self._require_ready()
        self._request += 1
        self._pending = (self._request, self.edit_seq)
        self.flushed = None
        self._send("flush", request_id=self._request)
        return self._request

    # 仅向当前缓冲发送精确序号和源码锚点，防抖中的旧列表不允许跳转。
    def goto_heading(self, index):
        if (self._closed or not self.loaded or self.edit_seq != self.outline_seq
                or type(index) is not int or not 0 <= index < len(self.headings)):
            return False
        self._send("goto_heading", heading_id=index, offset=self.headings[index].offset)
        return True

    # 沿用 Web 端已有的输入法与缓冲切换保护，模式只以 viewport 回复为准。
    def toggle_mode(self):
        if self.loaded and not self._closed:
            self._send("toggle_mode")

    # 表单确认后只替换捕获的同序号源码范围，晚到结果不能作用于新输入。
    def apply_external(self, seq, position, title, uri):
        if (self._closed or not self.loaded or self.edit_seq != seq or position is None
                or not _valid_position(self.markdown, position) or not _valid_body(title) or not title.strip()
                or len(title.encode("utf-16-le")) > 8192 or browser_url(uri) is None):
            return False
        self._send("apply_external", position=position, title=title, uri=uri)
        return True

    # 只允许绑定实际目标的非空显示文字，Web 端负责 Markdown 转义。
    def insert_document(self, key, title):
        uri = f"shelf://document/{key}"
        if (self._closed or not self.loaded or document_key(uri) != key or not _valid_body(title)
                or not title.strip() or len(title.encode("utf-16-le")) > 8192):
            return False
        self._send("insert_document", uri=uri, title=title)
        return True

    # 只允许核心返回的规范地址，路径、扩展参数和无效 UUID 均拒绝。
    def insert_image(self, uri):
        try:
            key = UUID(uri.removeprefix("shelf-asset://"))
        except (ValueError, AttributeError):
            return False
        if not key.int or uri != "shelf-asset://" + str(key) or self._closed or not self.loaded:
            return False
        self._send("insert_image", uri=uri)
        return True

    # 仅发送受限字面量和固定动作，输入长度按 UTF-16 校验。
    def find(self, text, match_case=False, whole_word=False, action="query"):
        if (self._closed or not self.loaded or not _valid_body(text) or len(text.encode("utf-16-le")) > 1024
                or type(match_case) is not bool or type(whole_word) is not bool
                or action not in ("query", "next", "previous", "clear")):
            return False
        self.find_request += 1
        self._finding = self.find_request, self.mode, self.edit_seq
        self._send("find", request_id=self.find_request, mode=self.mode, text=text,
                   match_case=match_case, whole_word=whole_word, action=action)
        return True

    # 精确选中源码中的字节区间，实际选区由下一次刷新确认。
    def select_source(self, start: int, end: int) -> None:
        self._require_ready()
        self._send("select_source", position=utf16_range(self.markdown, start, end))

    # 按当前页面单调递增的版本下发白名单主题，未知名称不改变状态。
    def set_theme(self, name: str) -> None:
        self._require_ready()
        self.apply_theme(snapshot(name, self._theme_generation + 1))

    # 仅在已加载的页面下发最新版本，关闭后忽略全局通知。
    def apply_theme(self, theme: Snapshot) -> None:
        if self._closed or theme.generation < self._theme.generation:
            return
        self._theme = theme
        if self.ready and theme.generation > self._theme_generation:
            self._theme_generation = theme.generation
            self._send("set_theme", theme=WebThemeAdapter.payload(theme))

    # 先限制原始消息再校验字段。拒绝时不回显载荷，不改变原有正文和序号。
    @Slot(str, result=bool)
    def post(self, raw: str) -> bool:
        if self._closed or not isinstance(raw, str) or len(raw) > MAX_MESSAGE:
            return False
        try:
            if len(raw.encode("utf-8")) > MAX_MESSAGE:
                return False
            message = json.loads(raw, object_pairs_hook=_unique_fields)
            return type(message) is dict and self._accept(message)
        except (ValueError, TypeError, KeyError, RecursionError):
            return False

    # 按应答推进一段。网页只能确认顺序编号，不能按任意参数读取文件。
    def _deliver(self):
        parts = self.segments.parts
        if self.delivered == len(parts):
            self.assembled = True
            self._send("assemble", viewport=self.viewport, protected=self.segments.protected)
        else:
            index = self.delivered
            self.delivered += 1
            self._send("segment", index=index, markdown=parts[index])

    # 逐种检查事件的准确键集合、序号及关联请求。拒绝未知操作与过期回包。
    def _accept(self, event: dict) -> bool:
        for key, expected in self._identity.items():
            value = event.pop(key)
            if type(value) is not type(expected) or value != expected:
                return False
        kind = event.pop("kind")
        seq = event.pop("edit_seq")
        expected_seq = self.edit_seq + 1 if kind == "changed" else self.edit_seq
        if type(seq) is not int or seq > MAX_INT or seq != expected_seq:
            return False
        if kind == "ready" and not event and not self.ready:
            self.ready = True
            # 阅读位置是排版后的像素值，必须先下发实际字号、行高再进行首次布局。
            self.apply_theme(self._theme)
            if self.segments:
                self._deliver()
            else:
                self._send("load", markdown=self.markdown, viewport=self.viewport)
            return True
        if not self.ready:
            return False
        if self.segments and not self.assembled:
            if (kind != "received" or event.keys() != {"index"} or type(event["index"]) is not int
                    or event["index"] != self.delivered - 1):
                return False
            self.progress.emit(self.delivered, len(self.segments.parts))
            if not self._closed:
                self._deliver()
            return True
        if kind == "theme_applied" and event.keys() == {"generation"}:
            generation = event["generation"]
            if type(generation) is int and self.theme_applied < generation == self._theme_generation:
                self.theme_applied = generation
                return True
        if kind == "viewport" and valid_view(event, self.markdown):
            changed = not self.loaded or event["mode"] != self.mode
            self.viewport = event
            self.loaded = True
            if changed:
                self._finding = None
                self.mode_changed.emit()
            return True
        if kind == "statistics" and event.keys() == {"words", "characters", "lines"} and self.loaded:
            words, characters, lines = (event[k] for k in ("words", "characters", "lines"))
            if (not all(type(v) is int for v in (words, characters, lines)) or not 0 <= words <= characters
                    or characters != len(self.markdown) or lines != 1 + self.markdown.count("\n")):
                return False
            self.counts = (words, characters, lines)
            self.counted.emit()
            return True
        if kind == "toolbar_height" and event.keys() == {"height"} and self.loaded:
            height = event["height"]
            if type(height) is not int or not 0 < height <= 1024:
                return False
            self.toolbar_height = height
            self.toolbar_resized.emit()
            return True
        if kind == "edit_external" and event.keys() == {"title", "uri", "position"} and self.loaded:
            title, uri, position = event["title"], event["uri"], event["position"]
            if (position is None or not _valid_position(self.markdown, position)
                    or not _valid_body(title) or len(title.encode("utf-16-le")) > 8192
                    or not isinstance(uri, str) or (uri and (browser_url(uri) is None or uri not in self.markdown))):
                return False
            self.edit_external.emit(title, uri, position)
            return True
        if kind == "choose_document" and not event and self.loaded:
            self.choose_document.emit()
            return True
        if kind == "link_clicked" and event.keys() == {"uri"} and self.loaded:
            uri = event["uri"]
            if not isinstance(uri, str) or not uri or len(uri) > 2048 or uri not in self.markdown:
                return False
            target = document_key(uri)
            if target:
                self.document_requested.emit(target)
                return True
            if browser_url(uri) is not None:
                self.web_requested.emit(uri)
                return True
            self.invalid_link.emit()
            return False
        if kind == "choose_image" and not event and self.loaded:
            self.choose_image.emit()
            return True
        if kind == "open_find" and not event and self.loaded:
            self.open_find.emit()
            return True
        if kind == "find_result" and event.keys() == {"request_id", "mode", "current", "total", "omitted"}:
            request, mode, current, total = (event[k] for k in ("request_id", "mode", "current", "total"))
            if (type(request) is not int or self._finding != (request, mode, seq) or mode != self.mode
                    or type(current) is not int or type(total) is not int or type(event["omitted"]) is not bool
                    or not 0 <= current <= total <= max(MAX_BODY, len(self.markdown)) * 2 or bool(current) != bool(total)):
                return False
            self._finding = None
            self.found.emit(current, total, event["omitted"])
            return True
        if kind == "outline_sync" and event.keys() == {"mode", "headings", "current_heading_id", "truncated"}:
            if not self.loaded or event["mode"] != self.mode or type(event["truncated"]) is not bool:
                return False
            rows, current = event["headings"], event["current_heading_id"]
            if rows is None and (seq != self.outline_seq or event["truncated"] != self.outline_truncated):
                return False
            headings = self.headings if rows is None else decode_headings(rows, self.markdown)
            if current is not None and (type(current) is not int or not 0 <= current < len(headings)):
                return False
            if event["truncated"] and len(headings) != 4096:
                return False
            self.headings, self.current_heading = headings, current
            self.outline_seq, self.outline_truncated = seq, event["truncated"]
            self.outline_changed.emit()
            return True
        if kind == "copy_code" and event.keys() == {"text"}:
            text = event["text"]
            if not self.loaded or not text or not _valid_body(text) or text not in self.markdown:
                return False
            self.copy_requested.emit(text)
            return True
        if kind == "diagnostic" and event.keys() == {"code"}:
            if event["code"] not in ("EditorReady", "EditorLoadFailed", "BridgeRejected"):
                return False
            if self._logger:
                self._logger.record_js(event, op_id=self._op_id)
            return True
        if kind == "flush_result":
            request = event.pop("request_id")
            if type(request) is not int or self._pending != (request, seq):
                return False
        elif kind != "changed":
            return False
        if self.segments:
            index = event.pop("index")
            if type(index) is not int or not 0 <= index < len(self.segments.parts):
                return False
            previous = self.segments.parts[index]
        else:
            previous = self.markdown
        if event.keys() != {"markdown", "position"}:
            return False
        text, position = event["markdown"], event["position"]
        if not _valid_body(text) or not _valid_position(text, position):
            return False
        if kind == "changed":
            if text == previous:
                return False
            if self.segments:
                self.segments.parts[index] = text
                self._markdown = None
            else:
                self._markdown = text
            self.edit_seq = seq
            self.counts = None
            self.flushed = None
        elif text == previous:
            if self.segments and position:
                offset = self.segments.offset(index)
                position = [offset + n for n in position]
            self.flushed = (request, seq, position)
        else:
            return False
        self._pending = None
        if kind == "changed":
            self.edited.emit(seq)
        else:
            self.confirmed.emit(request)
        return True

    # 停止接受旧页面事件，尤其是已在 WebChannel 中排队的刷新结果。
    def close(self) -> None:
        self._closed = True
        self._pending = None
