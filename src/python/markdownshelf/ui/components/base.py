from functools import lru_cache

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QVBoxLayout,
)

from ..theme.tokens import METRICS as M


# 以 24 像素视框绘制本地线性图标，不依赖系统图标主题或网络。
_PATHS = {
    "plus": "M5 12h14 M12 5v14",
    "settings": "M9 4l1-2h4l1 2 3 2 2 .2 2 4-2 2v2l1 2-2 3-3-.1-2 3h-4l-2-3-3 .1-2-3 1-2v-2l-2-2 2-4L6 6ZM16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
    "keyboard": "M3 5h18v14H3ZM6 9h1m3 0h1m3 0h1m3 0h.2M6 12h1m3 0h1m3 0h1m3 0h.2M8 15h8",
    "info": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5m0-9v.3",
    "saved": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6",
    "warning": "M12 3 2 21h20ZM12 9v5m0 3v1",
    "pending": "M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0",
    "more": "M4 12h1m6 0h1m6 0h1",
    "moon": "M20 14A9 9 0 0 1 10 3a9 9 0 1 0 10 11Z",
    "sun": "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0 M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1",
    "folder": "M3 5h7l2 2h9v12H3Z",
    "library": "M2 8l10-5 10 5-10 5zM2 12l10 5 10-5M2 16l10 5 10-5",
    "grid": "M4 4h6v6H4ZM14 4h6v6h-6ZM4 14h6v6H4ZM14 14h6v6h-6Z",
    "list": "M4 5h1m4 0h11M4 12h1m4 0h11M4 19h1m4 0h11",
    "left": "M3 5h18v14H3ZM9 5v14",
    "right": "M3 5h18v14H3ZM15 5v14",
    "back": "M15 5l-7 7 7 7",
    "forward": "M9 5l7 7-7 7",
    "down": "M5 9l7 7 7-7",
    "document": "M5 3h9l5 5v13H5ZM14 3v6h5M9 13h6M9 17h5",
    "star": "M12 2l3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1Z",
    "clock": "M21 12a9 9 0 1 0-18 0 9 9 0 1 0 18 0M12 6v6l4 2",
    "inbox": "M3 14l3-9h12l3 9v5H3ZM3 14h6l1 2h4l1-2h6",
    "close": "M6 6l12 12M6 18L18 6",
    "sort": "M5 4v16l-3-3m3 3 3-3M11 6h10M11 12h7M11 18h4",
    "search": "M17 10a7 7 0 1 0-14 0 7 7 0 1 0 14 0m-2 5 6 6",
    "import": "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
    "tag": "M9 3L6 21m12-18-3 18M4 9h17M3 15h17",
}


# 固定路径按当前语义色生成高分辨率图标，缓存限制数量以释放旧主题。
@lru_cache(128)
def icon(name: str, color: str) -> QIcon:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{_PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.6" '
           'stroke-linejoin="round" stroke-linecap="round"/></svg>')
    pixmap = QPixmap(72, 72)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(pixmap)


# 创建具有明确角色的纯文本标签，动态名称不会被当成富文本。
def label(text: str, role: str = "") -> QLabel:
    widget = QLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setText(text)
    widget.setProperty("role", role)
    return widget


# 统一原生按钮，保留键盘操作并按当前调色板更新图标，所有权随父布局。
class Button(QPushButton):
    # 图标语义名，空字符串表示纯文字。
    glyph: str

    # 只显示图标时仍保留可访问名、提示和完整点按区域。
    def __init__(self, text: str, kind="normal", glyph="", *, compact=False):
        super().__init__("" if compact else text.replace("&", "&&"))
        self.glyph = glyph
        self.setAccessibleName(text)
        self.setMinimumHeight(M["lineHeight"] if kind == "chip" else M["control"])
        self.setProperty("kind", kind)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setIconSize(QSize(M["icon"], M["icon"]))
        if compact:
            self.setToolTip(text)
            self.setFixedSize(M["control"], M["control"])
        self.refresh_icon()

    # 由状态变化与主题切换共用，不在绘制时解析路径。
    def refresh_icon(self) -> None:
        if self.glyph:
            self.setIcon(icon(self.glyph, self.palette().buttonText().color().name()))

    # 处理控件构造期间尚未设置图标的调色板事件。
    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and getattr(self, "glyph", ""):
            self.refresh_icon()


# 返回可独立聚焦、可切换选中态的只读标签按钮。
def chip(text: str) -> Button:
    button = Button(text, "chip")
    button.setCheckable(True)
    return button


# 原生编辑框保留输入法和撤销，显式标注空值含义。
def field(name: str, value="") -> QLineEdit:
    edit = QLineEdit(value)
    edit.setAccessibleName(name)
    edit.setPlaceholderText(name)
    edit.setMinimumHeight(M["control"])
    edit.setClearButtonEnabled(True)
    return edit


# 工具栏与导航栏共用有名称的容器，子项按插入顺序获得键盘焦点。
def bar(name: str, vertical=False) -> QFrame:
    frame = QFrame()
    frame.setAccessibleName(name)
    layout = QVBoxLayout(frame) if vertical else QHBoxLayout(frame)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(M["xs"])
    return frame


# 菜单随触发控件销毁，Qt 负责方向键、回车和退出。
def menu(parent, title: str) -> QMenu:
    popup = QMenu(title, parent)
    popup.setAccessibleName(title)
    return popup


# 模态表单由调用窗口持有，默认关闭等于取消，确认前无业务副作用。
class Dialog(QDialog):
    # 页面插入输入项和说明的区域。
    body: QVBoxLayout
    # 可根据表单有效性启用的默认动作。
    confirm: Button
    # 可插入放弃等次要操作的按钮行。
    actions: QHBoxLayout

    # 创建统一标题、取消和确认按钮，危险操作默认聚焦取消。
    def __init__(self, parent, title: str, action: str, *, danger=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setMinimumWidth(M["cardWidth"] + M["gutter"] * 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*([M["section"]] * 4))
        layout.setSpacing(M["section"])
        layout.addWidget(label(title, "subtitle"))
        self.body = QVBoxLayout()
        self.body.setSpacing(M["gap"])
        layout.addLayout(self.body)
        buttons = bar(title)
        self.actions = buttons.layout()
        buttons.layout().addStretch()
        cancel = Button(self.tr("取消"))
        cancel.clicked.connect(self.reject)
        self.confirm = Button(action, "danger" if danger else "primary")
        self.confirm.clicked.connect(self.accept)
        (cancel if danger else self.confirm).setDefault(True)
        buttons.layout().addWidget(cancel)
        buttons.layout().addWidget(self.confirm)
        layout.addWidget(buttons)
