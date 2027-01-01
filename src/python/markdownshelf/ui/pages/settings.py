import platform

from PySide6 import __version__ as qt_version
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget

from ...app.commands import COMMANDS
from ...app.config import MAX_SECONDS
from ..components.base import Button, bar, label
from ..components.books import brand
from ..components.preferences import Choice, Switch, ThemeChoice
from ..theme.tokens import METRICS as M


# 同一行中的标题和说明允许换行，右侧编辑控件总是保留最小可操作宽度。
def setting_row(layout, title, description, *controls):
    row = bar(title)
    row.setProperty("panel", "tagRow")
    line = row.layout()
    line.setContentsMargins(0, M["pad"], 0, M["pad"])
    line.setSpacing(M["gap"])
    text = QVBoxLayout()
    text.addWidget(label(title, "subtitle"))
    if description:
        detail = label(description, "muted")
        detail.setWordWrap(True)
        text.addWidget(detail)
    line.addLayout(text, 1)
    for widget in controls:
        line.addWidget(widget)
    layout.addWidget(row)


# 本地整数输入失焦或确认后才提交，避免逐个数字写配置。
def number(title, suffix, low, high):
    field = QSpinBox()
    field.setAccessibleName(title)
    field.setRange(low, high)
    field.setSuffix(suffix)
    field.setKeyboardTracking(False)
    field.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
    field.setAlignment(Qt.AlignmentFlag.AlignCenter)
    field.setToolTip(title + field.tr("，输入数值或用方向键调整"))
    field.setMinimumHeight(M["control"])
    return field


