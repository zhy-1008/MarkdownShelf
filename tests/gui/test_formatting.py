import pytest
from PySide6.QtCore import Qt

from test_editor import evaluate, open_editor


# 从工具栏或展开菜单发出真实点击，禁止直接调用页面内部命令函数。
def command(qtbot, view, command_id, menu=None):
    if menu:
        command(qtbot, view, menu)
    region = "#menu" if menu else "#tools"
    evaluate(qtbot, view, f"""document.querySelector('{region} [data-cmd="{command_id}"]').click()""")


# 在重复文本的第二段选中完整代理对，核对两模式、焦点、撤销和键盘重做。
@pytest.mark.parametrize("mode", ["ir", "source"])
def test_format_selection(open_editor, qtbot, mode):
    text = "甲📚乙\n\n甲📚乙\n"
    view = open_editor(text, mode=mode)
    bridge = view.bridge
    evaluate(qtbot, view, """{
        const area = document.querySelector("#source textarea");
        const pre = document.querySelector("#ir .vditor-ir pre");
        if (document.querySelector("#ir").hidden) {
            area.focus(); area.setSelectionRange(7, 9);
        } else {
            pre.focus();
            const node = pre.querySelectorAll("p")[1].firstChild;
            getSelection().setBaseAndExtent(node, 1, node, 3);
        }
    }""")
    command(qtbot, view, "bold")
    qtbot.waitUntil(lambda: bridge.edit_seq == 1)
    assert bridge.markdown == "甲📚乙\n\n甲**📚**乙\n" and bridge.mode == mode
    assert evaluate(qtbot, view, "document.activeElement.matches('textarea, pre')")
    command(qtbot, view, "undo")
    qtbot.waitUntil(lambda: bridge.markdown == text)
    view.setFocus()
    for number, key in enumerate((Qt.Key.Key_Y, Qt.Key.Key_Z, Qt.Key.Key_B), 3):
        qtbot.keyClick(view.focusProxy(), key, Qt.KeyboardModifier.ControlModifier)
        qtbot.waitUntil(lambda: bridge.edit_seq == number)
    assert bridge.markdown == "甲📚乙\n\n甲**📚**乙\n"
    command(qtbot, view, "undo")
    command(qtbot, view, "redo")
    qtbot.waitUntil(lambda: bridge.edit_seq == 7)
    assert bridge.dirty and bridge.markdown == "甲📚乙\n\n甲**📚**乙\n"


# 两种模式均从当前选区生成表格，尝试调整行列，切换后核对原始 Markdown。
@pytest.mark.parametrize("mode", ["ir", "source"])
def test_format_table(open_editor, qtbot, mode):
    view = open_editor("内容\n", mode=mode)
    evaluate(qtbot, view, """{
        const a = document.querySelector('#source textarea');
        if (!document.querySelector('#source').hidden) {
            a.focus(); a.setSelectionRange(0, 2);
        } else {
            const p = document.querySelector('#ir p').firstChild;
            getSelection().setBaseAndExtent(p, 0, p, 2);
        }
    }""")
    for seq, cmd in enumerate(("table", "table:addRow", "table:addColumn"), 1):
        command(qtbot, view, cmd, "table")
        qtbot.waitUntil(lambda: view.bridge.edit_seq == seq)
        assert "内容" in view.bridge.markdown
    assert view.bridge.mode == mode
    table = view.bridge.markdown
    assert table.count("\n") == 4 and table.splitlines()[0].count("|") == 4
    evaluate(qtbot, view, "document.getElementById('plain').click()")
    qtbot.waitUntil(lambda: view.bridge.mode == "source")
    assert evaluate(qtbot, view, "document.querySelector('#source textarea').value") == table
    command(qtbot, view, "undo")
    qtbot.waitUntil(lambda: view.bridge.edit_seq == 4)
    assert view.bridge.markdown.count("|") < table.count("|")


# 组合期间工具不改变正文，完成后插入标题、引用和语言围栏。
def test_format_composition(open_editor, qtbot):
    view = open_editor("测试", mode="source")
    evaluate(qtbot, view, """{
        const a = document.querySelector('#source textarea');
        a.focus(); a.select();
        a.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));
    }""")
    command(qtbot, view, "italic")
    assert not view.bridge.dirty
    evaluate(qtbot, view, "document.dispatchEvent(new CompositionEvent('compositionend'))")
    for seq, (cmd, menu) in enumerate((("h4", "headings"), ("quote", None), ("quote", None)), 1):
        command(qtbot, view, cmd, menu)
        qtbot.waitUntil(lambda: view.bridge.edit_seq == seq)
    assert view.bridge.markdown == ">> #### 测试"
    command(qtbot, view, "code:python", "code")
    qtbot.waitUntil(lambda: "```python" in view.bridge.markdown)


# 有序列表的编号与正文相同时，格式命令不得选中前缀。
def test_ir_list_selection(open_editor, qtbot):
    view = open_editor("1. 1\n2. 2\n")
    assert view.bridge.mode == "ir"
    evaluate(qtbot, view, """{
        const text = document.querySelector('#ir li').firstChild;
        getSelection().setBaseAndExtent(text, 0, text, 1);
    }""")
    command(qtbot, view, "bold")
    qtbot.waitUntil(lambda: view.bridge.edit_seq == 1)
    assert view.bridge.markdown == "1. **1**\n2. 2\n"


# 在相同的 IR 选区逐一执行命令和撤销，保持原文边界。
def test_ir_format_groups(open_editor, qtbot):
    view = open_editor("笔记\n")
    steps = [("italic", "*笔记*", None), ("strike", "~~笔记~~", None),
             ("task", "- [ ] 笔记", None), ("ul", "- 笔记", None), ("ol", "1. 笔记", None),
             ("h6", "###### 笔记", "headings"), ("inline", "`笔记`", None),
             ("quote", "> 笔记", None), ("line", "笔记\n\n---", "more")]
    for cmd, expected, menu in steps:
        evaluate(qtbot, view, "document.getElementById('rendered').click()")
        qtbot.waitUntil(lambda: view.bridge.mode == "ir")
        evaluate(qtbot, view, """{
            const p = document.querySelector("#ir p").firstChild;
            getSelection().setBaseAndExtent(p, 0, p, 2);
        }""")
        command(qtbot, view, cmd, menu)
        qtbot.waitUntil(lambda: view.bridge.markdown == expected + "\n")
        command(qtbot, view, "undo")
        qtbot.waitUntil(lambda: view.bridge.markdown == "笔记\n")
