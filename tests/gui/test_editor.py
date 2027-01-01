import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtGui import QMovie
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings, QWebEngineUrlRequestInfo
from PySide6.QtWidgets import QWidget

from markdownshelf.app.diagnostics import EventLogger
from markdownshelf.editor.resources import ENTRY, ROOT, RequestFilter
from markdownshelf.editor.view import EditorView, SAMPLE


# 共享协议样例用于真实渲染器的跨语言偏移验证。
CONTRACT = json.loads((Path(__file__).parents[1] / "contracts/editor.v1.json").read_text("utf-8"))


# 同步等待测试脚本回传一个基本值，应用代码只走 WebChannel。
def evaluate(qtbot, view, script):
    results = []
    view.page().runJavaScript(script, results.append)
    qtbot.waitUntil(lambda: bool(results))
    return results[0]


# 测试夹具在应用注册协议之后启动独立页面，使用隔离的日志和固定输入。
@pytest.fixture
def open_editor(qtbot, tmp_path):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(900, 540)
    views = []

    # 等到实际 JS 确认首次主题，覆盖页面、信道和依赖异步初始化。
    def create(text=SAMPLE, **options):
        view = EditorView(host, text, logger=EventLogger(tmp_path), **options)
        views.append(view)
        view.resize(host.size())
        host.show()
        view.show()
        qtbot.waitUntil(lambda: view.bridge.theme_applied == 1, timeout=15000)
        return view

    yield create
    for view in views:
        view.shutdown()
    host.close()


# 检查真实渲染出的标题、中文、两张本地图片、主题和无持久化缓存的编辑器环境。
def test_offline_ir_assets_and_theme(open_editor, qtbot, tmp_path, monkeypatch):
    seen = []
    original = RequestFilter.interceptRequest

    # 只在隔离的测试样例上观察实际经过 profile 的请求。
    def observe(self, info):
        seen.append(info.requestUrl().toString())
        original(self, info)

    monkeypatch.setattr(RequestFilter, "interceptRequest", observe)
    view = open_editor()
    bridge = view.bridge
    assert view.profile.isOffTheRecord()
    assert view.page().renderProcessPid() > 0
    assert view.url() == QUrl(ENTRY)
    assert evaluate(qtbot, view, "document.querySelector('#ir .vditor-ir h1').textContent.includes('离线编辑体验')")
    assert evaluate(qtbot, view, "document.querySelector('#ir strong').textContent") == "中文"
    assert evaluate(qtbot, view, "document.querySelector('#plain').textContent") == "Markdown 源码"
    assert evaluate(qtbot, view, "document.querySelector('header').getAttribute('aria-label')") == "编辑模式"
    assert evaluate(qtbot, view, "document.querySelector('#notice').textContent") == "仅供试用，关闭后不保存"
    assert evaluate(qtbot, view, "VditorI18n.bold + VditorI18n.undo + VditorI18n.table") == "粗体撤销表格"
    assert view.profile.httpAcceptLanguage() == "zh-CN"
    qtbot.waitUntil(lambda: evaluate(qtbot, view,
        "Array.from(document.images, i => i.naturalWidth).join(',')") == "72,72")
    movie = QMovie(str(ROOT / "src/sample.gif"))
    assert movie.isValid() and movie.frameCount() == 20
    assert movie.jumpToFrame(0)
    first = movie.currentImage()
    assert movie.jumpToFrame(1) and movie.currentImage() != first
    assert evaluate(qtbot, view, "localStorage.length") == 0
    bridge.set_theme("dark")
    qtbot.waitUntil(lambda: bridge.theme_applied == 2)
    assert evaluate(qtbot, view, "document.querySelector('#ir').classList.contains('vditor--dark')")
    assert bridge.edit_seq == 0 and bridge.markdown == SAMPLE
    assert any(url.endswith("/lute.min.js") for url in seen)
    assert any(url.endswith("/zh_CN.js") for url in seen)
    assert all(url.startswith(("shelf-app://editor/", "shelf-asset://")) for url in seen)
    log = next(tmp_path.glob("*.jsonl")).read_text("utf-8")
    assert "EditorReady" in log and "离线编辑体验" not in log


