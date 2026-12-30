"use strict";

// 样机遇到原始 HTML、脚本或内联数据时只显示源码，避免将其作为页面内容解释。
function requiresSource(markdown) {
    return /<|(?:javascript|vbscript|data|file)\s*:/i.test(markdown);
}

// 两个视图只使用本地脚本与样式，源码实例仅呈现 sv 文本框。
function createEditor(id, mode, language, input) {
    return new Promise(resolve => {
        const editor = new Vditor(id, {
            cdn: "shelf-app://editor/vditor", lang: language.locale, mode,
            toolbar: [], icon: "", height: "100%", placeholder: language.placeholder,
            cache: {enable: false}, resize: {enable: false}, undoDelay: 30,
            preview: {
                mode: "editor", hljs: {enable: false},
                markdown: {
                    sanitize: true, codeBlockPreview: false, mathBlockPreview: false,
                    inlineMath: false, autoSpace: false, fixTermTypo: false,
                },
            },
            input,
            // Vditor 等待本地语言包与 Lute 就绪后才调用此回调。
            after() { resolve(editor); },
        });
    });
}

// 只在通过身份检查后初始化两个视图。闭包保存当前原文、确认状态及序号。
async function start(bridge, config) {
    const {protocol_version, doc_uuid, editor_generation, language} = config;
    if (protocol_version !== 1 || !UUID_PATTERN.test(doc_uuid)
        || !Number.isSafeInteger(editor_generation) || editor_generation < 1
        || !validLanguage(language) || !window.VditorI18n) throw Error("editor.config");
    const session = {doc_uuid, editor_generation, edit_seq: 0, loaded: false,
        markdown: "", theme: 0, request: 0};
    const notice = document.getElementById("notice");
    const rendered = document.getElementById("rendered");
    const plain = document.getElementById("plain");
    const irPane = document.getElementById("ir");
    const sourcePane = document.getElementById("source");
    let baseline = "";
    let composing = false;
    let confirmation = Promise.resolve(true);
    document.documentElement.lang = language.locale.replace("_", "-");
    document.querySelector("header").setAttribute("aria-label", language.toolbar);
    notice.textContent = language.loading;
    rendered.textContent = language.ir;
    plain.textContent = language.source;

    // 消息经过固定槽发送，不拼接用于执行的 JavaScript。
    function send(kind, payload = {}) {
        const message = {kind, protocol_version, doc_uuid, editor_generation,
            edit_seq: session.edit_seq, ...payload};
        return new Promise(resolve => bridge.post(JSON.stringify(message), resolve));
    }

    // 纯源码直接读取原始值，避开 Vditor.getValue 对末尾换行和空格的规范化。
    function position() {
        return sourcePane.hidden ? null : [area.selectionStart, area.selectionEnd];
    }

    // 只上报真实变化。IR 对初始内容的规范化输出仅用于比较，不得替换未编辑原文。
    function capture() {
        if (!session.loaded || composing) return false;
        const text = sourcePane.hidden ? ir.getValue() : area.value;
        if (sourcePane.hidden && text === baseline) return true;
        if (text === session.markdown) return true;
        if (!validText(text) || !validPosition(text, position())) {
            notice.textContent = language.rejected;
            return false;
        }
        if (sourcePane.hidden) baseline = text;
        session.markdown = text;
        session.edit_seq++;
        confirmation = send("changed", {markdown: text, position: position()});
        confirmation.then(accepted => {
            if (!accepted) notice.textContent = language.rejected;
        });
        return true;
    }

    const ir = await createEditor("ir", "ir", language, capture);
    const source = await createEditor("source", "sv", language, capture);
    const area = sourcePane.querySelector("textarea.vditor-sv");
    area.setAttribute("aria-label", language.source);
    irPane.setAttribute("aria-label", language.ir);

    // 仅在无损或只增加一个末尾换行的情况下进入 IR，特殊块保留原文并提示。
    function display(useSource) {
        const text = session.markdown;
        let fallback = !useSource && requiresSource(text);
        if (!useSource && !fallback) {
            ir.setValue(text, true);
            baseline = ir.getValue();
            fallback = baseline !== text && baseline !== text + "\n";
        }
        useSource ||= fallback;
        if (useSource) source.setValue(text, true);
        sourcePane.hidden = !useSource;
        irPane.hidden = useSource;
        rendered.setAttribute("aria-pressed", String(!useSource));
        plain.setAttribute("aria-pressed", String(useSource));
        notice.textContent = fallback ? language.fallback : language.session;
    }

    // 等待当前序号的 Python 确认再切换。组字或确认期间发生新编辑时保持原视图。
    async function switchMode(useSource) {
        if (composing) {
            notice.textContent = language.composing;
            return;
        }
        if (useSource === !sourcePane.hidden || !capture()) return;
        const seq = session.edit_seq;
        if (await confirmation && seq === session.edit_seq && !composing) display(useSource);
    }

    // 所有命令先校验版本、当前序号和精确的字段集合，再交给固定分支。
    function receive(raw) {
        const command = JSON.parse(raw);
        if (!accepts(command, session)) return;
        switch (command.kind) {
            case "load":
                session.markdown = command.markdown;
                display(false);
                session.loaded = true;
                rendered.disabled = plain.disabled = false;
                send("diagnostic", {code: "EditorReady"});
                break;
            case "flush":
                session.request = command.request_id;
                if (capture() && command.edit_seq === session.edit_seq) {
                    send("flush_result", {request_id: session.request,
                        markdown: session.markdown, position: position()});
                }
                break;
            case "select_source":
                if (!sourcePane.hidden && area.value === session.markdown) {
                    area.setSelectionRange(...command.position);
                }
                break;
            case "set_theme": {
                const {generation, theme_id, tokens} = command.theme;
                for (const [key, value] of Object.entries(tokens)) {
                    document.documentElement.style.setProperty("--" + key, typeof value === "number" ? value + "px" : value);
                }
                for (const editor of [ir, source]) {
                    editor.setTheme(theme_id === "dark" ? "dark" : "classic", theme_id);
                }
                session.theme = generation;
                send("theme_applied", {generation});
                break;
            }
        }
    }

    rendered.onclick = () => switchMode(false);
    plain.onclick = () => switchMode(true);
    document.addEventListener("compositionstart", () => { composing = true; }, true);
    document.addEventListener("compositionend", () => { composing = false; }, true);
    // 禁止绕过适配器的模式快捷键、富文本粘贴、拖入文件及页面内导航。
    document.addEventListener("keydown", event => {
        if (event.ctrlKey && event.altKey && /^Digit[789]$/.test(event.code)) {
            event.preventDefault();
            event.stopImmediatePropagation();
        }
    }, true);
    document.addEventListener("paste", event => {
        event.preventDefault();
        event.stopImmediatePropagation();
        const text = event.clipboardData.getData("text/plain");
        if (text) document.execCommand("insertText", false, text);
    }, true);
    document.addEventListener("drop", event => {
        event.preventDefault();
        event.stopImmediatePropagation();
    }, true);
    document.addEventListener("click", event => {
        if (event.target.closest("a")) {
            event.preventDefault();
            event.stopImmediatePropagation();
        }
    }, true);
    bridge.command.connect(receive);
    await send("ready");
}

// 页面只连接一个固定对象。失败时不向控制台打印载荷和异常。
new QWebChannel(qt.webChannelTransport, channel => {
    const bridge = channel.objects.editor;
    bridge.bootstrap(raw => {
        let config;
        // 信道数据尚未通过校验时只显示内置中文，避免显示原始异常。
        function failed() {
            document.getElementById("notice").textContent = validLanguage(config?.language)
                ? config.language.loadFailed : "本地编辑器载入失败。";
        }
        try {
            config = JSON.parse(raw);
            start(bridge, config).catch(failed);
        } catch {
            failed();
        }
    });
});
