from uuid import UUID

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QListView, QStyle, QStyledItemDelegate

from ..theme.tokens import COVERS, METRICS as M
from .base import icon
from .tag_picker import TagLink
from .books import cover
from ..pages.welcome import local_time


# UUID 确定纸张和线条，标题与分类单独参与前景绘制，移动不换纸色。
def cover_key(item):
    sign = ("‹/›", "≡", "◎", "›_", "◇", "⑂")[UUID(item.category.uuid).int % 6] if item.category else "▤"
    return UUID(item.uuid).int % len(COVERS), item.title.strip()[:1].upper()[:1], sign


# 列表表头和行共享列边界，时间靠右对齐。
def columns(width: int) -> tuple[int, int, int, int]:
    return M["gutter"] + M["pad"], int(width * 0.35), int(width * 0.55), width - M["bookWidth"]


# 在指定逻辑矩形绘制单行纯文本，按真实字体宽度省略过长内容。
def text(p, rect, value, color, size, bold=False, right=False):
    if rect.width() < M["sm"]:
        return
    font = QFont([M["font"], M["chinese"]])
    font.setPixelSize(size)
    font.setBold(bold)
    p.setFont(font)
    p.setPen(QColor(color))
    align = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
    p.drawText(rect, align | Qt.AlignmentFlag.AlignVCenter,
               QFontMetrics(font).elidedText(value, Qt.TextElideMode.ElideRight, rect.width()))


