from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit

from test_shelf import desktop


# 两次模拟真实编辑器输入，最后一行不按回车直接点按钮。
def edit_title(qtbot, dialog, row, title):
    index = dialog.model.index(row, 1)
    dialog.table.setCurrentIndex(index)
    dialog.table.edit(index)
    editor = next(w for w in dialog.table.findChildren(QLineEdit) if w.isVisible())
    editor.setText(title)


# 空态与工具栏使用同一窗口，重算保留逐行标题，取消后书架仍为空。
def test_import_preview(desktop, qtbot, tmp_path):
    shelf, _ = desktop()
    shelf.page.import_requested.emit()
    controller = shelf.transfers
    dialog = controller.dialog
    assert dialog.category.currentData() is None
    files = [tmp_path / name for name in ("A.md", "B.txt", "C.markdown")]
    for path in files:
        path.write_bytes(b"# abc")
    dialog.include(files)
    qtbot.waitUntil(lambda: controller.ticket is None)
    model = dialog.model
    assert [model.action(i) for i in model.rows] == ["create", "skip", "skip"]
    edit_title(qtbot, dialog, 0, "第一篇")
    qtbot.keyClick(dialog.table.focusWidget(), Qt.Key.Key_Return)
    edit_title(qtbot, dialog, 1, "第二篇")
    dialog.scan.click()
    qtbot.waitUntil(lambda: controller.ticket is None)
    assert [model.data(model.index(i, 1)) for i in range(3)] == ["第一篇", "第二篇", "C"]
    dialog.table.selectRow(1)
    dialog.decide("create")
    assert not dialog.grab().isNull()
    shelf.page.view.themes.toggle()
    assert not dialog.grab().isNull()
    assert model.final(model.rows[1]) == ("第二篇", True)
    model.setData(model.index(1, 1), "")
    assert not model.final(model.rows[1])[1]
    dialog.reject()
    assert not shelf.docs.list().items and controller.dialog is None


# 活动文档尚未保存时取消关闭，验证不会绕过工作区保护覆盖正文。
def test_import_dirty(desktop, qtbot, tmp_path, monkeypatch):
    from test_saving import replace
    from test_shelf import editor
    shelf, _ = desktop(True)
    item = next(i for i in shelf.model.items if i.tags)
    view = editor(qtbot, shelf, item.uuid)
    shelf.workspace.set_autosave(False)
    before = shelf.docs.get(item.uuid)
    replace(qtbot, view, "不能覆盖")
    path = tmp_path / "duplicate.md"
    path.write_bytes(before.body_md.encode())
    monkeypatch.setattr("markdownshelf.controllers.workspace.ask_save", lambda *args: "cancel")
    shelf.transfers.show_import()
    dialog = shelf.transfers.dialog
    dialog.include([path])
    qtbot.waitUntil(lambda: shelf.transfers.ticket is None)
    dialog.table.selectRow(0)
    dialog.decide("update")
    dialog.confirm.click()
    assert "未保存" in dialog.status.text() and view.bridge.dirty
    assert shelf.docs.get(item.uuid).revision == before.revision
    dialog.reject()
    monkeypatch.setattr("markdownshelf.controllers.workspace.ask_save", lambda *args: "discard")


# 在第一组提交后暂停进度回调，模拟真实窗口取消并等待部分报告。
def test_import_dialog_cancel(desktop, qtbot, tmp_path, monkeypatch):
    from threading import Event
    from markdownshelf.jobs import JobContext
    shelf, _ = desktop()
    reached = Event()
    original = JobContext.transfer_progress

    # 核心已经离开第一组写事务，此时取消只影响后续组。
    def pause(ctx, done, total):
        original(ctx, done, total)
        reached.set()
        ctx.wait_cancelled(5)

    monkeypatch.setattr(JobContext, "transfer_progress", pause)
    for name in ("a.md", "b.md"):
        (tmp_path / name).write_text(name)
    shelf.transfers.show_import()
    dialog = shelf.transfers.dialog
    dialog.include([tmp_path])
    qtbot.waitUntil(lambda: shelf.transfers.ticket is None)
    dialog.confirm.click()
    qtbot.waitUntil(reached.is_set)
    dialog.reject()
    assert "取消中" in dialog.status.text()
    qtbot.waitUntil(lambda: shelf.transfers.ticket is None)
    assert "已取消" in dialog.status.text() and "已导入 1 篇" in dialog.status.text()
    assert "未提交" in dialog.report.toPlainText() and len(shelf.docs.list().items) == 1
    dialog.reject()
    assert shelf.transfers.dialog is None


# 提交仍在编辑的标题并查看可定位缺图报告，失败项不计入书架。
def test_import_report(desktop, qtbot, tmp_path):
    shelf, _ = desktop()
    controller = shelf.transfers
    controller.show_import()
    dialog = controller.dialog
    path = tmp_path / "来源.md"
    path.write_bytes("# 原文\n![图](missing.png)".encode())
    dialog.include([path])
    qtbot.waitUntil(lambda: controller.ticket is None)
    assert "missing.png" in dialog.images.toPlainText()
    edit_title(qtbot, dialog, 0, "")
    dialog.confirm.click()
    assert "标题不能为空" in dialog.status.text()
    edit_title(qtbot, dialog, 0, "新题")
    dialog.confirm.click()
    qtbot.waitUntil(lambda: controller.ticket is None)
    assert "找不到本地图片" in dialog.report.toPlainText()
    assert "missing.png" in dialog.report.toPlainText()
    item, = shelf.docs.list().items
    assert item.title == "新题" and shelf.docs.get(item.uuid).body_md.startswith("# 原文")
    dialog.reject()
    qtbot.waitUntil(lambda: shelf.model.rowCount() == 1)


# 真实界面在预览后遇到来源变化，保留失败项和回滚原因。
def test_import_rollback(desktop, qtbot, tmp_path):
    shelf, _ = desktop()
    controller = shelf.transfers
    controller.show_import()
    dialog = controller.dialog
    path = tmp_path / "来源.md"
    path.write_bytes(b"one")
    dialog.include([path])
    qtbot.waitUntil(lambda: controller.ticket is None)
    path.write_bytes(b"two")
    dialog.confirm.click()
    qtbot.waitUntil(lambda: controller.ticket is None)
    assert "已回滚" in dialog.report.toPlainText() and "来源已改变" in dialog.report.toPlainText()
    assert not shelf.docs.list().items
    dialog.reject()