# 设置页与完整书架互斥显示，只保存控件和值，不依赖库或文件对象。
class SettingsPage(QWidget):
    # 返回书架的明确导航意图。
    back = Signal()
    # 每次只发出一个修改字段，不发送整份页面表单。
    change = Signal(str, object)
    # 库默认排序与全局配置分开提交。
    sort = Signal(str, str)
    # 打开当前日志目录，由控制器检查可用性。
    logs = Signal()
    # 六个分类的左栏按钮。
    entries: list
    # 每一项有独立的垂直滚动位置。
    pages: QStackedWidget
    # 浅深主题示意图，键为实际主题 ID。
    themes: dict
    # 全局首次视图，既有库沿用自己的状态。
    default: QComboBox
    # 左右栏宽度和正式保存间隔的整数输入框。
    numbers: dict
    # 对应布尔字段的可访问开关。
    switches: dict
    # 库默认排序的字段与方向。
    order: QComboBox
    # 升序或降序。
    direction: QComboBox
    # 原位展示写入失败，避免短暂任务提示覆盖错误。
    warning: object
    # 供键盘和测试使用的返回按钮。
    exit: Button

    # 沿用天蓝书架的顶栏、左侧分类与普通设置下方独立的高级入口。
    def __init__(self, fields, info):
        super().__init__()
        self.setProperty("panel", "page")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        top = bar(self.tr("设置导航"))
        top.setProperty("panel", "side")
        top.setFixedHeight(M["bar"])
        top.layout().setContentsMargins(M["section"], 0, M["section"], 0)
        top.layout().addWidget(brand())
        top.layout().addStretch()
        self.exit = Button(self.tr("返回书架"), "link", "back")
        self.exit.clicked.connect(self.back)
        top.layout().addWidget(self.exit)
        root.addWidget(top)
        content = QHBoxLayout()
        content.setSpacing(0)
        root.addLayout(content, 1)
        sidebar = QFrame()
        sidebar.setFixedWidth(M["leftWidth"] + M["gutter"] + M["sm"])
        sidebar.setProperty("panel", "side")
        nav = QVBoxLayout(sidebar)
        nav.setContentsMargins(M["section"], M["gutter"], M["section"], M["section"])
        nav.setSpacing(M["sm"])
        nav.addWidget(label(self.tr("设置"), "heading"))
        nav.addSpacing(M["section"])
        content.addWidget(sidebar)
        self.pages = QStackedWidget()
        self.warning = label("", "error")
        self.warning.setWordWrap(True)
        self.warning.hide()
        main = QVBoxLayout()
        main.setContentsMargins(M["gutter"], M["section"], M["gutter"], 0)
        main.addWidget(self.warning)
        main.addWidget(self.pages)
        content.addLayout(main, 1)
        self.entries, self.themes, self.switches, self.numbers = [], {}, {}, {}
        for i, (name, glyph) in enumerate((
            (self.tr("外观"), "sun"), (self.tr("文档库"), "library"), (self.tr("保存与备份"), "clock"),
            (self.tr("快捷键"), "keyboard"), (self.tr("关于"), "info"), (self.tr("高级"), "settings")
        )):
            if i == 5:
                separator = bar(self.tr("高级设置"))
                separator.setProperty("panel", "group")
                separator.setFixedHeight(M["sm"])
                nav.addSpacing(M["gap"])
                nav.addWidget(separator)
            button = Button(name, "nav", glyph)
            button.setMinimumHeight(M["tabs"])
            button.setAutoExclusive(True)
            button.setCheckable(True)
            button.clicked.connect(lambda _, index=i: self.pages.setCurrentIndex(index))
            self.entries.append(button)
            nav.addWidget(button)
            body = self._section(name)
            if i == 0:
                self._appearance(body)
            elif i == 1:
                self._library(body, fields, info.display_name)
            elif i == 2:
                self._saving(body)
            elif i == 3:
                for command in COMMANDS:
                    setting_row(body, command.description(), "", label(command.key))
            elif i == 4:
                setting_row(body, "MarkdownShelf", self.tr("离线 Markdown 文档库"), label(self.tr("V1.0 开发版")))
                setting_row(body, self.tr("文档库结构版本"), info.display_name, label(str(info.schema_version)))
                setting_row(body, self.tr("开发信息"), self.tr("C++17 核心 · 本地 Vditor 编辑器"),
                            label(f"Python {platform.python_version()}  ·  PySide6 {qt_version}"))
                open_logs = Button(self.tr("打开日志目录"), glyph="folder")
                open_logs.clicked.connect(self.logs)
                setting_row(body, self.tr("本地日志"), self.tr("日志只保存在本机。"), open_logs)
            else:
                setting_row(body, self.tr("诊断信息"), self.tr("当前系统和运行架构"),
                            label(f"{platform.system()} {platform.release()}  ·  {platform.machine()}"))
                title = self.tr("调试日志")
                setting_row(body, title, self.tr("记录更详细的本地诊断事件。正文、图片和搜索词不会写入日志。"),
                            self._switch("debug_log", title))
            body.addStretch()
        nav.addStretch()
        self.entries[0].setChecked(True)

    # 分类页共用标题间距，较窄窗口可以垂直滚动至所有配置项。
    def _section(self, name):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setAccessibleName(name)
        content = QWidget()
        inner = QVBoxLayout(content)
        inner.setContentsMargins(M["section"], M["gap"], M["section"], M["section"])
        inner.setSpacing(M["gap"])
        inner.addWidget(label(name, "heading"))
        inner.addSpacing(M["pad"])
        scroll.setWidget(content)
        self.pages.addWidget(scroll)
        return inner

    # 开关只处理真实点击，后台回填不触发二次保存。
    def _switch(self, key, title):
        switch = self.switches[key] = Switch(title)
        switch.clicked.connect(lambda checked: self.change.emit(key, checked))
        return switch

    # 外部通知与失败回滚只更新显示，不因失焦写回旧值或把未提交的输入反复重置。
    def show_number(self, key, value):
        box = self.numbers[key]
        if box.value() != value:
            with QSignalBlocker(box):
                box.setValue(value)

    # 禁用逐键追踪，确认输入或按方向键改变数值时才产生写入。
    def _number(self, key, title, suffix, low, high):
        box = self.numbers[key] = number(title, suffix, low, high)
        box.valueChanged.connect(lambda value: self.change.emit(key, value))
        return box

    # 两幅预览同时显示，具体书架视图和两侧栏分别配置。
    def _appearance(self, body):
        title = bar(self.tr("主题"))
        title.layout().addWidget(label(self.tr("主题"), "subtitle"))
        title.layout().addSpacing(M["gap"])
        title.layout().addWidget(label(self.tr("应用于所有文档库窗口和编辑器"), "muted"))
        title.layout().addStretch()
        body.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(M["section"])
        for key, text in (("light", self.tr("浅色")), ("dark", self.tr("深色"))):
            button = self.themes[key] = ThemeChoice(text, key)
            button.clicked.connect(lambda _, name=key: self.change.emit("theme", name))
            row.addWidget(button, 1)
        row.addStretch()
        body.addLayout(row)
        separator = bar(self.tr("视图和布局"))
        separator.setProperty("panel", "group")
        separator.setFixedHeight(M["border"])
        body.addSpacing(M["gap"])
        body.addWidget(separator)
        self.default = Choice()
        self.default.setAccessibleName(self.tr("默认书架视图"))
        self.default.addItem(self.tr("网格"), "grid")
        self.default.addItem(self.tr("列表"), "list")
        self.default.setMinimumSize(M["bookWidth"], M["control"])
        self.default.activated.connect(lambda: self.change.emit("default_view", self.default.currentData()))
        setting_row(body, self.tr("默认书架视图"), self.tr("初次打开文档库时使用。已有文档库沿用上次的视图。"), self.default)
        for side, text, detail in (("left", self.tr("左侧导航栏"), self.tr("显示分类、收藏和标签。")),
                                   ("right", self.tr("右侧信息栏"), self.tr("显示文档属性或当前文档的大纲。"))):
            box = self._number(side + "_width", text + self.tr("宽度"), self.tr(" 像素"), M["leftWidth"], 600)
            setting_row(body, text, detail, box, self._switch(side + "_visible", text))

    # 只改变本库继承默认值的范围，分类自身的偏好由书架维护。
    def _library(self, body, fields, name):
        body.addWidget(label(name, "muted"))
        self.order, self.direction = Choice(), Choice()
        self.order.setAccessibleName(self.tr("默认排序字段"))
        self.direction.setAccessibleName(self.tr("排序方向"))
        for key, text in fields.items():
            self.order.addItem(text, key)
        self.direction.addItem(self.tr("降序"), "desc")
        self.direction.addItem(self.tr("升序"), "asc")
        for combo in (self.order, self.direction):
            combo.setMinimumHeight(M["control"])
            combo.activated.connect(lambda: self.sort.emit(self.order.currentData(), self.direction.currentData()))
        setting_row(body, self.tr("默认排序"), self.tr("仅用于当前文档库。已单独设置排序的分类保持不变。"),
                    self.order, self.direction)

    # 先向用户说明保存开关与草稿的区别，间隔按秒提交。
    def _saving(self, body):
        title = self.tr("自动保存")
        setting_row(body, title, self.tr("适用于所有文档库。关闭后仍会保护草稿，可按 Ctrl+S 手动保存。"),
                    self._switch("autosave", title))
        name = self.tr("保存等待时间")
        setting_row(body, name, self.tr("从最后一次编辑开始计时，默认 10 秒。切换标签页时优先保存。"),
                    self._number("autosave_seconds", name, self.tr(" 秒"), 1, MAX_SECONDS))
