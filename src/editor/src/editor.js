"use strict";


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
        markdown: "", theme: 0, request: 0, parts: []};
    let pages = null;
    const notice = document.getElementById("notice");
    const rendered = document.getElementById("rendered");
    const plain = document.getElementById("plain");
    const irPane = document.getElementById("ir");
    const sourcePane = document.getElementById("source");
    let baseline = "", boundary = "";
    let composing = false;
    let displaying = false;
    let switching = 0;
    let pendingMode = null;
    let acknowledged = 0;
    const positions = new Map();
    let confirmation = Promise.resolve(true);
    const undo = [], redo = [];
    let previousView = null;
    let toolbar;
    document.documentElement.lang = language.locale.replace("_", "-");
    document.querySelector("header").setAttribute("aria-label", language.toolbar);
    notice.textContent = language.loading;
    rendered.textContent = language.ir;
    plain.textContent = language.source;

    // 消息经过固定槽发送，不拼接用于执行的 JavaScript。
    function send(kind, payload = {}) {
        if (pages) {
            if (kind === "viewport") payload = pages.absolute(payload);
            if (kind === "changed" || kind === "flush_result") payload.index = session.index;
        }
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
        if (!session.loaded || composing || displaying) return false;
        const value = sourcePane.hidden ? ir.getValue() : area.value;
        if (sourcePane.hidden && value === baseline) return true;
        const text = sourcePane.hidden ? value + boundary : value;
        if (text === session.markdown) return true;
        if (!validText(text) || !validPosition(text, position())) {
            notice.textContent = language.rejected;
            return false;
        }
        if (sourcePane.hidden) baseline = value;
        pushHistory(undo, {text: session.markdown, view: previousView || positions.get(sourcePane.hidden ? "ir" : "source")});
        previousView = null;
        redo.length = 0;
        publish(text);
        codeBlocks.schedule();
        return true;
    }

    // 快速输入期间只处理最后一版，不在主窗口重新分词或跨桥传回正文。
    let statisticsTimer;

    // 发送当前序号的统计，事件不附带正文。
    function reportStatistics() {
        if (pages) pages.count();
        else send("statistics", statistics(session.markdown));
    }

    // 原生输入和格式操作都经由同一条连续序号通道通知桌面。
    function publish(text) {
        session.markdown = text;
        if (pages) session.parts[session.index] = text;
        session.edit_seq++;
        finder.clear();
        clearTimeout(statisticsTimer);
        statisticsTimer = setTimeout(reportStatistics, pages ? 300 : 80);
        outline.schedule();
        toolbar.get("undo").disabled = !undo.length;
        toolbar.get("redo").disabled = !redo.length;
        const seq = session.edit_seq;
        confirmation = send("changed", {markdown: text, position: position()}).then(accepted => {
            if (accepted) acknowledged = Math.max(acknowledged, seq);
            else notice.textContent = language.rejected;
            return accepted;
        });
    }

    const ir = await createEditor("ir", "ir", language, capture);
    const source = await createEditor("source", "sv", language, capture);
    const area = sourcePane.querySelector("textarea.vditor-sv");
    area.setAttribute("aria-label", language.source);
    irPane.setAttribute("aria-label", language.ir);

    const pre = irPane.querySelector(".vditor-ir pre");
    // 锁定版 Vditor 实际滚动的是可编辑的 pre，外层容器只负责布局。
    const reader = pre;
    const gutter = document.createElement("div");
    gutter.id = "numbers";
    gutter.setAttribute("aria-hidden", "true");
    sourcePane.append(gutter);
    const codeBlocks = codePresentation({reader, pre, sourcePane, area, gutter, send, notice});
    let outline = documentOutline({reader, pre, area, sourcePane, session, send});
    const finder = documentFind({pre, area, sourcePane, lute: ir.vditor.lute, session, codeBlocks, send});
    document.getElementById("find").onclick = () => send("open_find");

    // 只渲染当前可见的行号，滚动不重建整篇源码。
    function numbers() {
        if (sourcePane.hidden) return;
        const style = getComputedStyle(area);
        const line = parseFloat(style.lineHeight);
        const first = Math.floor(area.scrollTop / line);
        const height = Math.ceil(area.clientHeight / line) + 1;
        gutter.style.top = (parseFloat(style.paddingTop) - area.scrollTop % line) + "px";
        gutter.textContent = Array.from({length: Math.min(height, lineCount - first)},
            (_, i) => first + i + 1).join("\n");
    }
    let lineCount = 1;

    // 组字、撤销和粘贴都通过相同的输入事件更新源码行数。
    function countLines() {
        lineCount = 1 + (area.value.match(/\n/g) || []).length;
        numbers();
    }
    area.addEventListener("input", countLines);
    area.addEventListener("scroll", numbers);
    new ResizeObserver(numbers).observe(area);

    // IR 使用渲染文本节点的 UTF-16 位置，避免将隐藏语法的长度混入源码选区。
    function renderedPosition() {
        const selection = getSelection();
        if (!selection.rangeCount || !pre.contains(selection.anchorNode)
            || !pre.contains(selection.focusNode)) return positions.get("ir")?.selection ?? null;
        const range = selection.getRangeAt(0);
        const prefix = document.createRange();
        prefix.selectNodeContents(pre);
        prefix.setEnd(range.startContainer, range.startOffset);
        const start = prefix.toString().length;
        return [start, start + range.toString().length];
    }

    // 仅维护当前可见模式对应的布局，不推进编辑序号。
    function remember() {
        const state = sourcePane.hidden
            ? {mode: "ir", selection: renderedPosition(), scroll: Math.round(reader.scrollTop)}
            : {mode: "source", selection: position(), scroll: Math.round(area.scrollTop)};
        positions.set(state.mode, state);
        return state;
    }

    // 对变短或已改变的文本安全回退，禁止将光标放入代理对中间。
    function restorePosition(mode) {
        const state = positions.get(mode);
        if (!state) return;
        const range = state.selection;
        if (mode === "source") {
            if (range && validPosition(area.value, range)) area.setSelectionRange(...range);
            area.scrollTop = state.scroll;
        } else {
            if (range && validPosition(pre.textContent, range)) {
                const walker = document.createTreeWalker(pre, NodeFilter.SHOW_TEXT);
                const points = [];
                let offset = 0;
                for (let node = walker.nextNode(); node && points.length < 2; node = walker.nextNode()) {
                    while (points.length < 2 && range[points.length] <= offset + node.length) {
                        points.push([node, range[points.length] - offset]);
                    }
                    offset += node.length;
                }
                if (points.length === 2) getSelection().setBaseAndExtent(...points[0], ...points[1]);
            }
            reader.scrollTop = state.scroll;
        }
    }

    // 仅在无损或只增加一个末尾换行的情况下进入 IR，特殊块保留原文并提示。
    function display(useSource) {
        const text = session.markdown;
        let fallback = !useSource && needsPlainView(text, ir.vditor.lute);
        if (!useSource && !fallback) {
            ir.setValue(text, true);
            // Lute 在任务框后已补一个语法空格，移除 DOM 中重复的首空格。
            for (const box of pre.querySelectorAll("li.vditor-task > input")) {
                const next = box.nextSibling;
                if (next?.nodeType === Node.TEXT_NODE && next.data.startsWith(" ")) next.deleteData(0, 1);
            }
            baseline = ir.getValue();
            // 片段间空行属于原文。IR 规范化末尾换行时把分隔符单独保留。
            boundary = pages && text === baseline + "\n" ? "\n" : "";
            fallback = baseline + boundary !== text && baseline !== text + "\n";
        }
        useSource ||= fallback;
        if (useSource && area.value !== text) {
            source.setValue(text, true);
            area.value = text;
        }
        sourcePane.hidden = !useSource;
        irPane.hidden = useSource;
        rendered.setAttribute("aria-pressed", String(!useSource));
        plain.setAttribute("aria-pressed", String(useSource));
        if (useSource) countLines();
        codeBlocks.render();
        notice.textContent = fallback ? language.fallback : (language.session === "本地文档" ? "" : language.session);
    }

    // 只在无损显示完成后报告实际模式，程序化载入期间的回调不能标脏。
    function present(useSource) {
        displaying = true;
        try {
            display(useSource);
            // 先为末节创建可滚动空间，再恢复视口，最后发布对应模式的大纲。
            outline.refresh(mode => {
                restorePosition(mode);
                send("viewport", remember());
            });
        } finally {
            displaying = false;
        }
    }

    // 限制每个编辑器的撤销栈体积，单篇接近上限时仍可撤销最近的操作。
    function pushHistory(stack, entry) {
        stack.push(entry);
        let size = stack.reduce((total, item) => total + item.text.length, 0);
        while (stack.length > 100 || size > 4 * BODY_LIMIT) size -= stack.shift().text.length;
    }

    // 在原生输入之前保存视口，避免撤销后光标落在本次输入之后。
    document.addEventListener("beforeinput", event => {
        if (session.loaded && !displaying && !composing && (pre.contains(event.target) || event.target === area)) {
            previousView = remember();
        }
    }, true);

    // 仅对本次生成的表格应用锁定版 Lute 的列宽规则，让 IR 无需改写相邻原文。
    function canonicalTable(block) {
        if (!sourcePane.hidden || needsPlainView(block, ir.vditor.lute)) return block;
        const lute = ir.vditor.lute;
        const result = lute.VditorIRDOM2Md(lute.Md2VditorIRDOM(block)).trimEnd();
        return result.startsWith("|") && result.endsWith("|") ? result : block;
    }

    // 将操作作为一次编辑发布。按当前视图重建选区，渲染有损时自动保留源码。
    function applyEdit(text, view, range) {
        displaying = true;
        try {
            if (view) positions.set(view.mode, view);
            session.markdown = text;
            display(sourcePane.hidden === false);
            const mode = sourcePane.hidden ? "ir" : "source";
            if (range) {
                const selection = mode === "ir" ? irOffsets(pre, text).toIR(range) : range;
                positions.set(mode, {mode, selection, scroll: view?.scroll || 0});
            }
            const target = sourcePane.hidden ? pre : area;
            target.focus({preventScroll: true});
            restorePosition(mode);
            publish(text);
            send("viewport", remember());
        } finally {
            displaying = false;
        }
    }

    // 先收齐尚未到达 Vditor 延时回调的输入，再使用实际选区执行一个固定命令。
    function execute(command, insertion = null, savedRange = null) {
        if (!session.loaded || composing || !capture()) return;
        const view = remember();
        if (command === "toggleNumbers" || command === "copyCode") {
            codeBlocks.command(command);
            return;
        }
        const current = {text: session.markdown, view};
        previousView = null;
        if (command === "undo" || command === "redo") {
            const entry = (command === "undo" ? undo : redo).pop();
            if (!entry) return;
            pushHistory(command === "undo" ? redo : undo, current);
            applyEdit(entry.text, entry.view);
            return;
        }
        const range = savedRange || (view.mode === "ir"
            ? sourceSelection(pre, current.text, ir.vditor.lute, view.selection) : view.selection);
        if (command === "external") {
            const form = externalForm(current.text, range);
            if (form.title.length > 4096) notice.textContent = "显示文字过长，请缩短选区。";
            else send("edit_external", form);
            return;
        }
        if (command === "document") {
            send("choose_document");
            return;
        }
        if (command === "image") {
            send("choose_image");
            return;
        }
        const end = insertion && range[0] + insertion.length;
        const edit = insertion ? {
            text: current.text.slice(0, range[0]) + insertion + current.text.slice(range[1]), range: [end, end],
        } : formatMarkdown(current.text, range, command, canonicalTable);
        if (!edit || !validText(edit.text) || !validPosition(edit.text, edit.range)) {
            notice.textContent = command.startsWith("table:") ? "请在可调整的表格单元格内操作。" : language.rejected;
            (sourcePane.hidden ? pre : area).focus();
            return;
        }
        if (edit.text === current.text) return;
        pushHistory(undo, current);
        redo.length = 0;
        applyEdit(edit.text, view, edit.range);
    }
    toolbar = makeToolbar(execute, () => (sourcePane.hidden ? pre : area).focus());
    toolbar.get("undo").disabled = toolbar.get("redo").disabled = true;

    // 组字时延后切换；切换前等待最新缓冲确认，旧确认不得覆盖更新的模式意图。
    async function switchMode(useSource) {
        const intent = ++switching;
        if (composing) {
            pendingMode = useSource;
            notice.textContent = language.composing;
            return;
        }
        pendingMode = null;
        if (useSource === !sourcePane.hidden || !capture()) return;
        const seq = session.edit_seq;
        if (acknowledged !== seq && !(await confirmation)) return;
        if (intent !== switching || seq !== session.edit_seq || composing) {
            if (intent === switching) notice.textContent = language.rejected;
            return;
        }
        remember();
        if (!useSource && session.protected && rendered.dataset.confirm !== session.index + ":" + seq) {
            notice.textContent = "仅渲染当前段，其他段原文保留。再次点击即时渲染以继续。";
            rendered.dataset.confirm = session.index + ":" + seq;
            return;
        }
        delete rendered.dataset.confirm;
        present(useSource);
    }

    // 翻段后旧 DOM 选区不再适用，编辑历史按段隔离，避免把另一段原文写回当前段。
    const histories = new Map();
    let previousIndex = 0;
    // 从对应段取回有界的撤销记录，切换本身不增加编辑序号。
    function showSegment(source) {
        histories.set(previousIndex, [undo.splice(0), redo.splice(0)]);
        while (histories.size > 4) histories.delete(histories.keys().next().value);
        previousIndex = session.index;
        const saved = histories.get(session.index);
        if (saved) {
            undo.push(...saved[0]);
            redo.push(...saved[1]);
            histories.delete(session.index);
        }
        toolbar.get("undo").disabled = !undo.length;
        toolbar.get("redo").disabled = !redo.length;
        previousView = null;
        positions.clear();
        finder.clear();
        positions.set(source ? "source" : "ir", {mode: source ? "source" : "ir", selection: [0, 0], scroll: 0});
        present(source);
    }

    // 所有命令先校验版本、当前序号和精确的字段集合，再交给固定分支。
    function receive(raw) {
        const command = JSON.parse(raw);
        if (!accepts(command, session)) return;
        switch (command.kind) {
            case "segment":
                session.parts.push(command.markdown);
                send("received", {index: command.index});
                break;
            case "assemble":
            case "load":
                if (command.kind === "assemble") {
                    pages = outline = segmentedEditor({session, area, pre, ir, sourcePane, codeBlocks,
                        send, capture, show: showSegment, notice});
                    pages.load(command);
                    previousIndex = session.index;
                } else session.markdown = command.markdown;
                if (command.viewport) positions.set(command.viewport.mode, command.viewport);
                present(command.viewport?.mode === "source");
                session.loaded = true;
                reportStatistics();
                const header = document.querySelector("header");
                new ResizeObserver(() => {
                    send("toolbar_height", {height: header.offsetHeight});
                }).observe(header);
                rendered.disabled = plain.disabled = false;
                send("diagnostic", {code: "EditorReady"});
                // 首次主题确认表示正文已按指定样式完成布局，保持桌面启动探测的就绪语义。
                if (session.theme) send("theme_applied", {generation: session.theme});
                break;
            case "flush":
                session.request = command.request_id;
                if (capture() && command.edit_seq === session.edit_seq) {
                    send("viewport", remember());
                    send("flush_result", {request_id: command.request_id,
                        markdown: session.markdown, position: position()});
                }
                break;
            case "toggle_mode":
                switchMode(sourcePane.hidden);
                break;
            case "apply_external":
                if (capture() && command.edit_seq === session.edit_seq) {
                    execute("insert", externalMarkdown(command.title, command.uri), command.position);
                }
                break;
            case "insert_document":
                execute("insert", "[" + linkLabel(command.title) + "](" + command.uri + ")");
                break;
            case "insert_image":
                execute("insert", "![图片](" + command.uri + ")");
                break;
            case "find":
                if (command.action === "clear" || (capture() && command.edit_seq === session.edit_seq)) {
                    document.body.classList.toggle("finding", command.action !== "clear");
                    if (pages) pages.find(command);
                    else finder.run(command);
                }
                break;
            case "goto_heading":
                if (!composing && capture() && command.edit_seq === session.edit_seq) {
                    outline.go(command.heading_id, command.offset);
                    send("viewport", remember());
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
                if (session.loaded) send("theme_applied", {generation});
                break;
            }
        }
    }

    rendered.onclick = () => switchMode(false);
    plain.onclick = () => switchMode(true);
    document.addEventListener("compositionstart", () => { composing = true; }, true);
    document.addEventListener("compositionend", () => {
        composing = false;
        // 等编辑控件处理完最后一个输入事件，再读取已提交文字。
        setTimeout(() => {
            if (composing) return;
            capture();
            if (pendingMode !== null) switchMode(pendingMode);
        }, 0);
    }, true);
    // 记录滚动和光标移动供正常退出恢复，关页前另有强制刷新。
    let viewportTimer;
    function scheduleViewport() {
        clearTimeout(viewportTimer);
        viewportTimer = setTimeout(() => {
            if (session.loaded && !composing && !displaying) send("viewport", remember());
        }, 100);
    }
    document.addEventListener("selectionchange", scheduleViewport);
    reader.addEventListener("scroll", scheduleViewport);
    area.addEventListener("scroll", scheduleViewport);
    // 禁止绕过适配器的模式快捷键、富文本粘贴、拖入文件及页面内导航。
    document.addEventListener("keydown", event => {
        if (event.ctrlKey && !event.altKey && !event.shiftKey && !event.isComposing && !composing
            && (pre.contains(event.target) || area === event.target)) {
            if (event.code === "KeyF") {
                event.preventDefault();
                event.stopImmediatePropagation();
                send("open_find");
                return;
            }
            const command = {KeyB: "bold", KeyZ: "undo", KeyY: "redo"}[event.code];
            if (command) {
                event.preventDefault();
                event.stopImmediatePropagation();
                execute(command);
                return;
            }
        }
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
        const uri = clickedLink(event, pre, area);
        if (uri || event.target.closest("a")) {
            event.preventDefault();
            event.stopImmediatePropagation();
            if (uri && capture()) send("link_clicked", {uri});
        }
    }, true);
    // 失败占位不写入正文属性，保留原始替代文字与地址。
    document.addEventListener("error", event => {
        if (event.target instanceof HTMLImageElement && pre.contains(event.target)) {
            notice.textContent = "图片缺失或无法读取，已保留原引用。";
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
