from PySide6.QtCore import QLocale, QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPen, QTextCharFormat, QTextLayout
from PySide6.QtWidgets import QComboBox, QListView, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget

from ...editor.bridge import utf16_range
from ..components.base import Button, bar, label, menu
from ..components.books import cover
from ..components.documents import cover_key, text
from ..theme.tokens import METRICS as M
from .welcome import local_time


# 裁掉窗口之外的字节范围，以 Qt 的 UTF-16 单位返回局部高亮，禁止解释用户 HTML。
def spans(value, matches, base=0, source=None):
    limit = len(value.encode())
    for hit in matches:
        if hit.unit != "utf8_bytes" or hit.source != source:
            continue
        start, end = max(0, hit.start - base), min(limit, hit.end - base)
        if start < end:
            yield utf16_range(value, start, end)


# 每行保留所有命中来源，未命中正文时仅显示纯文本摘录。
def lines(hit):
    fields = hit.matches
    result = [(key, getattr(hit, key), list(spans(getattr(hit, key), fields.get(key, ()))))
              for key in ("title", "category_path", "tag_names")]
    for source, (base, value) in hit.excerpts.items():
        raw = value.encode()
        first = next(m for m in fields["body"] if m.source == source)
        left = raw.rfind(b"\n", 0, first.start - base) + 1
        right = raw.find(b"\n", first.end - base)
        value = raw[left:right if right >= 0 else None].decode()
        result.append((source, value, list(spans(value, fields["body"], base + left, source))))
    if not hit.excerpts:
        result.append(("summary", hit.summary, []))
    return result


