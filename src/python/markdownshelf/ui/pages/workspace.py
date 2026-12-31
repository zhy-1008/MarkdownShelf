from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QSplitter, QStackedWidget, QTabBar

from ..components.base import Button, menu
from ..theme.tokens import METRICS as M
from .shelf import Details


# 标签栏只保存文档标识，关闭、激活和批量关闭意图均按 UUID 发给所属控制器。
class DocumentTabs(QTabBar):
    # 请求显示某篇文档。
    chosen = Signal(str)
    # 请求关闭一组文档，按当前显示顺序传递 UUID。
    closing = Signal(list)

    # 同名文档通过页签数据区分，长名称使用提示和省略。
    def __init__(self):
        super().__init__()
        self.setAccessibleName(self.tr("编辑器标签页"))
        self.setElideMode(Qt.TextElideMode.ElideRight)
        self.setUsesScrollButtons(True)
        self.setExpanding(False)
        self.setTabsClosable(True)
        self.setDocumentMode(True)
        self.setDrawBase(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.currentChanged.connect(self._select)
        self.tabBarClicked.connect(self._repeat)
        self.tabCloseRequested.connect(lambda i: self.closing.emit([self.tabData(i)]))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.hide()

    # Qt 先发送点击再切换索引，点击当前页签也可从书架重新激活。
    def _repeat(self, index):
        if index >= 0 and index == self.currentIndex():
            self.chosen.emit(self.tabData(index))

    # 支持键盘在标签间移动。
    def _select(self, index):
        if index >= 0:
            self.chosen.emit(self.tabData(index))

    # 插入时阻断 Qt 自动选择，等待实际文档加载成功。
    def add(self, item):
        with QSignalBlocker(self):
            index = self.addTab("")
            self.setTabData(index, item.uuid)
            self.describe(index, item.title, False)
        self.show()

    # 脏标记放到标题前端，省略长标题时仍能看见，并提供完整朗读文案。
    def describe(self, index, title, dirty):
        self.setTabText(index, ("●  " if dirty else "") + title.replace("&", "&&"))
        accessible = title + (self.tr("，未保存") if dirty else "")
        self.setAccessibleTabName(index, accessible)
        self.setTabToolTip(index, accessible)

    # 右键目标不要求先成为当前页，菜单弹出前就确定操作对象。
    def _menu(self, point):
        index = self.tabAt(point)
        if index < 0:
            return
        keys = [self.tabData(i) for i in range(self.count())]
        popup = menu(self, self.tr("标签页操作"))
        for title, group in ((self.tr("关闭当前标签页"), [keys[index]]),
                             (self.tr("关闭其他标签页"), keys[:index] + keys[index + 1:]),
                             (self.tr("关闭右侧标签页"), keys[index + 1:])):
            action = popup.addAction(title)
            action.setEnabled(bool(group))
            action.triggered.connect(lambda _, ids=group: self.closing.emit(ids))
        popup.exec(self.mapToGlobal(point))
        popup.deleteLater()


# 编辑页面只组合按需创建的 Web 视图和独立文档属性，正文由各页自己持有。
class WorkspacePage(QSplitter):
    # Qt 页面栈保留后台编辑器及撤销历史。
    views: QStackedWidget
    # 当前篇的属性、标签导航与收藏。
    details: Details
    # 位于全局工具栏下的文档页签。
    tabs: DocumentTabs

    # 使用天蓝书架的共享标签栏，为书架和搜索保留固定入口。
    def __init__(self, shell):
        super().__init__()
        self.setHandleWidth(M["border"])
        self.setChildrenCollapsible(False)
        self.views, self.details = QStackedWidget(), Details(editing=True)
        self.addWidget(self.views)
        self.addWidget(self.details)
        self.setStretchFactor(0, 1)
        self.setSizes([M["cardWidth"] * 2, M["rightWidth"]])
        self.details.hide()
        self.details.dismissed.connect(self.details.hide)
        self.tabs = DocumentTabs()
        row = shell.tabs.layout()
        row.insertWidget(2, self.tabs)
        new = Button(self.tr("新建文档"), "flat", "plus", compact=True)
        new.clicked.connect(shell.create_requested)
        row.insertWidget(3, new)
        shell.editor_page, shell.editor_details = self, self.details
        shell.pages.addWidget(self)
