from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import QFrame, QHBoxLayout

from .base import Button, chip, field, label
from ..theme.tokens import METRICS as M


# 每个工作区持有一个查找栏，绑定当前页的桥；切页前清除原页绘制和信号。
class FindBar(QFrame):
    # 当前活动的编辑视图，释放之前解除绑定。
    view = None
    # 最长 512 个 UTF-16 单元的本地查询。
    query: object
    # 显示当前项和总数。
    count: object
    # 大小写敏感开关。
    case: Button
    # Unicode 词边界开关。
    whole: Button

    # 使用天蓝书架选中态和焦点样式，输入框保留原生编辑行为。
    def __init__(self, parent):
        super().__init__(parent)
        self.setProperty("panel", "find")
        parent.installEventFilter(self)
        self.setAccessibleName(self.tr("文档内查找"))
        row = QHBoxLayout(self)
        row.setContentsMargins(M["sm"], M["xs"], M["sm"], M["xs"])
        row.setSpacing(M["xs"])
        row.addStretch()
        self.query = field(self.tr("在文档中查找"))
        self.query.setMaxLength(512)
        self.query.setMaximumWidth(M["leftWidth"])
        self.count = label("0 / 0", "muted")
        self.case, self.whole = chip("Aa"), chip(self.tr("全词"))
        self.case.setAccessibleName(self.tr("区分大小写"))
        self.case.setToolTip(self.case.accessibleName())
        for widget in (self.query, self.count, self.case, self.whole):
            row.addWidget(widget)
        for title, glyph, action in ((self.tr("上一项"), "back", "previous"),
                                     (self.tr("下一项"), "forward", "next"),
                                     (self.tr("关闭查找"), "close", "clear")):
            button = Button(title, "flat", glyph, compact=True)
            button.clicked.connect(lambda _, name=action: self.step(name))
            row.addWidget(button)
        self.query.textChanged.connect(self.refresh)
        self.case.toggled.connect(self.refresh)
        self.whole.toggled.connect(self.refresh)
        for key in ("Return", "Enter", "Shift+Return", "Shift+Enter"):
            action = "previous" if key.startswith("Shift") else "next"
            shortcut = QShortcut(key, self, activated=lambda name=action: self.step(name))
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.hide()

    # 跟随编辑区宽度和实际工具栏高度定位，不参与正文布局。
    def place(self):
        if self.view:
            host = self.parentWidget()
            hint = self.sizeHint()
            inset = M["sm"]
            width = min(hint.width(), max(0, host.width() - 2 * inset))
            self.setGeometry(host.width() - width - inset, self.view.bridge.toolbar_height + inset,
                             width, hint.height())
            self.raise_()

    # 侧栏显隐和窗口缩放都可能改变可用区域。
    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            self.place()
        return super().eventFilter(watched, event)

    # 重新打开时选中原查询，只在页面已经就绪时接收命令。
    def begin(self, view):
        if not view.bridge.loaded or not view.isVisible():
            return
        if self.view is not view:
            self.detach()
            self.view = view
            view.bridge.found.connect(self.result)
            view.bridge.edited.connect(self.refresh)
            view.bridge.mode_changed.connect(self.refresh)
            view.bridge.toolbar_resized.connect(self.place)
        self.show()
        self.place()
        self.query.setFocus()
        self.query.selectAll()
        self.refresh()

    # 页签切换和关闭都释放原桥，旧回包不能更新新页。
    def detach(self):
        if self.view:
            bridge = self.view.bridge
            bridge.found.disconnect(self.result)
            bridge.edited.disconnect(self.refresh)
            bridge.mode_changed.disconnect(self.refresh)
            bridge.toolbar_resized.disconnect(self.place)
            bridge.find("", action="clear")
            self.view = None
        self.hide()

    # 编辑或换模式后按最新序号重新查询，不访问数据库。
    def refresh(self):
        if self.view:
            self.count.setText("…")
            self.step("query")

    # 退出归还编辑焦点；导航时保持键盘可继续输入。
    def step(self, action):
        if not self.view:
            return
        if action == "clear":
            self.view.setFocus()
            self.detach()
        else:
            self.view.bridge.find(self.query.text(), self.case.isChecked(), self.whole.isChecked(), action)

    # 数量只包含实际定位成功的项。
    def result(self, current, total, omitted):
        self.count.setText(f"{current} / {total}" + (self.tr(" · 部分内容无法定位") if omitted else ""))
        self.place()
