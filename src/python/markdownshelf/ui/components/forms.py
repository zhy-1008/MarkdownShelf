from .base import Dialog, field, label


# 创建、重命名共用文本表单，取消时返回空值。
def ask_name(parent, title, caption, current=""):
    dialog = Dialog(parent, title, title)
    edit = field(caption, current)
    dialog.body.addWidget(edit)
    dialog.confirm.setEnabled(bool(current.strip()))
    edit.textChanged.connect(lambda text: dialog.confirm.setEnabled(bool(text.strip())))
    edit.selectAll()
    edit.setFocus()
    accepted = dialog.exec()
    dialog.deleteLater()
    return edit.text() if accepted else None


# 危险操作明确列出影响范围并将取消设为默认。
def confirm(parent, title, message, action):
    dialog = Dialog(parent, title, action, danger=True)
    description = label(message)
    description.setWordWrap(True)
    dialog.body.addWidget(description)
    accepted = dialog.exec()
    dialog.deleteLater()
    return bool(accepted)
