import json

from PySide6.QtCore import QObject, QSignalBlocker

from ..ui.components.forms import confirm
from ..ui.components.recovery import RecoveryDialog


# 每个库工作区持有一个主线程恢复控制器，先核对未决草稿，再允许打开对应正文。
class Recovery(QObject):
    # 所属的单库工作区。
    workspace: object
    # 按文档 UUID 保留仍待处理的元数据，不缓存全部正文。
    pending: dict
    # 成功取回草稿后优先恢复该份草稿的视口。
    positions: dict
    # 最后成功恢复或另存的目标文档。
    target: str | None
    # 当前预览对话框，没有待办窗口时为空。
    dialog: RecoveryDialog | None
    # 每次选择递增，旧预览不得覆盖新选择。
    generation: int
    # 用户对照过的正式版本，未成功读取时为空。
    revision: int | None
    # 写事务中不可退出所属窗口。
    resolving: bool

    # 绑定生命周期，不启动提前读取。
    def __init__(self, workspace):
        super().__init__(workspace)
        self.workspace = workspace
        self.pending, self.positions = {}, {}
        self.target = self.dialog = self.revision = None
        self.generation, self.resolving = 0, False

    # 首次打开时保留旧布局回调，直到处理完成或主动推迟。
    def start(self, drafts, restore):
        self.pending = {draft.uuid: draft for draft in drafts}
        self._show(next(iter(self.pending)), restore)

    # 推迟的文档在再次打开前仍需处理，不能被新编辑会话静默替换。
    def revisit(self, key):
        if not self.dialog:
            self._show(key, lambda: self.workspace.open(self.target or key)
                       if self.target or key not in self.pending else self.workspace.sync())

    # 异步打开模态界面，避免在任务投递槽里嵌套等待同一调度器。
    def _show(self, key, finished):
        self.target = None
        dialog = self.dialog = RecoveryDialog(self.workspace.shelf.window)
        dialog.populate(self.pending.values(), key)
        dialog.choices.currentIndexChanged.connect(self.preview)
        dialog.confirm.clicked.connect(lambda: self.resolve("restore"))
        dialog.copy.clicked.connect(lambda: self.resolve("copy"))
        dialog.discard.clicked.connect(lambda: self.resolve("discard"))

        # 先失效所有回调，再按工作区原有意图恢复有效页面。
        def dismissed(_):
            self.generation += 1
            self.dialog = None
            dialog.deleteLater()
            if not self.workspace.shelf.closed:
                finished()

        dialog.finished.connect(dismissed)
        dialog.open()
        self.preview()

    # 只在选中项加载正文。核心写入时还会检查所见版本和草稿令牌。
    def preview(self):
        self.generation += 1
        number, dialog, shelf = self.generation, self.dialog, self.workspace.shelf
        row = self.pending[dialog.choices.currentData()]
        docs = shelf.docs
        self.revision = None
        dialog.enable_actions(False)
        dialog.notice.setText(self.tr("正在读取草稿…"))
        for area in dialog.previews:
            area.clear()

        # 两栏仅显示纯文本，避免加载草稿内的任何图片或链接。
        def show(result):
            if number != self.generation:
                return
            item, text = result
            self.revision = item.revision
            conflict = self.revision != row.base_revision
            dialog.previews[0].setPlainText(item.body_md)
            dialog.previews[1].setPlainText(text)
            dialog.notice.setText(self.tr("正文在草稿之后发生了变更。请核对两栏，可另存新文档或明确应用草稿。")
                                  if conflict else self.tr("恢复后将用这份草稿更新正文。取消可留到下次处理。"))
            dialog.confirm.setText(self.tr("应用草稿") if conflict else self.tr("恢复"))
            dialog.enable_actions(True)

        # 读取失败不允许执行仍指向旧预览的命令。
        def failed(_):
            if number == self.generation:
                dialog.notice.setText(self.tr("读取失败，原草稿已保留。请重新打开。"))

        shelf.submit(self.tr("预览草稿"), lambda: (docs.get(row.uuid), docs.preview_draft(row.uuid, row.edit_token)),
                     show, failed=failed)

    # 核心成功前不移除列表项，不尝试以新版本自动重放失败的决定。
    def resolve(self, action):
        dialog, shelf, revision = self.dialog, self.workspace.shelf, self.revision
        if self.resolving or revision is None:
            return
        row = self.pending[dialog.choices.currentData()]
        if action == "restore" and revision != row.base_revision:
            if not confirm(dialog, self.tr("应用草稿？"), self.tr("应用后会覆盖左侧当前正文。"), self.tr("应用草稿")):
                return
            action = "apply"
        if action == "discard" and not confirm(dialog, self.tr("放弃草稿？"),
                                                self.tr("放弃后无法恢复这份草稿。"), self.tr("放弃")):
            return
        docs = shelf.docs
        dialog.busy = self.resolving = True
        dialog.choices.setEnabled(False)
        dialog.enable_actions(False)

        # 只有收到写事务确认才推进到下一份，并将位置交给即将创建的编辑器。
        def done(target):
            dialog.busy = self.resolving = False
            self.pending.pop(row.uuid)
            if action != "discard":
                self.target = target
                self.positions[target] = json.loads(row.viewport)
                shelf.refresh_navigation()
            if not self.pending:
                dialog.accept()
            else:
                dialog.choices.setEnabled(True)
                with QSignalBlocker(dialog.choices):
                    dialog.populate(self.pending.values(), next(iter(self.pending)))
                self.preview()

        # 失败后保留原始两栏，允许取消或重试。
        def failed(_):
            dialog.busy = self.resolving = False
            dialog.choices.setEnabled(True)
            dialog.enable_actions(True)
            dialog.notice.setText(self.tr("处理失败，草稿已保留。请检查版本或存储空间。"))

        shelf.submit(self.tr("处理草稿"),
                     lambda: docs.resolve_draft(row.uuid, row.edit_token, action, revision),
                     done, write=True, failed=failed)
