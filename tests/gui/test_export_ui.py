from uuid import uuid4

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QApplication, QFileDialog

from _markdownshelf_core import EditToken, Export, ExportScope
from markdownshelf.ui.components.base import Button
from test_shelf import desktop


# 在真实弹出菜单里按动作标题定位并触发，随后关闭菜单事件循环。
def activate_menu(title):
    popup = QApplication.activePopupWidget()
    action = next(a for a in popup.actions() if a.text() == title)
    popup.close()
    action.trigger()


# 确认磁盘写入一定晚于预览，预览相对路径与实际发布的文件一一对应。
def publish(qtbot, shelf, count):
    controller = shelf.transfers
    dialog = controller.dialog
    qtbot.waitUntil(lambda: controller.ticket is None)
    assert dialog.confirm.isEnabled(), dialog.status.text()
    destination = controller.plan.destination
    paths = dialog.listing.toPlainText().splitlines()
    assert len(paths) == count and not destination.exists()
    assert not dialog.grab().isNull()
    dialog.confirm.click()
    qtbot.waitUntil(lambda: controller.ticket is None)
    assert dialog.report and f"已导出 {count} 篇" in dialog.status.text()
    assert all((destination / path).is_file() for path in paths)
    dialog.reject()
    return paths


# 仅替代系统文件夹选择器，四个命令均走真实菜单、预览和后台核心服务。
def test_export_entries(desktop, qtbot, tmp_path, monkeypatch):
    shelf, _ = desktop(True)
    page, view = shelf.page, shelf.page.view
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    QTimer.singleShot(0, lambda: activate_menu("导出文档"))
    view.customContextMenuRequested.emit(view.visualRect(shelf.model.index(0)).center())
    publish(qtbot, shelf, 1)
    tree = page.nav.tree
    parent = next(node for node in page.nav.nodes.values() if node.text(0) == "语言")
    QTimer.singleShot(0, lambda: activate_menu("导出分类及子分类"))
    tree.customContextMenuRequested.emit(tree.visualItemRect(parent).center())
    assert all(path.startswith("语言") for path in publish(qtbot, shelf, 2))
    page.view.themes.toggle()
    shelf.select_all()
    page.commands["export"].click()
    publish(qtbot, shelf, 3)
    view.reset_selection()
    whole = next(button for button in page.findChildren(Button) if button.text() == "导出整库")
    whole.click()
    publish(qtbot, shelf, 3)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: "")
    whole.click()
    assert shelf.transfers.dialog is None


# 预览期间修改正式文档应拒绝发布，提供重新选择目录的机会。
def test_export_stale(desktop, qtbot, monkeypatch, tmp_path):
    shelf, _ = desktop(True)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    shelf.page.export_requested.emit()
    controller = shelf.transfers
    dialog = controller.dialog
    qtbot.waitUntil(lambda: controller.ticket is None)
    shelf.docs.create("新文档")
    dialog.confirm.click()
    qtbot.waitUntil(lambda: controller.ticket is None)
    assert "重新选择" in dialog.status.text() and not dialog.confirm.isEnabled()
    dialog.change.click()
    publish(qtbot, shelf, 4)


# 脱离应用编辑器和协议处理器，用 Qt 的 Markdown 阅读组件解析并加载移走后的 GIF。
def test_independent_reader(desktop, tmp_path):
    from pathlib import Path
    shelf, session = desktop()
    service = Export(session)
    a, b = shelf.docs.create("来源"), shelf.docs.create("中文 目标")
    job = str(uuid4())
    gif = (Path(__file__).parents[2] / "src/editor/src/sample.gif").read_bytes()
    image = shelf.assets.stage(gif, job)
    text = f"# 示例\n\n[去目标](shelf://document/{b.uuid})\n\n![本地图片]({image.uri})"
    shelf.docs.save(a.uuid, a.revision, text, "manual", EditToken(job, 1), asset_leases=[image.lease_id])
    shelf.assets.release_job(job)
    plan = service.plan(ExportScope("all"), tmp_path)
    service.run(plan)
    root = plan.destination.rename(tmp_path / "普通阅读器")
    source, target = [root / row.path for row in plan.entries]
    reader = QTextDocument()
    reader.setBaseUrl(QUrl.fromLocalFile(str(source)))
    reader.setMarkdown(source.read_text("utf-8"))
    assert "示例" in reader.toPlainText()
    html = reader.toHtml()
    assert "shelf" not in html and "去目标" in html
    block = reader.begin()
    links, images = [], []
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            fmt = it.fragment().charFormat()
            if fmt.anchorHref():
                links.append(reader.baseUrl().resolved(QUrl(fmt.anchorHref())).toLocalFile())
            if fmt.isImageFormat():
                url = QUrl(fmt.toImageFormat().name())
                data = reader.resource(QTextDocument.ResourceType.ImageResource, url)
                images.append(data is not None and not data.isNull())
            it += 1
        block = block.next()
    assert [Path(path) for path in links] == [target]
    assert images == [True]
