from pathlib import Path

from PySide6.QtCore import QDate, QDateTime, Qt, Signal
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLineEdit, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ..components.base import Button, Dialog, bar, field, label
from ..components.books import WelcomeBooks, brand
from ..theme.tokens import METRICS as M


# UTC 毫秒转换为本地日期；旧版登记没有时间时保持空白。
def local_time(stamp: int) -> str:
    if not stamp:
        return ""
    value = QDateTime.fromMSecsSinceEpoch(stamp)
    days = value.date().daysTo(QDate.currentDate())
    return value.toString({0: "今天 HH:mm", 1: "昨天 HH:mm"}.get(days, "M 月 d 日"))


# 由窗口持有的建库表单，只收集名称与父路径，Windows 校验由核心负责。
class CreateLibrary(Dialog):
    # 库显示名和目录名的原始输入。
    name: QLineEdit
    # 用户明确选择的父目录。
    folder: QLineEdit

    # 名称或路径为空时不能确认。
    def __init__(self, parent):
        super().__init__(parent, self.tr("创建新文档库"), self.tr("创建"))
        self.name = field(self.tr("文档库名称"))
        self.folder = field(self.tr("选择父目录"))
        choose = Button(self.tr("浏览"), glyph="folder")
        choose.clicked.connect(self._choose)
        line = bar(self.tr("保存位置"))
        line.layout().addWidget(self.folder)
        line.layout().addWidget(choose)
        self.body.addWidget(self.name)
        self.body.addWidget(line)
        self.name.textChanged.connect(self._validate)
        self.folder.textChanged.connect(self._validate)
        self._validate()
        self.name.setFocus()

    # 取消目录选择时保留原输入。
    def _choose(self):
        if path := QFileDialog.getExistingDirectory(self, self.tr("选择父目录"), self.folder.text()):
            self.folder.setText(path)

    # 不允许将相对路径解释为当前工作目录。
    def _validate(self):
        self.confirm.setEnabled(bool(self.name.text().strip()) and Path(self.folder.text()).is_absolute())


# 共用浅深切换入口，图标指示下一种外观，订阅随按钮销毁。
class ThemeButton(Button):
    # 主题服务由应用持有。
    def __init__(self, themes):
        super().__init__(self.tr("切换主题"), "flat", compact=True)
        self._sync(themes.current)
        themes.theme_changed.connect(self._sync)
        self.clicked.connect(themes.toggle)

    # 仅替换图形，保持键盘焦点。
    def _sync(self, theme):
        self.glyph = "moon" if theme.theme_id == "light" else "sun"
        self.refresh_icon()


# 欢迎页只发送操作意图，最近列表传回原始登记值，路径始终按纯文本展示。
class Welcome(QWidget):
    # 请求创建新库。
    create_requested = Signal()
    # 请求选择现有文件夹。
    open_requested = Signal()
    # 最近库的登记值，包含预期 UUID。
    recent_requested = Signal(object)

    # 依据稿件第 29、74 页布置双栏及可滚动的最近使用列表。
    def __init__(self, themes, entries):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        side = QFrame()
        side.setProperty("panel", "side")
        left = QVBoxLayout(side)
        left.setContentsMargins(*([M["gutter"]] * 4))
        left.addWidget(brand())
        left.addStretch()
        books = WelcomeBooks()
        books.setFixedHeight(M["cardHeight"] + M["gutter"])
        left.addWidget(books)
        left.addSpacing(M["gutter"])
        for text, role in (("MarkdownShelf", "hero"), (self.tr("本地 Markdown 文档库"), "subtitle")):
            left.addWidget(label(text, role), alignment=Qt.AlignmentFlag.AlignCenter)
        left.addStretch()
        layout.addWidget(side, 5)
        right = QVBoxLayout()
        right.setContentsMargins(*([M["section"]] * 4))
        right.addWidget(ThemeButton(themes), alignment=Qt.AlignmentFlag.AlignRight)
        right.addStretch()
        panel = QWidget()
        panel.setMaximumWidth(M["welcomeWidth"])
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        form = QVBoxLayout(panel)
        form.setSpacing(M["section"])
        form.addWidget(label(self.tr("打开文档库"), "title"))
        actions = bar(self.tr("文档库"))
        actions.layout().setSpacing(M["pad"])
        create = Button(self.tr("创建新文档库"), "primary", "plus")
        create.clicked.connect(self.create_requested)
        choose = Button(self.tr("打开已有文档库"), glyph="folder")
        choose.clicked.connect(self.open_requested)
        for action in (create, choose):
            action.setFixedHeight(M["tabs"])
            actions.layout().addWidget(action, 1)
        form.addWidget(actions)
        form.addSpacing(M["pad"])
        form.addWidget(label(self.tr("最近使用"), "subtitle"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(M["recentRow"] * 3)
        rows = bar(self.tr("最近使用"), True)
        rows.layout().setSpacing(0)
        for entry in entries:
            button = Button(entry.display_name, "recent")
            button.setText("")
            button.setToolTip(str(entry.root))
            button.setFixedHeight(M["recentRow"])
            line = QHBoxLayout(button)
            mark = Button(self.tr("文档库"), "flat", "library", compact=True)
            mark.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            mark.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            line.addWidget(mark)
            caption = QVBoxLayout()
            for text, role in ((entry.display_name, "subtitle"), (str(entry.root), "muted")):
                item = label(text, role)
                item.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                item.setToolTip(text)
                item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                caption.addWidget(item)
            line.addLayout(caption, 1)
            when = label(local_time(entry.opened_at) + "   ›", "muted")
            when.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            line.addWidget(when)
            button.clicked.connect(lambda _, e=entry: self.recent_requested.emit(e))
            rows.layout().addWidget(button)
        if not entries:
            rows.layout().addWidget(label(self.tr("还没有打开过文档库"), "muted"))
        rows.layout().addStretch()
        scroll.setWidget(rows)
        form.addWidget(scroll)
        center = QHBoxLayout()
        center.addStretch()
        center.addWidget(panel, 100)
        center.addStretch()
        right.addLayout(center)
        right.addStretch()
        layout.addLayout(right, 7)
        create.setFocus()
