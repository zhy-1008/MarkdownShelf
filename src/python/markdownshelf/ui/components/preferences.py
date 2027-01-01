from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QComboBox

from ..theme.tokens import METRICS as M, snapshot
from .base import icon
from .books import cover


# 两种主题的轨道、焦点与停用颜色预先解析，不在绘制时重复校验。
_SWITCH_COLORS = tuple(snapshot(name, 1).tokens for name in ("light", "dark"))


# 设置页下拉框保留系统键盘和弹出行为，箭头使用两种主题下的本地图标。
class Choice(QComboBox):
    # 只替换设置页的原生下拉区，避免影响已有表单。
    def __init__(self):
        super().__init__()
        self.setProperty("kind", "choice")

    # 文字和选中背景仍由 Qt 绘制，箭头在样式预留的区域内居中。
    def paintEvent(self, event):
        super().paintEvent(event)
        size = M["icon"]
        arrow = icon("down", self.palette().text().color().name())
        painter = QPainter(self)
        arrow.paint(painter, self.width() - M["section"], (self.height() - size) // 2, size, size)
        painter.end()


# 原生可切换按钮提供键盘及无障碍状态，绘制时从当前配色读取开关和焦点颜色。
class Switch(QAbstractButton):
    # 视觉只保留轨道和滑块，名称由同一行标题提供。
    def __init__(self, title):
        super().__init__()
        self.setCheckable(True)
        self.setAccessibleName(title)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedSize(M["gutter"] + M["gap"], M["control"])

    # 根据实际选中状态绘制，停用时保留滑块方向。
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = _SWITCH_COLORS[int(self.palette().window().color().lightness() < 128)]
        pad, edge = M["xs"], M["ring"]
        track = QRectF(self.rect()).adjusted(pad, 2 * pad, -pad, -2 * pad)
        r = track.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["disabled" if not self.isEnabled() else "accent" if self.isChecked() else "muted"]))
        p.drawRoundedRect(track, r, r)
        p.setBrush(QColor(t["onAccent" if self.isChecked() else "background"]))
        x = track.right() - r if self.isChecked() else track.left() + r
        p.drawEllipse(QRectF(x - r + edge, track.top() + edge, 2 * (r - edge), 2 * (r - edge)))
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(t["focus"]), edge))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(edge, edge, -edge, -edge), r, r)
        p.end()


# 主题预览复用书封绘图和两列令牌，当前窗口只提供选中边框颜色。
class ThemeChoice(QAbstractButton):
    # 缩略图独立于当前主题，切色不会改变示例书籍。
    colors: object

    # 使用原生互斥选择，支持键盘切换及焦点提示。
    def __init__(self, title, name):
        super().__init__()
        self.colors = snapshot(name, 1).tokens
        self.setText(title)
        self.setAccessibleName(title)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(M["leftWidth"], M["bookHeight"])
        self.setMaximumWidth(M["rightWidth"])

    # 两张预览在宽屏时并排放大，小窗口仍保留可读的标题和控件。
    def sizeHint(self):
        return QSize(M["rightWidth"], M["bookHeight"] + M["tabs"])

    # 以稿件中的三本示例书、导航短线和单选标记表达两个主题。
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        t = self.colors
        ring, radius = M["ring"], M["radius"]
        w, h = self.width(), self.height() - M["control"]
        card = QRectF(ring, ring, w - ring * 2, h - ring * 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["background"]))
        p.drawRoundedRect(card, radius, radius)
        p.setBrush(QColor(t["surface"]))
        p.drawRoundedRect(QRectF(ring, ring, w * .21, card.height()), radius, radius)
        for i, width in enumerate((.13, .11, .08, .105)):
            p.setBrush(QColor(t["selected"] if not i else t["surface"]))
            p.drawRoundedRect(QRectF(w * .03, h * (.14 + .12*i), w * .16, h * .08), ring, ring)
            p.setBrush(QColor(t["muted"]))
            p.drawRoundedRect(QRectF(w * .046, h * (.17 + .12*i), w * width, ring * 2), ring, ring)
        for i, initial in enumerate(("C", "S", "网")):
            x = int(w * (.28 + .235*i))
            width = int(w * .18)
            height = int(width * M["bookHeight"] / M["bookWidth"])
            p.drawPixmap(x, int(h * .73) - height, width, height, cover(i, initial, ""))
            p.drawRoundedRect(QRectF(x, h * .8, w * .145, ring * 2), ring, ring)
        active = self.isChecked() or self.hasFocus()
        ink = self.palette().link().color() if active else self.palette().placeholderText().color()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ink, ring if active else M["border"],
                      Qt.PenStyle.DashLine if self.hasFocus() else Qt.PenStyle.SolidLine))
        p.drawRoundedRect(card, radius, radius)
        dot = QRectF(ring, h + M["gap"], M["gap"], M["gap"])
        p.drawEllipse(dot)
        if self.isChecked():
            p.setBrush(ink)
            p.drawEllipse(dot.adjusted(ring, ring, -ring, -ring))
        p.setPen(self.palette().text().color())
        p.drawText(M["section"], h, w - M["section"], M["control"], Qt.AlignmentFlag.AlignVCenter, self.text())
        p.end()
