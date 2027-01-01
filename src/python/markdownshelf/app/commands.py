from dataclasses import dataclass

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QWidget


# 只读命令描述，设置页与实际路由共享。作用域区分同一物理按键的不同接收者。
@dataclass(frozen=True)
class Command:
    # 独立于显示语言的稳定命令名。
    name: str
    # 可由 Qt 解析的固定键序列。
    key: str
    # 翻译前的简体中文功能名。
    title: str
    # 焦点规则，Web 与原生输入由控件自行执行。
    scope: str

    # 展示时才翻译，避免语言资源初始化前缓存文案。
    def description(self):
        return QCoreApplication.translate("Commands", self.title)


# 仅发布固定映射，自定义时可替换键位列和冲突校验，保持业务处理器不变。
COMMANDS = (
    Command("new", "Ctrl+N", "新建文档", "library"),
    Command("save", "Ctrl+S", "立即保存当前文档", "editor"),
    Command("find", "Ctrl+F", "在当前文档中查找", "editor"),
    Command("search", "Ctrl+Shift+F", "打开全局搜索", "library"),
    Command("nextTab", "Ctrl+Tab", "下一个编辑标签页", "library"),
    Command("previousTab", "Ctrl+Shift+Tab", "上一个编辑标签页", "library"),
    Command("closeTab", "Ctrl+W", "关闭当前编辑标签页", "editor"),
    Command("home", "Ctrl+Shift+E", "返回书架", "library"),
    Command("navigation", "Ctrl+\\", "切换左侧导航栏", "library"),
    Command("fullscreen", "F11", "进入或退出全屏", "window"),
    Command("bold", "Ctrl+B", "编辑器加粗", "web"),
    Command("undo", "Ctrl+Z", "撤销当前输入", "web"),
    Command("redo", "Ctrl+Y", "重做当前输入", "web"),
    Command("open", "Ctrl+O", "打开文档库", "window"),
    Command("import", "Ctrl+I", "批量导入（暂不可用）", "library"),
    Command("all", "Ctrl+A", "书架全选当前筛选结果", "shelf"),
    Command("read", "Enter", "书架打开选中文档", "shelf"),
    Command("deselect", "Esc", "清除书架选择", "shelf"),
    Command("query", "Enter", "全局搜索立即查询", "input"),
    Command("nextMatch", "Enter", "查找下一项", "panel"),
    Command("previousMatch", "Shift+Enter", "查找上一项", "panel"),
    Command("dismissFind", "Esc", "关闭文档内查找", "panel"),
)


# 每个窗口拥有一份注册表。仅在主线程分发当前窗口的事件，不处理其他窗口、菜单和模态输入。
class Commands(QObject):
    # 窗口宿主，实例释放时 Qt 自动移除事件过滤器。
    window: object
    # 已注册的无参命令处理器，独立于按键文本。
    handlers: dict
    # 按 Qt 组合键索引可用的焦点规则。
    bindings: dict
    # 当前库页面，欢迎页没有书架和编辑作用域。
    shelf = None
    # 上次进入全屏之前的最大化状态。
    maximized = False
    # 正在组合文字的目标，失去焦点或提交时清除。
    composing = None

    # 只安装一个分发入口。原生回车、Web 格式命令在所属控件消费。
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.handlers = {"fullscreen": self.fullscreen}
        self.bindings = {}
        for command in COMMANDS:
            if command.scope not in ("web", "input"):
                key = QKeySequence(command.key)[0].toCombined()
                self.bindings.setdefault(key, []).append(command)
        QApplication.instance().installEventFilter(self)

    # 在书架和编辑器构造完成后一次性绑定。关闭与保存都走原有缓冲屏障。
    def attach(self, shelf):
        self.shelf = shelf
        ws, view = shelf.workspace, shelf.page.view
        panel = ws.page.find
        self.handlers.update({
            "new": shelf.create, "save": ws.manual, "find": ws.find, "search": shelf.search.show,
            "nextTab": lambda: ws.cycle(1), "previousTab": lambda: ws.cycle(-1),
            "closeTab": lambda: ws.remove([ws.current]), "home": shelf.home,
            "navigation": lambda: shelf.page.toggle(0), "import": self.unavailable,
            "all": shelf.select_all, "read": view.open_current, "deselect": view.reset_selection,
            "query": shelf.search.request, "nextMatch": lambda: panel.step("next"),
            "previousMatch": lambda: panel.step("previous"), "dismissFind": lambda: panel.step("clear"),
        })
        shelf.search.edit.returnPressed.connect(lambda: self.invoke("query"))

    # 原生输入框使用 returnPressed，编辑器查找图标通过同名命令进入。
    def invoke(self, name):
        if name in self.handlers and not (self.shelf and (self.shelf.closed or self.shelf.workspace.waiting)):
            if self.shelf and self.shelf.page.outer.isHidden() and name not in ("fullscreen", "open"):
                self.shelf.preferences.back()
                if name == "home":
                    return
            self.handlers[name]()

    # 退出全屏时保留进入前的窗口状态。
    def fullscreen(self):
        if self.window.isFullScreen():
            if self.maximized:
                self.window.showMaximized()
            else:
                self.window.showNormal()
        else:
            self.maximized = self.window.isMaximized()
            self.window.showFullScreen()

    # 后续导入服务接入前提供明确反馈，避免 Web 控件把该组合键解释成斜体。
    def unavailable(self):
        self.window.statusBar().showMessage(self.tr("批量导入暂不可用。"))

    # 只允许可见页面处理局部按键，编辑器隐藏时不借用上次活动文档。
    def matches(self, scope, widget):
        if scope == "window":
            return True
        if not self.shelf or self.shelf.closed:
            return False
        ws = self.shelf.workspace
        if scope == "editor":
            return ws.active() and not self.shelf.page.outer.isHidden()
        if scope == "panel":
            panel = ws.page.find
            return panel.isVisible() and (panel is widget or panel.isAncestorOf(widget))
        if scope == "shelf":
            return widget is self.shelf.page.view and widget.isVisible()
        return scope == "library"

    # 先声明命令归属，再仅对 KeyPress 执行一次。IME 的候选确认和编辑控件本地按键继续下传。
    def eventFilter(self, obj, event):
        kind = event.type()
        if kind not in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride, QEvent.Type.InputMethod,
                        QEvent.Type.FocusOut) or not isinstance(obj, QWidget) or obj.window() != self.window:
            return False
        if kind == QEvent.Type.InputMethod:
            self.composing = obj if event.preeditString() else None
            return False
        if kind == QEvent.Type.FocusOut:
            if obj is self.composing:
                self.composing = None
            return False
        if self.composing or QApplication.activeModalWidget() or QApplication.activePopupWidget():
            return False
        key = event.keyCombination().toCombined()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            key = Qt.Key.Key_Enter.value | (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier).value
        for command in self.bindings.get(key, ()):
            if command.name in self.handlers and self.matches(command.scope, obj):
                event.accept()
                if kind == QEvent.Type.KeyPress and not event.isAutoRepeat():
                    self.invoke(command.name)
                return True
        return False
