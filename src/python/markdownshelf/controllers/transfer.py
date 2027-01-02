from PySide6.QtCore import QObject

from _markdownshelf_core import Import, ImportOptions

from ..i18n import error_text
from ..jobs import JobState, Phase, QueueFull
from ..ui.pages.transfer import ImportDialog


# 窗口在主线程持有。每个模态表单一次只接受一个当前票据的结果。
class Transfers(QObject):
    # 所属书架，提供库身份、导航和同库写队列。
    shelf: object
    # 原生服务借用本库会话。
    importer: Import
    # 当前打开的表单，关闭即清空。
    dialog = None
    # 当前后台操作的票据。
    ticket = None
    # 最新一次有效预览。
    plan = None
    # 成功回调只在主线程执行。
    completed = None

    # 统一接收进度与终态，关闭窗口后不再投递。
    def __init__(self, shelf, session):
        super().__init__(shelf)
        self.shelf = shelf
        self.importer = Import(session)
        shelf.window.jobs.updated.connect(self.receive)

    # 以非阻塞方式显示窗口模态表单，避免嵌套事件循环。
    def show_import(self):
        if self.dialog:
            self.dialog.raise_()
            return
        shelf = self.shelf
        dialog = ImportDialog(shelf.window, shelf.category_box(), shelf.tags.values())
        dialog.request_scan = self.scan
        self.dialog = dialog
        dialog.finished.connect(self.close_dialog)
        dialog.open()

    # 主动撤销扫描并解除旧票据关联。
    def close_dialog(self):
        ticket, self.ticket = self.ticket, None
        if ticket:
            self.shelf.window.jobs.cancel(ticket)
        self.dialog.deleteLater()
        self.dialog = self.plan = self.completed = None

    # 工作函数只捕获值和服务，排队时显示等待状态。
    def start(self, title, work, done, write=False):
        if self.ticket:
            return
        try:
            self.ticket = self.shelf.window.jobs.submit(self.shelf.library, title, work, write=write)
        except QueueFull:
            self.dialog.status.setText(self.tr("任务队列已满，请稍后重试。"))
            return
        self.completed = done
        self.dialog.controls.setEnabled(False)
        self.dialog.confirm.setEnabled(False)
        self.dialog.status.setText(self.tr("{} · 等待执行").format(title))

    # 主线程仅更新计数，不显示原始异常或日志内容。
    def receive(self, update):
        if self.shelf.closed or update.ticket is not self.ticket or not self.dialog:
            return
        state, dialog = update.state, self.dialog
        if state in (JobState.RUNNING, JobState.CANCELLING, JobState.FINISHING):
            p = update.progress
            message = self.tr("{} · {} / {}").format(update.ticket.scope, p.done, p.total or "…")
            if state == JobState.CANCELLING:
                message = self.tr("取消中")
            elif state == JobState.FINISHING:
                message = self.tr("正在安全收尾")
            dialog.status.setText(message)
            return
        self.ticket = None
        dialog.controls.setEnabled(True)
        dialog.confirm.setEnabled(True)
        if update.error:
            dialog.status.setText(error_text(update.error.code))
        elif state == JobState.CANCELLED:
            dialog.status.setText(self.tr("已取消"))
        else:
            self.completed(update.value)

    # 重新扫描携带上一轮编辑，选项在主线程冻结。
    def scan(self):
        dialog, importer = self.dialog, self.importer
        sources = list(dialog.sources)
        options = ImportOptions(dialog.encoding.currentText(), dialog.model.overrides())
        self.plan = None

        # 原生扫描使用调度器令牌，行值转换也在后台完成。
        def work(ctx):
            plan = importer.plan(sources, options, ctx.cancel_token,
                                 lambda n, total: ctx.report(Phase.PROCESS, n, total or None))
            return plan, plan.items

        self.start(self.tr("扫描导入来源"), work, self.preview)

    # 只替换已完成的计划，逐行错误留在表格中。
    def preview(self, result):
        self.plan, rows = result
        self.dialog.model.reset_rows(rows)
        errors = sum(bool(i.error) for i in rows)
        duplicates = sum(bool(i.duplicate_of or i.matches) for i in rows)
        self.dialog.status.setText(self.tr("共 {} 项 · 重复 {} 项 · 读取失败 {} 项。双击标题修改，选择多行可批量处理。")
                                   .format(len(rows), duplicates, errors))
