from PySide6.QtCore import QObject

from ..i18n import error_text
from ..models.shelf import Scope
from ..ui.pages.tags import TagsPage, choose_target
from ..ui.components.forms import ask_name, confirm


# 单库标签控制器只在主线程呈现确认和结果，事务借用书架的同库队列。
class TagController(QObject):
    # 书架持有服务、导航和任务表。
    shelf: object
    # 同窗口中的独立页面。
    page: TagsPage
    # 当前操作序号，过期预览不得打开确认框。
    generation: int
    # 刷新后应聚焦的目标 UUID。
    focus_key: str | None
    # 提交成功但读取失败时，下次进入必须重新向核心取数。
    retry: bool
    # 写事务完成并重新读回之前禁止重复提交。
    writing: bool
    # 页面是否需要用最新数据重建。
    dirty: bool

    # 初始不构造整套标签行，首次访问或返回管理页时才填充。
    def __init__(self, shelf):
        super().__init__(shelf)
        self.shelf = shelf
        self.page = TagsPage()
        self.generation, self.focus_key, self.dirty = 0, None, True
        self.retry = self.writing = False
        shelf.page.pages.addWidget(self.page)
        shelf.page.nav.manage_button.setEnabled(True)
        shelf.page.nav.manage.connect(self.show)
        shelf.taxonomy_changed.connect(self._refresh)
        self.page.activated.connect(lambda key: shelf.navigate(Scope("tag", key)))
        self.page.requested.connect(self.request)
        shelf.page.pages.currentChanged.connect(self._changed)

    # 切出页面即作废尚未确认的操作，已进入事务的写入仍需完整交付。
    def _changed(self, index):
        self.generation += 1
        if self.page.isVisible():
            self.page.setEnabled(not self.writing)

    # 打开时清除侧栏的虚拟选中，禁用与本页无关的属性开关。
    def show(self):
        shell = self.shelf.page
        shell.pages.setCurrentWidget(self.page)
        shell.switches[1].setEnabled(False)
        shell.nav.select(None)
        self.shelf.count.hide()
        if self.retry:
            self.shelf.refresh_navigation(failed=self._refresh_failed)
        elif self.dirty:
            self._refresh()
        self.page.create.setFocus()

    # 只显示当前库最新已提交版本，不以预览计数推算合并后的行数。
    def _refresh(self):
        self.dirty, self.retry, self.writing = True, False, False
        if self.shelf.page.pages.currentWidget() != self.page:
            return
        self.page.populate(self.shelf.tags.values())
        self.page.setEnabled(True)
        self.dirty = False
        if self.focus_key in self.page.rows:
            self.page.rows[self.focus_key]["name"].setFocus()
        else:
            self.page.create.setFocus()
        self.focus_key = None

    # 失败或取消保留原行、筛选及计数，只更新状态说明。
    def _failed(self, error):
        self.writing = False
        self.page.setEnabled(True)
        if not error:
            self.page.message(self.tr("操作已取消"))
            return
        message = {
            "tag.name_conflict": self.tr("标签名已存在，请使用其他名称。"),
            "content.stale_selection": self.tr("文档库已更改，请重新预览后再确认。"),
            "tag.not_found": self.tr("标签已不存在，请重新选择。"),
        }.get(error.message_key, error_text(error.code))
        self.page.message(message, error=True)

    # 所有写入共用结果处理，成功后通过导航的版本化读取同时刷新侧栏和管理行。
    def _write(self, title, action):
        self.writing = True
        self.page.setEnabled(False)
        self.shelf.submit(title, action, self._saved, write=True, failed=self._failed)

    # 用服务返回的保留标识修正浏览范围及历史，删除最后的有效标签后回首页。
    def _saved(self, result):
        shelf = self.shelf
        removed = getattr(result, "removed_uuid", None)
        self.focus_key = getattr(result, "uuid", None)
        message = self.tr("标签已保存")
        if removed:
            target = result.retained_uuid
            self.focus_key = target
            before = Scope("tag", removed)
            after = Scope("tag", target) if target else Scope()
            shelf.history = [after if item == before else item for item in shelf.history]
            if shelf.scope == before:
                shelf.scope = after
            if shelf.displayed == before:
                shelf.displayed = after
            shelf.temporary.pop(before, None)
            message = self.tr("已合并标签") if target else self.tr("已删除标签并清除相关筛选")
            message += self.tr("，影响活跃文档 {} 篇、回收站文档 {} 篇。").format(
                result.active_documents, result.trashed_documents)
        self.page.message(message)
        shelf.refresh_navigation(failed=self._refresh_failed)

    # 已提交后的刷新失败必须明确提示，允许重读，不能把已写入操作当作失败重放。
    def _refresh_failed(self, error):
        self.page.setEnabled(True)
        self.page.message(self.tr("标签已保存，列表刷新失败。请重新进入管理标签。"), error=True)
        self.writing = False
        self.dirty = self.retry = True

    # 以明确的来源和目标 UUID 请求预览，文本输入不在界面自行折叠或去重。
    def request(self, action, key):
        service, tags = self.shelf.taxonomy, self.shelf.tags
        source = tags.get(key)
        if self.writing or not self.page.isEnabled() or (action != "create" and not source):
            return
        self.generation += 1
        number = self.generation
        if action in ("create", "rename"):
            title = self.tr("创建标签") if not source else self.tr("重命名")
            name = ask_name(self.page, title, self.tr("标签名称"), source.name if source else "")
            if name:
                self._write(title, lambda: service.rename_tag(key, name) if source else service.create_tag(name))
            return
        target = None
        if action == "merge":
            target = choose_target(self.page, source, tags.values())
            if not target or target == key or target not in tags:
                return
        elif action != "delete":
            return
        self.page.setEnabled(False)

        # 页面离开、后续请求或库关闭都会使未确认的预览失效。
        def preview(value):
            self.page.setEnabled(not self.writing)
            if number != self.generation or self.shelf.page.pages.currentWidget() != self.page:
                return
            details = self.tr("影响活跃文档 {} 篇、回收站文档 {} 篇。").format(
                value.active_documents, value.trashed_documents)
            if target:
                title = self.tr("合并标签")
                message = self.tr("将“{}”合并到“{}”。保留目标显示名和 UUID，重复关联只保留一份。").format(
                    source.name, tags[target].name)
            else:
                title = self.tr("删除标签")
                message = self.tr("删除“{}”及其全部关联。文档正文和分类不变，仍可编辑或从回收站恢复。").format(source.name)
            if confirm(self.page, title, message + "\n\n" + details, title):
                self._write(title, lambda: service.merge_tags(key, target, value.content_epoch)
                            if target else service.delete_tag(key, value.content_epoch))

        self.shelf.submit(self.tr("预览标签影响"), lambda: service.preview_merge_tags(key, target)
                          if target else service.preview_delete_tag(key), preview, failed=self._failed)
