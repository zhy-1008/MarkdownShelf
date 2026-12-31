from markdownshelf.editor.view import EditorView
from test_editor import evaluate, open_editor
from test_formatting import command


# 实际页面使用同一段代码做高亮、行号、复制、滚动和编辑，拦截最终写剪贴板的槽。
def test_code_interaction(open_editor, qtbot, monkeypatch):
    received = []
    monkeypatch.setattr(EditorView, "_copy", lambda self, text: received.append(text))
    body = "std::vector<int> v;\n" + "longName" * 40 + ";\n"
    original = "```cpp\n" + body + "```\n"
    view = open_editor(original)
    assert view.bridge.mode == "ir"
    assert evaluate(qtbot, view, "document.querySelector('.code-bar > span').textContent") == "C++"
    assert evaluate(qtbot, view, "document.querySelector('.code-numbers').textContent") == "1\n2"
    assert evaluate(qtbot, view, "CSS.highlights.get('code-identifier').size > 0")
    assert evaluate(qtbot, view, """
        const block = document.querySelector('#ir pre.vditor-ir__marker--pre');
        block.scrollLeft = 100;
        block.scrollLeft > 0
    """)
    evaluate(qtbot, view, "document.querySelector('.code-bar button').click()")
    assert evaluate(qtbot, view, "document.querySelector('.code-numbers').hidden")
    evaluate(qtbot, view, "document.querySelector('.copy-code').click()")
    qtbot.waitUntil(lambda: received == [body])
    view.bridge.set_theme("dark")
    qtbot.waitUntil(lambda: view.bridge.theme_applied == 2)
    assert not view.bridge.dirty
    evaluate(qtbot, view, """
        document.querySelector('#ir .vditor-ir > pre').focus();
        getSelection().collapse(block.querySelector('code').firstChild, 0);
        document.execCommand('insertText', false, 'const ');
    """)
    qtbot.waitUntil(lambda: view.bridge.dirty)
    assert view.bridge.markdown == original.replace("std::", "const std::")
    evaluate(qtbot, view, "document.getElementById('plain').click()")
    qtbot.waitUntil(lambda: view.bridge.mode == "source")
    assert evaluate(qtbot, view, "document.querySelector('.source-colors').textContent") == view.bridge.markdown
    evaluate(qtbot, view, "document.querySelector('#source textarea').setSelectionRange(12,12)")
    command(qtbot, view, "copyCode", "code")
    qtbot.waitUntil(lambda: received[-1] == "const " + body)
    command(qtbot, view, "toggleNumbers", "code")
    assert evaluate(qtbot, view, "document.getElementById('numbers').hidden")


# 源码镜像只显示普通文本；未知语言不猜测，不启动数学或图形插件。
def test_code_fallback(open_editor, qtbot):
    text = "```xml\n<item/>\n```\n\n```unknown\n<script>window.ran=1</script>\n```\n\n```mermaid\nA-->B\n```\n"
    view = open_editor(text)
    assert view.bridge.mode == "ir"
    labels = evaluate(qtbot, view, "Array.from(document.querySelectorAll('.code-bar > span:first-child'), n=>n.textContent).join(',')")
    assert labels == "XML,unknown · 纯文本,mermaid · 纯文本"
    assert evaluate(qtbot, view, "!window.ran && !window.mermaid && !window.katex")
    assert evaluate(qtbot, view, "CSS.highlights.get('code-identifier').size > 0")
    evaluate(qtbot, view, "document.getElementById('plain').click()")
    qtbot.waitUntil(lambda: view.bridge.mode == "source")
    assert evaluate(qtbot, view, "document.querySelector('.source-colors').textContent") == text
    assert not view.bridge.dirty


# 当前高亮包异常只移除高亮，不得破坏选区、切换和保存。
def test_code_degrades_to_plain(open_editor, qtbot):
    text = "```python\nprint(1)\n```\n"
    view = open_editor(text)
    evaluate(qtbot, view, """
        window.hljs = undefined;
        document.getElementById('plain').click();
    """)
    qtbot.waitUntil(lambda: view.bridge.mode == "source")
    assert evaluate(qtbot, view, "document.querySelector('.source-colors').textContent") == text
    assert evaluate(qtbot, view, "Array.from(CSS.highlights.values()).every(h=>!h.size)")
    view.bridge.flush()
    qtbot.waitUntil(lambda: view.bridge.flushed is not None)
    assert view.bridge.markdown == text and not view.bridge.dirty
