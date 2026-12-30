import pytest
from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QDialogButtonBox

from markdownshelf.i18n import error_text, install_language, web_language


# 在真实 Qt 控件上核验本地默认按钮，测试后还原应用全局翻译器。
def test_native_language(qapp, qtbot):
    original = QLocale()
    translators = install_language(qapp)
    try:
        assert len(translators) == 2 and QLocale().name() == "zh_CN"
        cancel = QDialogButtonBox.StandardButton.Cancel
        box = QDialogButtonBox(cancel)
        qtbot.addWidget(box)
        assert "取消" in box.button(cancel).text()
    finally:
        for translator in translators:
            qapp.removeTranslator(translator)
        QLocale.setDefault(original)


# 语言 ID 不作为路径使用，未知错误文本不得回显，单页无法修改其他页面语言。
def test_registered_resources():
    with pytest.raises(ValueError):
        web_language("../zh_CN")
    pack = web_language()
    pack["ir"] = ""
    assert web_language()["ir"] == "即时渲染" and "errors" not in pack
    assert "失败" in error_text("private") and "private" not in error_text("private")
    assert "目录权限" in error_text("IoError")
