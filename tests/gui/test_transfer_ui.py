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
