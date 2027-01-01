import json
from collections import deque
from uuid import uuid4

from PySide6.QtCore import QEventLoop, QObject, QTimer, Qt, Signal

from _markdownshelf_core import EditToken

from ..i18n import error_text


# 每次打开单独分配一个写入会话，主线程管理计时及回执，工作线程只借用服务和值。
class SaveSession(QObject):
    # 仅在本篇已没有排队或在途的正式写入时触发。
    settled = Signal()
    # 此会话所属工作区，用于提交任务和更新标签。
    workspace: object
    # 关联的 Web 缓冲，关页前必须结清写入。
    bridge: object
    # 稳定的文档 UUID。
    key: str
    # 关闭重开同篇时更换，拒收旧回执。
    identity: str
    # 仅由数据库读取和成功确认推进的正式版本。
    revision: int
    # 从最近一次输入开始的正式防抖时钟。
    timer: QTimer
    # 当前已送入写队列的序号，空闲时为空。
    writing: int | None
    # 各个手动保存屏障以及最新的普通快照，元素为序号、正文和原因。
    pending: deque
    # 持续展示至重试成功的中文错误。
    failure: str
    # 从首次脏编辑启动，后续输入不重置三秒周期。
    protection: QTimer
    # 最近已确认持久化的草稿序号。
    protected: int
    # 唯一在途的草稿序号，空闲时为空。
    drafting: int | None
    # 切页等明确请求遇到旧草稿在途时，完成后补交最新一份。
    again: bool
    # 草稿失败单独提示，不得覆盖正式提交的错误。
    draft_error: str
    # 当前编辑作业持有的图片凭据，覆盖撤销栈的寿命。
    leases: set[str]
    # 是否曾经提交图片任务，决定关页时是否释放作业。
    images_used = False

    # 新页从首次加载的版本开始，不使用后续属性查询里的版本覆盖它。
    def __init__(self, workspace, bridge, item):
        super().__init__(bridge)
        self.workspace, self.bridge, self.key = workspace, bridge, item.uuid
        self.revision, self.identity = item.revision, str(uuid4())
        self.leases = set()
        self.images_used = "shelf-asset://" in bridge.markdown
        self.pending, self.writing, self.failure = deque(), None, ""
        self.timer = QTimer(self, singleShot=True, interval=workspace.themes.preferences.get("autosave_seconds", 10) * 1000)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.automatic)
        self.protected, self.drafting, self.again, self.draft_error = 0, None, False, ""
        self.protection = QTimer(self, interval=3000)
        self.protection.timeout.connect(self.checkpoint)
        bridge.edited.connect(self.changed)

    # 连续输入推迟正式写入；旧失败在新内容得到实际确认前仍然可见。
    def changed(self, seq):
        if not self.protection.isActive():
            self.protection.start()
        if self.workspace.autosave:
            self.timer.start()
        self.workspace.describe(self.key)

    # 周期任务只使用已经校验的内存缓冲，输入法尚未提交的文字留到下一次。
    def checkpoint(self):
        if not self.workspace.waiting:
            self.draft()

    # 同一篇最多排一份草稿，序号已确认时不反复写库，也不改变正式保存标志。
    def draft(self):
        seq = self.bridge.edit_seq
        if not self.bridge.dirty or seq <= self.protected:
            return
        if self.drafting is not None:
            self.again = seq > self.drafting
            return
        self.drafting = seq
        key, base, token = self.key, self.revision, EditToken(self.identity, seq)
        body, position = self.bridge.markdown, json.dumps(self.bridge.viewport)
        shelf = self.workspace.shelf
        docs = shelf.docs
        leases = list(self.leases)
        shelf.submit(self.tr("保护草稿"), lambda: docs.put_draft(key, base, token, body, position, leases),
                     self._protected, write=True, failed=self._unprotected)

    # 迟到的旧草稿由核心序号条件忽略，后来的输入仍可继续保护。
    def _protected(self, written):
        self.protected = self.drafting
        self.draft_error = ""
        self._finish_draft()

    # 故障不冒充正式保存失败，保留缓冲和时钟以便重试。
    def _unprotected(self, error):
        if self.bridge.dirty:
            self.draft_error = self.tr("草稿保护失败，修改仍在编辑区。")
        self._finish_draft()

    # 有明确的后续请求则立即接续，否则通知关闭屏障。
    def _finish_draft(self):
        self.drafting = None
        if self.again:
            self.again = False
            self.draft()
        self.workspace.describe(self.key)
        if self.writing is None and self.drafting is None:
            self.settled.emit()

    # 正在刷新或关闭时延后，不能让计时器抢走显式请求的刷新号。
    def automatic(self):
        if not self.workspace.autosave or not self.bridge.dirty:
            return
        if self.workspace.waiting:
            self.timer.start()
        elif self.workspace.collect(self):
            self.commit("auto")

    # 只接收已刷新的缓冲。相同序号复用，普通等待项可以由更新快照替代。
    def commit(self, reason):
        self.timer.stop()
        seq = self.bridge.edit_seq
        if not self.bridge.dirty or seq == self.writing:
            return
        if self.pending:
            last, _, kind = self.pending[-1]
            if last == seq and kind != "auto":
                return
            if kind == "auto":
                self.pending.pop()
        self.pending.append((seq, self.bridge.markdown, reason))
        if self.writing is None:
            self._next()

    # 直到前一笔提交返回才绑定下一笔的预期版本，后台不读取任何 Qt 对象。
    def _next(self):
        seq, text, reason = self.pending.popleft()
        shelf = self.workspace.shelf
        docs, key, revision = shelf.docs, self.key, self.revision
        token = EditToken(self.identity, seq)
        self.writing = seq
        self.workspace.describe(key)
        leases = list(self.leases)
        shelf.submit(self.tr("保存文档"), lambda: docs.save(key, revision, text, reason, token, asset_leases=leases),
                     self._saved, write=True, failed=self._failed)

    # 以文档、编辑会话、在途序号和预期版本共同验证，旧确认不能清掉后续输入。
    def _saved(self, result):
        if (result.uuid != self.key or result.edit_token.edit_session_id != self.identity
                or result.edit_token.edit_seq != self.writing or result.revision != self.revision + 1):
            self._failed(None)
            return
        self.revision = result.revision
        self.bridge.saved_seq = self.writing
        self.writing, self.failure = None, ""
        if not self.bridge.dirty:
            self.protection.stop()
            self.draft_error = ""
        self.workspace.saved(result)
        if self.pending:
            self._next()
        else:
            self.workspace.describe(self.key)
            if self.drafting is None:
                self.settled.emit()

    # 错误时不盲目覆盖或重放；保留当前内存原文并允许用最新内容重试。
    def _failed(self, error):
        self.pending.clear()
        self.writing = None
        reason = error_text(error.code) if error else self.tr("写入取消或队列已满")
        self.failure = self.tr("保存失败，{}。编辑内容已保留。").format(reason)
        self.draft()
        self.workspace.describe(self.key)
        if self.drafting is None:
            self.settled.emit()

    # 显式关页屏障只泵送非输入事件。超时保留页面与在途任务，继续接收最终结果。
    def drain(self):
        if self.writing is not None or self.drafting is not None:
            loop = QEventLoop()
            timer = QTimer(singleShot=True, interval=10_000)
            timer.timeout.connect(loop.quit)
            self.settled.connect(loop.quit)
            timer.start()
            loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            timer.stop()
            self.settled.disconnect(loop.quit)
        return self.writing is None and self.drafting is None