# 真实源码框输入后往返 IR，Qt 字节区间选中完整代理对，刷新只确认现有编辑序号。
def test_source_roundtrip_and_selection(open_editor, qtbot):
    view = open_editor("笔记")
    bridge = view.bridge
    assert evaluate(qtbot, view, "document.querySelector('#source').hidden")
    evaluate(qtbot, view, "document.querySelector('#plain').click()")
    source = "document.querySelector('#source textarea.vditor-sv')"
    assert evaluate(qtbot, view, source + ".value") == "笔记"
    assert evaluate(qtbot, view, source + ".offsetWidth > 0")
    assert evaluate(qtbot, view, "document.querySelector('#source .vditor-preview').offsetWidth") == 0
    evaluate(qtbot, view, f"""
        const area = {source};
        area.focus();
        area.setSelectionRange(2, 2);
        document.execCommand("insertText", false, "📚模板");
    """)
    qtbot.waitUntil(lambda: bridge.edit_seq == 1)
    assert bridge.markdown == CONTRACT["markdown"]
    bridge.select_source(*CONTRACT["utf8_range"])
    bridge.set_theme("dark")
    qtbot.waitUntil(lambda: bridge.theme_applied == 2)
    assert evaluate(qtbot, view, "getComputedStyle(document.body).backgroundColor") == "rgb(18, 34, 54)"
    assert evaluate(qtbot, view, "getComputedStyle(area,'::selection').backgroundColor") == "rgb(22, 63, 91)"
    request = bridge.flush()
    qtbot.waitUntil(lambda: bridge.flushed is not None)
    assert bridge.flushed == (request, 1, CONTRACT["utf16_range"])
    assert evaluate(qtbot, view, "area.value.substring(area.selectionStart, area.selectionEnd)") == "📚"
    evaluate(qtbot, view, "document.querySelector('#rendered').click()")
    assert evaluate(qtbot, view, "document.querySelector('#source').hidden")
    evaluate(qtbot, view, "document.querySelector('#plain').click()")
    assert evaluate(qtbot, view, "area.value") == CONTRACT["markdown"]
    assert evaluate(qtbot, view, "localStorage.length") == 0
    assert bridge.edit_seq == 1 and bridge.markdown == CONTRACT["markdown"]


# 在真实 IR 编辑区输入，校验经由 JS 到 Python 的正文和可空位置。
def test_ir_input_and_flush(open_editor, qtbot):
    view = open_editor("开头\n")
    bridge = view.bridge
    evaluate(qtbot, view, """
        const ir = document.querySelector('#ir .vditor-ir pre');
        ir.focus();
        const text = ir.querySelector("p").firstChild;
        getSelection().collapse(text, text.length);
        document.execCommand("insertText", false, "中文📚");
    """)
    qtbot.waitUntil(lambda: bridge.edit_seq > 0)
    assert bridge.markdown == "开头中文📚\n"
    request = bridge.flush()
    qtbot.waitUntil(lambda: bridge.flushed is not None)
    assert bridge.flushed == (request, bridge.edit_seq, None)
    evaluate(qtbot, view, "document.querySelector('#plain').click()")
    assert evaluate(qtbot, view, "document.querySelector('#source textarea').value") == bridge.markdown


# 以多种 Markdown 构造往返，不能让模式切换或旧的载入命令改变未编辑的正文。
def test_complex_roundtrip_and_replay(open_editor, qtbot):
    text = (
        "# 一\n\n# 二\n\n    缩进📚\n\n```cpp\nint main() {}\n```\n\n"
        "|A|B|\n|---|---|\n|1|2|\n\n[同库](shelf://document/8a7ba921-8190-4d74-8091-a24e45bfac54)"
    )
    view = open_editor(text)
    bridge = view.bridge
    config = json.loads(bridge.bootstrap())
    config.pop("language")
    config.pop("keys")
    for generation in (0, config["editor_generation"]):
        bridge.command.emit(json.dumps({
            **config, "kind": "load", "edit_seq": 0, "markdown": "旧正文",
            "editor_generation": generation,
        }))
    for button in ("plain", "rendered", "plain"):
        evaluate(qtbot, view, f"document.getElementById('{button}').click()")
    assert evaluate(qtbot, view, "document.querySelector('#source textarea').value") == text
    assert bridge.edit_seq == 0 and bridge.markdown == text