# 主线程按可见行绘制命中，用文本布局给真实字符着色，不加载富文本外部资源。
class ResultDelegate(QStyledItemDelegate):
    # 统一主题来源，布局时不保留画笔。
    themes: object
    # 三类正文命中的简体中文名称。
    sources: dict

    # 父视图拥有委托，主题切换时重绘可见行。
    def __init__(self, view, themes):
        super().__init__(view)
        self.themes = themes
        self.sources = {"body_text": self.tr("正文"), "inline_code": self.tr("行内代码"),
                        "code_block": self.tr("代码块")}
        themes.theme_changed.connect(lambda _: view.viewport().update())

    # 额外来源每个增加一行。
    def sizeHint(self, option, index):
        hit = index.data(Qt.ItemDataRole.UserRole)
        return QSize(M["cardWidth"], M["bookHeight"] + max(0, len(hit.excerpts) - 1) * M["control"])

    # 换行和制表符等长转为空格，窄视口优先露出第一个命中。
    def segment(self, p, rect, value, marks, t, title=False):
        if not value or rect.width() < M["sm"]:
            return
        font = QFont([t["font"], t["chinese"]])
        font.setPixelSize(t["body"] if title else t["nav"])
        font.setBold(title)
        layout = QTextLayout(value.replace("\n", " ").replace("\t", " "), font)
        ranges = []
        for start, end in marks:
            mark = QTextLayout.FormatRange()
            mark.start, mark.length = start, end - start
            mark.format = QTextCharFormat()
            mark.format.setBackground(QColor(t["match"]))
            mark.format.setForeground(QColor(t["text"]))
            ranges.append(mark)
        layout.setFormats(ranges)
        layout.beginLayout()
        line = layout.createLine()
        line.setLineWidth(1_000_000)
        layout.endLayout()
        shift = max(0, line.cursorToX(marks[0][0])[0] - rect.width() / 3) if marks else 0
        p.save()
        p.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        p.setPen(QColor(t["text" if title else "muted"]))
        layout.draw(p, QPointF(rect.left() - shift, rect.center().y() - line.height() / 2))
        p.restore()

    # 标题、祖先路径、标签和正文按各自区间显示，相关度仅格式化展示。
    def paint(self, p, option, index):
        hit = index.data(Qt.ItemDataRole.UserRole)
        rows = lines(hit)
        t, rect = self.themes.current.tokens, option.rect
        p.save()
        p.translate(rect.topLeft())
        w, h, gap, pad = rect.width(), rect.height(), t["gap"], t["section"]
        p.setClipRect(QRect(0, 0, w, h))
        flags = QStyle.StateFlag
        if option.state & (flags.State_Selected | flags.State_MouseOver):
            p.fillRect(0, 0, w, h, QColor(t["selected" if option.state & flags.State_Selected else "hover"]))
        if option.state & flags.State_HasFocus:
            p.setPen(QPen(QColor(t["focus"]), t["ring"]))
            p.drawRect(1, 1, w - 2, h - 2)
        p.setPen(QColor(t["line"]))
        p.drawLine(0, h - 1, w, h - 1)
        book = t["bookWidth"] * 3 // 4
        p.setRenderHint(p.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(gap, pad, book, book * t["bookHeight"] // t["bookWidth"], cover(*cover_key(hit)))
        x, step = book + gap + pad, t["control"]
        margin = t["bookHeight"]
        space = w - x - margin - pad
        self.segment(p, QRect(x, pad, space, step), *rows[0][1:], t, True)
        if hit.relevance_score is not None:
            number = QLocale("zh_CN").toString(hit.relevance_score, "g", 6)
            text(p, QRect(w - margin, pad, margin - gap, step), self.tr("相关度  {}").format(number),
                 t["link"], t["small"], right=True)
        y = pad + step
        font = QFont([t["font"], t["chinese"]])
        font.setPixelSize(t["nav"])
        metrics = QFontMetrics(font)
        path = min(space // 2, metrics.horizontalAdvance(hit.category_path) + gap) if hit.tag_names else space
        self.segment(p, QRect(x, y, path, step), *rows[1][1:], t)
        if hit.tag_names:
            tag_width = min(space - path - gap, metrics.horizontalAdvance(hit.tag_names) + pad)
            box = QRect(x + path + gap, y + t["xs"], tag_width, step - t["sm"])
            p.fillRect(box, QColor(t["chip"]))
            self.segment(p, box.adjusted(t["sm"], 0, 0, 0), *rows[2][1:], t)
        text(p, QRect(w - margin, y, margin - gap, step), local_time(hit.modified_at),
             t["muted"], t["small"], right=True)
        for source, value, marks in rows[3:]:
            y += step
            left = x
            if source in self.sources:
                box = QRect(x, y + t["xs"], book, step - t["sm"])
                p.fillRect(box, QColor(t["selected"]))
                text(p, box.adjusted(t["sm"], 0, 0, 0), self.sources[source], t["link"], t["small"])
                left += book + gap
            self.segment(p, QRect(left, y, w - left - gap, step), value or self.tr("暂无正文"), marks, t)
        p.restore()


# 搜索控件属于当前窗口，筛选和排序与分类书架相互独立。
class SearchPage(QWidget):
    # 分类范围选择框。
    category: QComboBox
    # 标签复选菜单。
    tags: Button
    # 命中排序。
    order: QComboBox
    # 返回来源书架。
    clear: Button
    # 查询状态与可用数量。
    notice: object
    # 仅显示当前查询的数据模型。
    results: QListView
    # 继续加载下一页。
    more: Button
    # 勾选变化立即提交。
    changed = Signal()

    # 搜索框位于共享顶栏，其余控件排列沿用天蓝书架第 3 页。
    def __init__(self, model, themes):
        super().__init__()
        main = QVBoxLayout(self)
        main.setContentsMargins(*([M["section"]] * 4))
        head = bar(self.tr("搜索操作"))
        head.layout().addWidget(label(self.tr("全局搜索"), "heading"))
        head.layout().addStretch()
        self.clear = Button(self.tr("清空搜索"), "normal", "close")
        head.layout().addWidget(self.clear)
        main.addWidget(head)
        line = bar(self.tr("搜索筛选"))
        self.category, self.order = QComboBox(), QComboBox()
        for box in (self.category, self.order):
            box.setMinimumSize(M["bookHeight"], M["control"])
        self.category.setAccessibleName(self.tr("分类筛选"))
        self.category.setMaximumWidth(M["cardWidth"])
        self.tags = Button(self.tr("全部标签"), "normal", "tag")
        self.tags.setMenu(menu(self.tags, self.tr("标签筛选")))
        self.order.setAccessibleName(self.tr("搜索排序"))
        for key, title in ((None, self.tr("默认排序")), (("modified_at", "desc"), self.tr("最近修改")),
                           (("created_at", "desc"), self.tr("创建时间")), (("title", "asc"), self.tr("标题"))):
            self.order.addItem(title, key)
        for box in (self.category, self.order):
            box.currentIndexChanged.connect(self.changed)
        line.layout().addWidget(self.category)
        line.layout().addWidget(self.tags)
        line.layout().addStretch()
        line.layout().addWidget(self.order)
        main.addWidget(line)
        self.results = QListView()
        self.results.setAccessibleName(self.tr("搜索结果"))
        self.results.setModel(model)
        self.results.setItemDelegate(ResultDelegate(self.results, themes))
        self.results.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        main.addWidget(self.results, 1)
        footer = bar(self.tr("查询状态"))
        self.notice = label("", "muted")
        footer.layout().addWidget(self.notice, 1)
        self.more = Button(self.tr("加载更多"), "flat", "down")
        self.more.hide()
        footer.layout().addWidget(self.more)
        main.addWidget(footer)

    # 返回已勾选的唯一 UUID，不把名称带入业务过滤。
    def keys(self):
        return [a.data() for a in self.tags.menu().actions() if a.isChecked()]
