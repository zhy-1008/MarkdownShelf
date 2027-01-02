from PySide6.QtCore import QObject

from _markdownshelf_core import Export, ExportScope, Import, ImportOptions, ImportResolution

from ..i18n import error_text
from ..jobs import JobState, Phase, QueueFull
from ..ui.pages.transfer import ExportDialog, ImportDialog


# 窗口在主线程持有。每个模态表单一次只接受一个当前票据的结果。
class Transfers(QObject):
    # 所属书架，提供库身份、导航和同库写队列。
    shelf: object
    # 原生服务借用本库会话。
    importer: Import
    # 复用同一库的四范围导出服务。
    exporter: Export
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
        self.exporter = Export(session)
        shelf.window.jobs.updated.connect(self.receive)

    # 以非阻塞方式显示窗口模态表单，避免嵌套事件循环。
    def show_import(self):
        if self.dialog:
            self.dialog.raise_()
            return
        shelf = self.shelf
        dialog = ImportDialog(shelf.window, shelf.category_box(), shelf.tags.values())
        dialog.request_scan = self.scan
        dialog.submit = self.commit
        self.dialog = dialog
        dialog.finished.connect(self.close_dialog)
        dialog.open()

    # 四个入口在进入选择器前就锁定范围，用户取消目录选择时没有作业。
    def show_export(self, kind, uuids=(), category=None, epoch=None):
        if self.dialog:
            self.dialog.raise_()
            return
        scope = ExportScope(kind, list(uuids), category, epoch)
        titles = {"single": self.tr("导出文档"), "selected": self.tr("导出所选文档"),
                  "category": self.tr("导出分类及子分类"), "all": self.tr("导出整库")}
        dialog = ExportDialog(self.shelf.window, titles[kind])
        self.dialog = dialog
        dialog.submit = self.export
        dialog.preview = lambda folder: self.preview_export(scope, folder)
        dialog.finished.connect(self.close_dialog)
        dialog.open()
        dialog.choose()

    # 变更目标立即使旧计划失效，预览仅读取正式版本。
    def preview_export(self, scope, folder):
        dialog, service = self.dialog, self.exporter
        self.plan = None
        dialog.listing.clear()

        # 预先生成用于呈现的路径文本，不把数据库连接传回主线程。
        def prepare(ctx):
            plan = service.plan(scope, folder, ctx.cancel_token)
            entries = plan.entries
            return plan, len(entries), "\n".join(str(entry.path) for entry in entries)

        # 即使范围没有文档也能改选目录或关闭。
        def display(value):
            self.plan, count, text = value
            dialog.confirm.setEnabled(bool(count))
            dialog.listing.setPlainText(text)
            dialog.status.setText(self.tr("共 {} 篇 · 新建目录 {}").format(count, self.plan.destination)
                                  if count else self.tr("范围内没有可导出的文档。"))

        self.start(self.tr("预览导出目录"), prepare, display)

    # 只有已交付的预览才能发布，发布点由核心和取消令牌竞争。
    def export(self):
        plan, service = self.plan, self.exporter
        if not plan or self.ticket:
            return

        # 结果保留完整导出目录，用户可复制到文件管理器。
        def done(report):
            self.finish(report, self.tr("已导出 {} 篇 · {} 张图片 · {} 条警告")
                        .format(report.committed, report.images, len(report.image_issues) + len(report.link_issues)))
            self.dialog.report.moveCursor(self.dialog.report.textCursor().MoveOperation.Start)
            self.dialog.report.insertPlainText(str(plan.destination) + "\n")

        self.start(self.tr("导出 Markdown"), lambda ctx: service.run(plan, ctx.cancel_token, ctx.transfer_progress), done)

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
        self.dialog.stop = self.cancel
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
        self.ticket = dialog.stop = None
        dialog.controls.setEnabled(True)
        dialog.confirm.setEnabled(self.plan is not None)
        if update.error:
            message = {
                "content.stale_selection": self.tr("范围已变化，请重新选择并预览。"),
                "export.stale": self.tr("来源或目标已变化，请重新预览。"),
                "export.library": self.tr("请选择文档库之外的目标目录。"),
                "export.long_path": self.tr("输出路径过长，请选择较短的目标目录。"),
                "export.io": self.tr("无法写入或目标已被占用，请重新选择目录。"),
            }.get(update.error.message_key, error_text(update.error.code))
            dialog.status.setText(message)
            if isinstance(dialog, ExportDialog):
                self.plan = None
                dialog.confirm.setEnabled(False)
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
        self.dialog.confirm.setEnabled(len(rows) > errors)
        images = self.plan.images
        self.dialog.images.setVisible(bool(images))
        self.dialog.images.setPlainText(self.tr("将尝试读取以下本地图片（含外部目录）") + "\n" + "\n".join(map(str, images)))
        self.dialog.status.setText(self.tr("共 {} 项 · 重复 {} 项 · 失败 {} 项 · 预计分析 {} 条链接。双击标题修改，多选可批量处理。")
                                   .format(len(rows), duplicates, errors, self.plan.links))

    # 取消请求不会撤销已经落盘的组。
    def cancel(self):
        if not self.shelf.window.jobs.cancel(self.ticket):
            self.dialog.status.setText(self.tr("正在安全收尾"))

    # 异步执行前验证逐行最终标题，并让已打开的更新目标经过工作区的保存保护。
    def commit(self):
        dialog, plan, importer = self.dialog, self.plan, self.importer
        if not plan or self.ticket:
            return
        model, choices, updates = dialog.model, [], set()
        for index, item in enumerate(model.rows):
            action = model.action(item)
            title, valid = model.final(item)
            if not valid:
                dialog.table.selectRow(index)
                dialog.status.setText(title)
                return
            target = model.targets.get(item.candidate_id) if action != "create" else None
            if action == "update":
                if target.uuid in updates:
                    dialog.status.setText(self.tr("多行不能同时更新同一篇文档。"))
                    return
                updates.add(target.uuid)
            choices.append(ImportResolution(item.candidate_id, action, target.uuid if target else None,
                                            target.revision if target else None, model.edits.get(item.candidate_id)))
        workspace = self.shelf.workspace
        if updates:
            workspace.invalidate()
            workspace.remove(updates)
            if updates.intersection(workspace.tabs):
                dialog.status.setText(self.tr("已保留打开的文档，请处理未保存编辑后重试。"))
                return
        category = dialog.category.currentData()
        tags = [a.data() for a in dialog.tags.actions() if a.isChecked()]

        # 进度与取消竞争时仍须取回已提交的组报告。
        def work(ctx):
            return importer.commit(plan, choices, category, tags, ctx.cancel_token, ctx.transfer_progress)

        self.start(self.tr("导入文档"), work, self.imported, True)

    # 仅已提交的事务参与链接与图片汇总。
    def imported(self, report):
        if report.committed:
            self.shelf.refresh_navigation()
            if self.shelf.search.active():
                self.shelf.search.request()
        self.finish(report, self.tr("已导入 {} 篇 · 已转换 {} 条链接 · 已改写 {} 张图片")
                    .format(report.committed, report.link_summary["converted"], report.images))

    # 状态与原因使用本地化文本，详细路径只出现在可复制的表单中。
    def finish(self, report, summary):
        items = report.items
        states = {"committed": self.tr("已完成"), "skipped": self.tr("已跳过"),
                  "failed": self.tr("失败"), "cancelled": self.tr("未提交")}
        if report.cancelled:
            summary = self.tr("已取消 · ") + summary
        if report.cleanup_pending:
            summary += self.tr(" · 暂存清理待重试")
        lines = []
        for key, title in states.items():
            if key != "committed":
                summary += f" · {title} {sum(i.status == key for i in items)}"
        if isinstance(self.dialog, ImportDialog):
            s = report.link_summary
            lines.append(self.tr("无法识别 {} · 目标不存在 {} · 格式不支持 {} · 已有效 {} · 原样保留合计 {}")
                         .format(s["unrecognized"], s["target_missing"], s["unsupported_format"],
                                 s["already_valid"], s["retained_original"]))
        for issue in report.link_issues + report.image_issues:
            lines.append(f"{issue.source_path} ({issue.line}, {issue.column})  {self.reason(issue.reason)}  {issue.address}")
        for item in items:
            status = states[item.status]
            if item.rolled_back:
                status += self.tr("（已回滚）")
            lines.append(f"{status}  {item.path}  {self.reason(item.reason)}")
        self.dialog.show_report(summary, lines)

    # 核心返回固定消息键，未识别的失败使用安全提示。
    def reason(self, key):
        if not key:
            return ""
        return {
            "link.outside": self.tr("链接目标不在导出范围"),
            "link.unrecognized": self.tr("无法唯一识别链接"), "link.already_valid": self.tr("内部链接已有效"),
            "link.unsupported_format": self.tr("不支持的链接格式"), "link.target_missing": self.tr("链接目标不存在"),
            "image.missing": self.tr("找不到本地图片"), "image.offline": self.tr("离线保留外部图片"),
            "image.location": self.tr("图片位置不受支持"), "image.size": self.tr("图片超出大小限制"),
            "image.invalid": self.tr("图片格式无效或不受支持"), "image.read": self.tr("无法读取图片"),
            "import.changed": self.tr("来源已改变，请重新预览"), "import.read": self.tr("无法读取来源"),
            "import.encoding": self.tr("编码无效"), "document.invalid_body": self.tr("无法解码正文"),
            "document.revision_conflict": self.tr("目标版本已改变，请重新预览"),
            "category.not_found": self.tr("分类已失效"), "tag.not_found": self.tr("标签已失效"),
        }.get(key, self.tr("处理失败，请检查来源与目标后重试。"))