# 从真实的 WebChannel 槽传入无效的 JS 消息，校验返回值和缓冲区保持不变。
def test_channel_rejects_stale_events(open_editor, qtbot):
    view = open_editor("未修改")
    evaluate(qtbot, view, """
        window.responses = [];
        new QWebChannel(qt.webChannelTransport, channel => {
            const editor = channel.objects.editor;
            editor.bootstrap(raw => {
                const config = JSON.parse(raw);
                delete config.language;
                delete config.keys;
                const message = {...config, edit_seq: 1, kind: "changed", markdown: "错误", position: null};
                for (const change of [{protocol_version: 0}, {editor_generation: 0},
                    {edit_seq: 2}, {position: [1, 2, 3]}, {extra: 1}]) {
                    editor.post(JSON.stringify({...message, ...change}), ok => window.responses.push(ok));
                }
            });
        });
    """)
    qtbot.waitUntil(lambda: evaluate(qtbot, view, "window.responses.length") == 5)
    assert evaluate(qtbot, view, "window.responses.every(ok => ok === false)")
    assert view.bridge.edit_seq == 0 and view.bridge.markdown == "未修改"


# 原始 HTML 不交给渲染器，可原样读取。拒绝新窗口、文件、远程图片及任意导航。
def test_untrusted_content_and_navigation(open_editor, qtbot):
    text = '<img src="https://example.invalid/x" onerror="window.ran=1"><script>window.ran=2</script>'
    view = open_editor(text)
    page = view.page()
    assert evaluate(qtbot, view, "document.querySelector('#source textarea').value") == text
    assert evaluate(qtbot, view, "document.querySelector('#ir').hidden && !window.ran")
    assert "保留原文" in evaluate(qtbot, view, "document.querySelector('#notice').textContent")
    assert not page.settings().testAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows)
    assert not page.settings().testAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls)
    assert page.chooseFiles(None, [], []) == []
    assert page.createWindow(None) is None
    evaluate(qtbot, view, """
        window.blocked = 0;
        for (const url of ["https://example.invalid/img", "file:///C:/Windows/win.ini",
            "shelf-asset://1874f84d-4377-4574-bac6-3d134a6e83c4/other",
            "shelf-asset://1874f84d-4377-4574-bac6-3d134a6e83c4/?extra=1"]) {
            const image = new Image();
            image.onerror = () => window.blocked++;
            image.src = url;
            document.body.append(image);
        }
    """)
    qtbot.waitUntil(lambda: evaluate(qtbot, view, "window.blocked") == 4)
    with qtbot.waitSignal(page.loadFinished, timeout=5000) as result:
        page.load(QUrl("https://example.invalid/"))
    assert result.args == [False] and view.url() == QUrl(ENTRY)
    assert view.bridge.markdown == text and view.bridge.edit_seq == 0


# 独立测试页复用同一 profile，绕开应用页的 CSP 与导航限制以单独验证请求拦截层。
def test_profile_denies_external_requests(open_editor, qtbot, monkeypatch):
    blocked = []
    original = QWebEngineUrlRequestInfo.block

    # 直接观察 WebEngine 是否收到阻断指令，避免把 DNS 失败当成成功拦截。
    def observe(info, denied):
        original(info, denied)
        if denied:
            blocked.append(info.requestUrl().scheme())

    monkeypatch.setattr(QWebEngineUrlRequestInfo, "block", observe)
    view = open_editor()
    probe = QWebEnginePage(view.profile, view.page())
    with qtbot.waitSignal(probe.loadingChanged, check_params_cb=lambda info:
                          info.status().name == "LoadFailedStatus", timeout=5000) as failure:
        probe.load(QUrl("https://example.invalid/"))
    assert "https" in blocked
    assert failure.args[0].url() == QUrl("https://example.invalid/")
    assert view.url() == QUrl(ENTRY)


