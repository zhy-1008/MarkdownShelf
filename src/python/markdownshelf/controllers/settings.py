from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QDesktopServices

from _markdownshelf_core import SortSpec

from ..app.diagnostics import Event, Level, new_operation_id
from ..ui.pages.settings import SettingsPage


# 当前库的设置控制器。全局字段通过共享配置锁合并，库设置仅经同库后台队列发布。
class Settings(QObject):
    # 宿主控制器拥有队列、书架、工作区和本对象。
    shelf: object
    # 应用共享的全局配置及主题发布者。
    themes: object
    # 本库的只读名称和结构版本。
    info: object
    # 首次进入时才创建预览和快捷键列表。
    page: SettingsPage | None = None
    # 上一次成功读取或提交的库级字段和方向。
    saved: tuple | None = None
    # 最近一次已处理的侧栏偏好，用来区分本次字段变化和其它配置通知。
    sides: dict
    # 从请求发出至终态前不并发读写同一组控件。
    busy = False

    # 绑定导航和日志等级，视图尚未创建也响应跨进程配置通知。
    def __init__(self, shelf, themes, info):
        super().__init__(shelf)
        self.shelf, self.themes, self.info = shelf, themes, info
        self.sides = {key: themes.preferences.get(key) for key in shelf.initial_sides}
        shelf.page.nav.settings.clicked.connect(self.show)
        themes.preferences_changed.connect(self.refresh)
        self.refresh(themes.preferences)

    # 独立页面暂时隐藏书架布局，不销毁原有标签、控件或未保存编辑。
    def show(self):
        shelf, shell = self.shelf, self.shelf.page
        if not shelf.workspace.leave():
            return
        shelf.workspace.invalidate()
        shelf._remember_widths()
        if not self.page:
            self.page = SettingsPage(shell.fields, self.info)
            self.page.hide()
            shell.layout().addWidget(self.page)
            self.page.back.connect(self.back)
            self.page.change.connect(self.change)
            self.page.sort.connect(self.sort)
            self.page.logs.connect(self.open_logs)
        self.page.warning.hide()
        shell.outer.hide()
        self.page.show()
        shelf.count.hide()
        shelf.window.set_editing(True)
        self.refresh(self.themes.preferences)
        if not self.busy:
            self._order()
        self.page.entries[self.page.pages.currentIndex()].setFocus()

    # 退出时重新读取有效排序，使用原书架锚点，不覆盖显式的分类偏好。
    def back(self):
        shelf, shell = self.shelf, self.shelf.page
        self.page.hide()
        shell.outer.show()
        if shell.pages.currentWidget() == shell.inner:
            shelf.initial = shelf.snapshot()
            shelf.navigate(shelf.scope, remember=False)
        else:
            shelf.home()
        shelf.window.set_editing(shelf.workspace.active())
        if shell.nav.isVisible():
            shell.nav.settings.setFocus()
        else:
            shell.switches[0].setFocus()

    # 日志仍使用原有白名单，调试开关只改变阈值。刷新只回填控件，不提交写入。
    def refresh(self, data):
        logger = self.shelf.window.logger
        if logger:
            logger.set_level(Level.DEBUG if data.get("debug_log", False) else Level.INFO)
        for key in self.sides:
            if key in data and self.sides[key] != data[key]:
                self._side(key, data[key])
                self.sides[key] = data[key]
        page = self.page
        if not page:
            return
        page.themes[self.themes.current.theme_id].setChecked(True)
        page.default.setCurrentIndex(page.default.findData(data.get("default_view", "grid")))
        page.switches["debug_log"].setEnabled(bool(logger))
        page.switches["debug_log"].setChecked(bool(logger) and data.get("debug_log", False))
        page.switches["autosave"].setChecked(self.themes.autosave)
        page.numbers["autosave_seconds"].setEnabled(self.themes.autosave)
        for i, side in enumerate(("left", "right")):
            pane = (self.shelf.page.nav, self.shelf.page.details)[i]
            page.switches[side + "_visible"].setChecked(not pane.isHidden())
            page.show_number(side + "_width", self.shelf.widths[i])
        page.show_number("autosave_seconds", data.get("autosave_seconds", 10))

    # 字段写入失败立即恢复控件，失败的全局值不传播到编辑器。
    def change(self, key, value):
        self.page.warning.hide()
        try:
            self.themes.update(**{key: value})
        except (OSError, ValueError):
            self.refresh(self.themes.preferences)
            self.warn(self.tr("未能保存设置。请检查配置目录权限后重试。"))
            return
        if key in self.sides and self.shelf._sides()[key] != value:
            self._side(key, value)
        logger = self.shelf.window.logger
        if logger:
            logger.record(Event.OPERATION_COMPLETED, op_id=new_operation_id(), level=Level.DEBUG)
        self.refresh(self.themes.preferences)

    # 侧栏的显隐与宽度独立更新，明确调整右侧时同步本库工作区的大纲栏。
    def _side(self, key, value):
        shelf = self.shelf
        shell, ws = shelf.page, shelf.workspace
        left = key.startswith("left")
        pane = shell.nav if left else shell.details
        if key.endswith("visible"):
            pane.setVisible(value)
            if not left:
                ws.page.sidebar.setVisible(value)
        else:
            shelf.widths[0 if left else 1] = value
            if left:
                shell.outer.setSizes([value, max(1, shell.outer.width() - value)])
            else:
                ws.side_width = value
                for split in (shell.inner, ws.page.splitter):
                    split.setSizes([max(1, split.width() - value), value])
        shelf.initial_sides[key] = value

    # 激活组合框才触发，未取得默认值之前不能写入。
    def sort(self, field, direction):
        if not self.busy and self.saved and self.saved != (field, direction):
            self._order(SortSpec(field, direction))

    # 沿用库默认排序事务，保存前不发布成功。回滚后恢复两个关联控件。
    def _order(self, change=None):
        service = self.shelf.settings
        self.busy = True
        self.page.warning.hide()

        # 先重置两个字段再启用控件，禁止半套结果成为下一次操作的输入。
        def fill():
            for i, widget in enumerate((self.page.order, self.page.direction)):
                widget.setEnabled(not self.busy and self.saved is not None)
                widget.setCurrentIndex(widget.findData(self.saved[i]) if self.saved else -1)

        # 排序提交后只重读仍可见的书架，保留当前范围和滚动锚点。
        def done(spec):
            self.saved = spec.field, spec.direction
            self.busy = False
            fill()
            if change and self.shelf.page.inner.isVisible():
                self.shelf.initial = self.shelf.snapshot()
                self.shelf._load()

        # 异常或取消不把用户尚未提交的选择显示成已保存值。
        def failed(error):
            self.busy = False
            fill()
            self.warn(self.tr("文档库排序未更新，请重试。"))

        fill()
        if change:
            self.shelf.submit(self.tr("保存默认排序"), lambda: service.set_default_sort(change), done,
                              write=True, failed=failed)
        else:
            self.shelf.submit(self.tr("读取默认排序"), service.get_shelf_sort, done, failed=failed)

    # 无论用户是否已经离开本页，失败原因都能在窗口内看到。
    def warn(self, text):
        if self.page.isVisible():
            self.page.warning.setText(text)
            self.page.warning.show()
        else:
            self.shelf.window.statusBar().showMessage(text)

    # 只允许打开实际日志器指定的本地目录，路径不可用时留在设置页。
    def open_logs(self):
        logger = self.shelf.window.logger
        if not logger or not logger.directory.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(logger.directory))):
            self.warn(self.tr("日志目录不可用，请检查本机目录权限。"))
