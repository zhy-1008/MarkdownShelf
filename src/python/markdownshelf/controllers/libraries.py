import sys
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QObject, QProcess
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QFileDialog, QMessageBox

from _markdownshelf_core import Library, LibraryError

from ..app.instance import LibraryInstance
from ..app.registry import Entry, IdentityConflict, LibraryRegistry
from ..i18n import error_text
from ..jobs.search import maintain_index
from ..ui.components.base import Button, menu
from ..ui.pages.welcome import CreateLibrary, Welcome


# 已经持有库的窗口只传递启动参数，子进程重新校验身份并建立独立事件循环。
def launch(root: Path, expected: str | None) -> bool:
    args = [] if getattr(sys, "frozen", False) else ["-m", "markdownshelf"]
    args.extend(["--library", str(root)])
    if expected:
        args.extend(["--expected-uuid", expected])
    ok, _ = QProcess.startDetached(sys.executable, args)
    return ok


# 每进程主窗口的导航控制器，持有至多一份库会话，退出时先关任务再关会话。
class Libraries(QObject):
    # 窗口负责实际页面和主线程调度。
    window: object
    # 程序路径决定便携配置目录。
    executable: Path
    # 进程内统一主题服务。
    themes: object
    # 空值代表尚未打开库，不能提交业务任务。
    owner: LibraryInstance | None
    # 成功激活另一进程时当前启动实例直接退出。
    forwarded: bool
    # 最近一次操作是否失败，供命令行冒烟测试检查。
    failed: bool

    # 建立窗口级打开命令；注册表的文件访问延迟到实际操作。
    def __init__(self, window, executable, themes):
        super().__init__(window)
        self.window, self.executable, self.themes = window, executable, themes
        self.owner = None
        self.forwarded = self.failed = False
        QShortcut(QKeySequence.StandardKey.Open, window, activated=self.choose)

    # 仅展示固定错误，避免暴露底层异常。
    def _error(self, error):
        self.failed = True
        reason = {
            "library.target_not_empty": self.tr("目标文件夹非空，请更换名称或位置"),
            "library.invalid_name": self.tr("名称不符合 Windows 文件夹命名规则"),
        }.get(getattr(error, "message_key", ""), error_text(getattr(error, "code", "IoError")))
        if isinstance(error, IdentityConflict):
            reason = self.tr("文档库身份冲突，请确认主库位置")
        self.window.statusBar().showMessage(reason + "。")

    # 无库或启动失败一律保留重新选择的入口，首次启动按成功登记顺序恢复。
    def start(self, args: list[str]):
        entries = []
        try:
            if "--smoke-test" not in args or "--library" in args:
                entries = LibraryRegistry(self.executable).recent()
            if "--library" in args:
                expected = args[args.index("--expected-uuid") + 1] if "--expected-uuid" in args else None
                self.open(Path(args[args.index("--library") + 1]).absolute(), expected)
            elif entries and "--welcome" not in args:
                self.recent(entries[0])
        except (OSError, IndexError, ValueError) as error:
            self._error(error)
        if not self.owner and not self.forwarded:
            page = Welcome(self.themes, entries)
            page.create_requested.connect(self.create)
            page.open_requested.connect(self.choose)
            page.recent_requested.connect(self.recent)
            self.window.setCentralWidget(page)

    # 在点击时重新检查路径，失联或被替换的旧条目不得静默变成另一库。
    def recent(self, entry: Entry):
        self.open(entry.root, entry.library_uuid)

    # 显式选择才允许改选主库，取消时不打开或写登记。
    def choose(self):
        if path := QFileDialog.getExistingDirectory(self.window, self.tr("打开已有文档库")):
            self.open(Path(path), manual=True)

    # 表单确认后经核心原子建库。后续开库失败不删除已发布的完整目录。
    def create(self):
        form = CreateLibrary(self.window)
        if form.exec():
            self.create_at(Path(form.folder.text()), form.name.text())
        form.deleteLater()

    # 只把从真实创建结果取得的路径和 UUID 交给后续打开流程。
    def create_at(self, parent: Path, name: str):
        try:
            info = Library.create(parent, name)
            self.open(info.root, info.library_uuid)
        except (OSError, LibraryError, ValueError) as error:
            self._error(error)

    # 本窗口已开库时，同目录恢复前台，其他目录交给单独进程。
    def open(self, root: Path, expected=None, *, manual=False):
        self.failed = False
        try:
            if self.owner:
                info = self.owner.session.info
                if root.samefile(info.root):
                    if expected and expected != info.library_uuid:
                        raise IdentityConflict
                    self.window.activate_library()
                elif not launch(root, expected):
                    raise OSError
                return
            registry = LibraryRegistry(self.executable)
            try:
                self.owner = LibraryInstance.start(registry, root, expected)
            except IdentityConflict as conflict:
                if not manual or str(conflict) not in ("registry.copy", "registry.path_reused"):
                    raise
                result = QMessageBox.question(
                    self.window, self.tr("文档库身份冲突"),
                    self.tr("所选路径与已登记的库冲突。要将所选文件夹登记为主库吗？原文件不会被删除。"),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
                if result != QMessageBox.StandardButton.Yes:
                    return
                self.owner = LibraryInstance.start(registry, root, expected, choose_primary=True)
        except (IdentityConflict, OSError, LibraryError, ValueError) as error:
            self._error(error)
            return
        if self.owner is None:
            self.forwarded = True
            self.window.close()
            return
        self.owner.activate.connect(self.window.activate_library)
        info = self.owner.session.info
        self.window.setWindowTitle(f"{info.display_name} · MarkdownShelf")
        self.window.jobs.submit(UUID(info.library_uuid), self.tr("搜索索引"), maintain_index(self.owner.session))
        self._workspace(info)

    # 库按钮按展开时的最新登记构建菜单，保留当前实例的会话。
    def library_button(self, name: str):
        button = Button(name, "nav", "library")
        popup = menu(button, self.tr("文档库"))
        button.setMenu(popup)

        # 其他窗口可能在运行期间创建或移动库，禁止缓存启动时的旧列表。
        def populate():
            popup.clear()
            popup.addAction(self.tr("创建新文档库"), self.create)
            popup.addAction(self.tr("打开已有文档库"), self.choose)
            try:
                popup.addSeparator()
                for item in LibraryRegistry(self.executable).recent():
                    action = popup.addAction(item.display_name.replace("&", "&&"))
                    action.setToolTip(str(item.root))
                    action.triggered.connect(lambda _, entry=item: self.recent(entry))
            except OSError as error:
                self._error(error)

        popup.aboutToShow.connect(populate)
        return button

    # 登记成功后替换欢迎页，工作区只接收活动库的可视入口。
    def _workspace(self, info):
        button = self.library_button(info.display_name)
        from ..ui.components.base import bar
        from ..ui.pages.welcome import ThemeButton
        panel = bar(self.tr("文档库"), True)
        panel.layout().addWidget(button)
        panel.layout().addStretch()
        panel.layout().addWidget(ThemeButton(self.themes))
        self.window.setCentralWidget(panel)

    # 阻断迟到回调，再交还本地端点和独占租约。
    def close(self):
        self.window.jobs.close()
        if self.owner:
            self.owner.close()
            self.owner = None