# 从独立目录启动样机，限制该子进程的外部主机解析，等待真实页面确认主题并正常关闭。
def test_editor_module_entry(tmp_path):
    flags = '--disable-background-networking --host-resolver-rules="MAP * ~NOTFOUND"'
    process = subprocess.run(
        [sys.executable, "-m", "markdownshelf", "--editor-probe", "--smoke-test"],
        cwd=tmp_path, env={**os.environ, "LOCALAPPDATA": str(tmp_path), "QTWEBENGINE_CHROMIUM_FLAGS": flags},
        capture_output=True, timeout=35,
    )
    assert process.returncode == 0, process.stderr
    assert b"Release of profile requested" not in process.stderr
    log = next((tmp_path / "MarkdownShelf" / "logs").glob("*.jsonl"))
    events = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    assert [row["event"] for row in events] == ["app.started", "editor.diagnostic", "app.stopped"]
    assert events[1]["code"] == "EditorReady"


# 用户显式选择源码时优先还原代理对选区，往返及主题切换均不标脏。
def test_source_initial_mode(open_editor, qtbot):
    view = open_editor(CONTRACT["markdown"], **CONTRACT["viewport"])
    bridge = view.bridge
    assert bridge.loaded and bridge.mode == "source" and not bridge.dirty
    assert evaluate(qtbot, view, """
        const area = document.querySelector("#source textarea");
        area.value.slice(area.selectionStart, area.selectionEnd)
    """) == "📚"
    assert evaluate(qtbot, view, "document.querySelector('#numbers').textContent") == "1"
    for button, mode in (("rendered", "ir"), ("plain", "source")):
        evaluate(qtbot, view, f"document.getElementById('{button}').click()")
        qtbot.waitUntil(lambda: bridge.mode == mode)
    bridge.set_theme("dark")
    qtbot.waitUntil(lambda: bridge.theme_applied == 2)
    assert evaluate(qtbot, view, "getComputedStyle(area).backgroundColor") == "rgb(18, 34, 54)"
    assert not bridge.dirty and bridge.markdown == CONTRACT["markdown"]
    assert evaluate(qtbot, view, "area.value.slice(area.selectionStart,area.selectionEnd)") == "📚"


# 通过真实浏览器的组合事件序列模拟组字及最后一次提交，不将中间文本发给 Python。
def test_composing_switch(open_editor, qtbot):
    view = open_editor("笔记", mode="source")
    bridge = view.bridge
    evaluate(qtbot, view, """
        const area = document.querySelector("#source textarea");
        area.focus();
        area.dispatchEvent(new CompositionEvent("compositionstart", {bubbles:true}));
        area.value = "笔记zhong";
        area.dispatchEvent(new InputEvent("input", {bubbles:true, isComposing:true}));
        document.getElementById("rendered").click();
    """)
    assert bridge.edit_seq == 0 and bridge.mode == "source"
    evaluate(qtbot, view, """
        area.value = "笔记中文";
        area.dispatchEvent(new CompositionEvent("compositionend", {bubbles:true, data:"中文"}));
        area.dispatchEvent(new InputEvent("input", {bubbles:true}));
    """)
    qtbot.waitUntil(lambda: bridge.mode == "ir")
    assert bridge.edit_seq == 1 and bridge.markdown == "笔记中文" and bridge.dirty
    evaluate(qtbot, view, "document.getElementById('plain').click()")
    qtbot.waitUntil(lambda: bridge.mode == "source")
    assert evaluate(qtbot, view, "area.value") == bridge.markdown and bridge.edit_seq == 1


# 特殊标记、尾空格及图片地址不能被渲染器静默改写。
def test_source_fallback_and_invalid_buffer(open_editor, qtbot):
    text = "# 一\n\n# 二\n\n:::扩展\n<示例>\n:::\n\n![图](shelf-asset://8a7ba921-8190-4d74-8091-a24e45bfac54)  "
    view = open_editor(text)
    bridge = view.bridge
    assert bridge.mode == "source" and not bridge.dirty
    assert evaluate(qtbot, view, "document.querySelector('#source textarea').value") == text
    evaluate(qtbot, view, """
        const area = document.querySelector("#source textarea");
        area.value = "文".repeat(400000);
        document.querySelector("#rendered").click();
    """)
    assert bridge.markdown == text and bridge.mode == "source"
    assert evaluate(qtbot, view, "area.value.length") == 400000
    assert "保留" in evaluate(qtbot, view, "document.querySelector('#notice').textContent")