# 无控件逐行绘制的书架委托。主线程借用视图的当前主题与尺寸。
class DocumentDelegate(QStyledItemDelegate):
    # 统一提供布局尺寸，滚动时无需逐篇测量。
    def sizeHint(self, option, index):
        return self.parent().cell()

    # 先画选择、焦点与分隔，再在单元格内裁剪，避免窄窗口串列。
    def paint(self, p, option, index):
        view = self.parent()
        item = index.data(Qt.ItemDataRole.UserRole)
        t = view.themes.current.tokens
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(option.rect.topLeft())
        rect = QRect(0, 0, option.rect.width(), option.rect.height())
        p.setClipRect(rect)
        state = QStyle.StateFlag
        selected = bool(option.state & state.State_Selected)
        if selected or option.state & state.State_MouseOver:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t["selected" if selected else "hover"]))
            p.drawRoundedRect(rect.adjusted(1, 2, -1, -2), t["radius"], t["radius"])
        if option.state & state.State_HasFocus or (view.multi and selected):
            p.setPen(QPen(QColor(t["focus"]), t["ring"]))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(2, 2, -2, -2), t["radius"], t["radius"])
        p.setPen(QColor(t["line"]))
        p.drawLine(0, rect.bottom(), rect.right(), rect.bottom())
        category = item.category.name if item.category else self.tr("未分类")
        if view.grid:
            self._card(p, item, t, rect.width(), category)
        else:
            self._row(p, item, t, rect.width(), category, selected)
        if view.multi:
            size = t["lineHeight"]
            check = QRect(t["xs"], t["xs"] if view.grid else (rect.height() - size) // 2, size, size)
            p.setPen(QPen(QColor(t["focus"] if selected else t["muted"]), t["border"]))
            p.setBrush(QColor(t["selected"] if selected else t["background"]))
            p.drawRoundedRect(check, t["xs"], t["xs"])
            if selected:
                p.drawText(check, Qt.AlignmentFlag.AlignCenter, "✓")
        p.restore()

    # 封面右侧显示标题、两行摘要、标签和分类时间；空正文使用中文空态。
    def _card(self, p, item, t, width, category):
        gap, pad, line = t["gap"], t["pad"], t["lineHeight"]
        book = min(t["bookWidth"], width // 3)
        height = int(book * t["bookHeight"] / t["bookWidth"])
        x, y = book + gap + pad, (t["cardHeight"] - height) // 2
        w = width - x - pad
        shadow = QColor(t["shadow"])
        shadow.setAlpha(42)
        p.fillRect(gap - 2, y + t["xs"], book + 3, height, shadow)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(gap, y, book, height, cover(*cover_key(item)))
        top = (t["cardHeight"] - t["bookHeight"]) // 2
        text(p, QRect(x, top, w - (line if item.favorite else 0), line), item.title, t["text"], t["body"], True)
        if item.favorite:
            text(p, QRect(x + w - line, top, line, line), "★", t["star"], t["body"], right=True)
        summary = " ".join(item.summary.split()) or self.tr("暂无正文")
        font = QFont([t["font"], t["chinese"]])
        font.setPixelSize(t["nav"])
        metrics = QFontMetrics(font)
        split = 0
        while split < len(summary) and metrics.horizontalAdvance(summary[:split + 1]) <= w:
            split += 1
        for offset, segment in enumerate((summary[:split], summary[split:])):
            text(p, QRect(x, top + line + gap + offset * line, w, line), segment, t["muted"], t["nav"])
        bottom = top + t["bookHeight"] - line
        icon("folder", t["muted"]).paint(p, QRect(x, bottom + t["xs"], pad, pad))
        text(p, QRect(x + line, bottom, w - t["bookWidth"], line), category, t["muted"], t["small"])
        text(p, QRect(x, bottom, w, line), local_time(item.modified_at), t["muted"], t["small"], right=True)

    # 列表显示同一摘要中的图标、标题、分类、标签和最近修改时间。
    def _row(self, p, item, t, width, category, selected):
        a, b, c, d = columns(width)
        height, pad = t["row"], t["pad"]
        color = COVERS[cover_key(item)[0]][0] if self.parent().themes.current.theme_id == "light" else t["link"]
        if not self.parent().multi:
            icon("document", color).paint(p, QRect(pad, (height - t["icon"]) // 2, t["icon"], t["icon"]))
        text(p, QRect(a, 0, b - a - pad * 2, height), item.title, t["text"], t["nav"], selected)
        if item.favorite:
            text(p, QRect(b - pad * 2, 0, pad * 2, height), "★", t["star"], t["body"])
        text(p, QRect(b, 0, c - b - pad, height), category, t["muted"], t["nav"])
        text(p, QRect(d, 0, width - d - pad, height), local_time(item.modified_at), t["muted"],
             t["small"], right=True)


# 一个 QListView 保留两种布局下相同的模型、选择和滚动锚点。
class Documents(QListView):
    # 只有明确双击或回车才发出打开意图。
    opened = Signal(str)
    # 标签导航不改变当前书架选择。
    tag_activated = Signal(str)
    # 只为可见行保存可聚焦控件，按文档和标签身份复用。
    links: dict
    # 显式多选模式使普通单击也能反选。
    multi: bool
    # 连选起点随模型重置和 Esc 清除。
    anchor: int | None
    # 选择筛选范围内尚未装入的文档。
    all_requested = Signal()
    # 退出批量命令栏。
    cleared = Signal()
    # 当前是否按多列排列。
    grid: bool
    # 仅在绘制时读取最新主题。
    themes: object

    # 固定自上而下的行顺序，自动根据可用宽度计算列数。
    def __init__(self, model, themes):
        super().__init__()
        self.themes, self.grid = themes, True
        self.setAccessibleName(self.tr("书架"))
        self.links = {}
        self.multi, self.anchor = False, None
        self.setSelectionMode(QListView.SelectionMode.ExtendedSelection)
        model.modelReset.connect(self.reset_selection)
        self.setModel(model)
        self.setItemDelegate(DocumentDelegate(self))
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.doubleClicked.connect(lambda index: self.opened.emit(index.data(Qt.ItemDataRole.UserRole).uuid))
        themes.theme_changed.connect(self._repaint)

    # 叠加独立按钮，只遍历可见的卡片，长列表滚动时回收离屏控件。
    def paintEvent(self, event):
        super().paintEvent(event)
        area = self.viewport().rect()
        row = max(0, self.indexAt(area.topLeft()).row())
        visible = {}
        while row < self.model().rowCount():
            index = self.model().index(row)
            rect = self.visualRect(index)
            if rect.top() > area.bottom() or not rect.isValid():
                break
            item = index.data(Qt.ItemDataRole.UserRole)
            width = rect.width()
            if self.grid:
                x = min(M["bookWidth"], width // 3) + M["gap"] + M["pad"]
                y = (M["cardHeight"] - M["bookHeight"]) // 2 + 4 * M["lineHeight"]
                end = width - M["pad"]
            else:
                x, end = columns(width)[2:]
                y = (M["row"] - M["lineHeight"]) // 2
            for tag in item.tags:
                if end - x < M["control"]:
                    break
                key = item.uuid, tag.uuid
                link = self.links.pop(key, None)
                if link is None or link.toolTip() != tag.name:
                    if link:
                        link.deleteLater()
                    link = TagLink(tag)
                    link.setParent(self.viewport())
                    link.tag_activated.connect(self.tag_activated)
                available = end - x - M["pad"] - M["sm"]
                name = link.fontMetrics().elidedText(tag.name, Qt.TextElideMode.ElideRight, available)
                link.setText(name.replace("&", "&&"))
                size = min(end - x, link.fontMetrics().horizontalAdvance(name) + M["pad"] + M["sm"])
                link.setGeometry(rect.x() + x, rect.y() + y, size, M["lineHeight"])
                link.show()
                visible[key] = link
                x += size + M["sm"]
            row += 1
        for link in self.links.values():
            link.hide()
            link.deleteLater()
        self.links = visible

    # 重绘封面及文案，忽略信号上的快照参数。
    def _repaint(self, theme):
        self.viewport().update()

    # 视口扣除滚动条后均分列宽，列表始终一列。
    def cell(self) -> QSize:
        width = max(1, self.viewport().width())
        count = max(1, (width + M["section"]) // M["cardWidth"]) if self.grid else 1
        return QSize(max(1, (width - 1) // count), M["cardHeight"] if self.grid else M["row"])

    # 重排后恢复可见锚点，网格与列表共用选中索引。
    def layout_view(self, grid):
        anchor = self.currentIndex()
        if not anchor.isValid() or not self.visualRect(anchor).intersects(self.viewport().rect()):
            anchor = self.indexAt(self.viewport().rect().topLeft())
        self.grid = grid
        self.setFlow(QListView.Flow.LeftToRight if grid else QListView.Flow.TopToBottom)
        self.setWrapping(grid)
        self.setGridSize(self.cell() if self.grid else QSize())
        self.doItemsLayout()
        if anchor.isValid():
            self.scrollTo(anchor)

    # 响应左右栏和主窗口宽度变化，避免滚动条出现后最后一列换行。
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setGridSize(self.cell() if self.grid else QSize())

    # 主动重置原生选择与连选锚点，取消尚未完成的全选。
    def reset_selection(self):
        self.multi, self.anchor = False, None
        self.selectionModel().clear()
        self.cleared.emit()
        self.viewport().update()

    # 多选按钮和 Ctrl 点击进入同一模式，Shift 按模型的逻辑次序连续选择。
    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if event.button() != Qt.MouseButton.LeftButton or not index.isValid():
            return super().mousePressEvent(event)
        flags = QItemSelectionModel.SelectionFlag
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if not self.multi and not ctrl and not shift:
            self.anchor = index.row()
            return super().mousePressEvent(event)
        self.multi = True
        selection = self.selectionModel()
        if shift:
            if self.anchor is None:
                self.anchor = self.currentIndex().row() if self.currentIndex().isValid() else index.row()
            first, last = sorted((self.anchor, index.row()))
            block = QItemSelection(self.model().index(first), self.model().index(last))
            selection.select(block, flags.Select if ctrl else flags.ClearAndSelect)
        else:
            self.anchor = index.row()
            selection.select(index, flags.Toggle)
        selection.setCurrentIndex(index, flags.NoUpdate)
        self.viewport().update()
        event.accept()

    # 全选交给控制器补齐分页；文本框和弹窗的快捷键不经过此视图。
    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.reset_selection()
        elif event.key() == Qt.Key.Key_A and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.all_requested.emit()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.currentIndex().isValid():
                self.opened.emit(self.currentIndex().data(Qt.ItemDataRole.UserRole).uuid)
        else:
            super().keyPressEvent(event)
            if not event.modifiers() and self.currentIndex().isValid():
                self.anchor = self.currentIndex().row()
