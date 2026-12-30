import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QLabel, QWidget

from ..theme.tokens import COVERS, METRICS as M
from .base import bar, label


# 用固定书脊坐标绘制应用标志，主题改变后重新取调色板。
class Logo(QWidget):
    # 在逻辑坐标内绘制三本书，最右侧稍向左倾斜。
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.palette().link())
        p.drawRoundedRect(0, 3, 6, 23, 2, 2)
        p.drawRoundedRect(8, 7, 6, 19, 2, 2)
        p.setBrush(self.palette().highlight())
        p.drawRect(1, 20, 4, 2)
        p.drawRect(9, 11, 4, 2)
        p.translate(16, 4)
        p.rotate(-15)
        p.drawRoundedRect(0, 0, 6, 22, 2, 2)
        p.end()


# 欢迎页与导航栏共用品牌行。
def brand() -> QWidget:
    line = bar("MarkdownShelf")
    mark = Logo()
    mark.setFixedSize(M["title"], M["title"])
    line.layout().addWidget(mark)
    line.layout().addWidget(label("MarkdownShelf", "brand"))
    line.layout().addStretch()
    return line


# 规范封面画布为 116 × 162，绘制网格、柱体、地球经纬线等书籍纹理。
def _pattern(p: QPainter, kind: int) -> None:
    if kind == 0:
        for i in range(12):
            y = 58 + i * 6
            p.drawPolygon(QPolygonF([QPointF(74, y), QPointF(142, y + 28),
                                     QPointF(74, y + 56), QPointF(18, y + 28)]))
        for i in range(1, 10):
            p.drawLine(QPointF(18 + i * 5.6, 86 - i * 2.8), QPointF(74 + i * 6.8, 114 - i * 2.8))
            p.drawLine(QPointF(18 + i * 5.6, 86 + i * 2.8), QPointF(74 + i * 6.8, 58 + i * 2.8))
    elif kind == 1:
        for i in range(16):
            p.drawEllipse(QRectF(22, 60 + 5 * i, 110, 36))
        for i in range(1, 5):
            p.drawEllipse(QRectF(22 + i * 10, 60 + i * 3, 110 - i * 20, 36 - i * 6))
    elif kind == 2:
        for i in range(-6, 7):
            x = 69 * math.cos(i / 4)
            p.drawEllipse(QRectF(88 - x, 59, x * 2, 138))
            p.drawEllipse(QRectF(88 - x, 128 + 69 * math.sin(i / 4) - x / 6, x * 2, x / 3))
    elif kind == 3:
        for i in range(24):
            path = QPainterPath(QPointF(8, 65 + i * 4))
            path.cubicTo(66, 95 + i * 2, 62, 128 + i * 4, 120, 40 + i * 5)
            p.drawPath(path)
    elif kind == 4:
        for x, y in ((40, 100), (104, 100), (72, 155)):
            for radius in range(6, 38, 4):
                p.drawPolygon(QPolygonF([QPointF(x + radius * math.sin(i * math.pi / 3),
                                                 y + radius * math.cos(i * math.pi / 3))
                                         for i in range(6)]))
    elif kind == 5:
        for i in range(10):
            p.drawPolyline(QPolygonF([QPointF(16 + i * 5, 162), QPointF(16 + i * 5, 130 - i),
                                      QPointF(66 + i * 5, 91 - i), QPointF(66 + i * 5, 58)]))
    elif kind == 6:
        for i in range(22):
            p.drawRect(QRectF(25 + i * 4, 57 + i * 2, 23, 54))
    elif kind == 7:
        for x in range(18, 114, 5):
            y = int(98 - 35 * math.sin(x / 14))
            p.drawLine(x, y, x, 162)
            p.drawEllipse(x - 1, y - 3, 2, 2)
    else:
        p.translate(75, 122)
        for _ in range(32):
            p.rotate(11.25)
            p.drawEllipse(-50, -25, 100, 50)


# 主线程按图案、标题首字符及分类图标缓存矢量绘制结果，避免滚动时重复排版。
@lru_cache(192)
def cover(kind: int, initial: str, symbol: str) -> QPixmap:
    paper, ink = COVERS[kind]
    result = QPixmap(232, 324)
    result.setDevicePixelRatio(2)
    result.fill(Qt.GlobalColor.transparent)
    p = QPainter(result)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, 116, 162), 6, 6)
    p.setClipPath(clip)
    p.fillPath(clip, QColor(paper))
    p.setPen(QPen(QColor(ink), 0.8))
    p.setOpacity(0.62)
    p.drawLine(10, 0, 10, 158)
    p.drawLine(3, 0, 3, 158)
    p.save()
    _pattern(p, kind)
    p.restore()
    p.setOpacity(1)
    p.fillRect(3, 157, 109, 3, QColor(COVERS[0][1]))
    p.setPen(QColor(ink))
    font = QFont([M["serif"], M["chinese"]])
    font.setBold(True)
    font.setPixelSize(46 if initial.isascii() else 38)
    p.setFont(font)
    p.drawText(QRectF(20, 4, 65, 52), Qt.AlignmentFlag.AlignVCenter, initial)
    font.setPixelSize(15)
    p.setFont(font)
    p.drawText(QRectF(80, 9, 32, 24), Qt.AlignmentFlag.AlignCenter, symbol)
    p.end()
    return result


# 欢迎页固定三册插图，随左侧可用宽度成比例缩放。
class WelcomeBooks(QLabel):
    # 依次从后向前绘制，使用与实际文档相同的纹理。
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        k = min(self.width() / 414, self.height() / 264)
        p.translate((self.width() - 414 * k) / 2, (self.height() - 264 * k) / 2)
        p.scale(k, k)
        for x, width, kind, letter, sign in ((4, 143, 1, "S", ""), (110, 161, 2, "网", ""),
                                             (228, 181, 0, "C", "‹/›")):
            top = 258 - int(width * 1.398)
            p.setOpacity(0.13)
            p.fillRect(x - 3, top + 4, width + 6, 259 - top, self.palette().text())
            p.setOpacity(1)
            p.drawPixmap(x, top, width, 258 - top, cover(kind, letter, sign))
        p.end()
