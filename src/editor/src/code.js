"use strict";

// 限定本次发布实测过的语言。未知名、数学及 Mermaid 均不做自动探测或外部加载。
function codeLanguage(raw) {
    const key = raw.toLowerCase();
    const names = new Map([["cpp", "C++"], ["c", "C"], ["python", "Python"], ["javascript", "JavaScript"],
        ["sql", "SQL"], ["bash", "Bash"], ["cmake", "CMake"], ["json", "JSON"], ["xml", "XML"], ["yaml", "YAML"]]);
    const alias = new Map([["c++", "cpp"], ["py", "python"], ["js", "javascript"], ["sh", "bash"], ["yml", "yaml"]]);
    const id = alias.get(key) || key;
    return names.has(id) ? {id, label: names.get(id)} : {id: null, label: raw ? raw + " · 纯文本" : "纯文本"};
}

// 本地高亮仅提取颜色区间。任何异常、超长块或原文不一致均保留纯文本。
function colorRanges(value, language) {
    if (!language || !value || value.length > 65536 || !window.hljs) return [];
    try {
        const template = document.createElement("template");
        template.innerHTML = hljs.highlight(value, {language, ignoreIllegals: true}).value;
        if (template.content.textContent !== value) return [];
        const walker = document.createTreeWalker(template.content, NodeFilter.SHOW_TEXT);
        let offset = 0;
        const ranges = [];
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
            const type = node.parentElement?.closest("span")?.className || "";
            let name = "identifier";
            if (/keyword|literal|selector-tag|meta/.test(type)) name = "keyword";
            else if (/string|number|regexp/.test(type)) name = "string";
            else if (/comment|punctuation/.test(type)) name = "comment";
            if (type) ranges.push({name, from: offset, to: offset + node.length});
            offset += node.length;
        }
        return ranges;
    } catch {
        return [];
    }
}

// 代码控件与正文分离。IR 以 CSS 高亮范围绘制，源码在透明输入框下显示等宽、同步滚动的原文副本。
function codePresentation({reader, pre, sourcePane, area, gutter, send, notice}) {
    const layer = document.createElement("div");
    layer.className = "code-layer";
    reader.parentElement.append(layer);
    const mirror = document.createElement("pre");
    mirror.className = "source-colors";
    mirror.setAttribute("aria-hidden", "true");
    sourcePane.prepend(mirror);
    const bars = [];
    const hidden = new Set();
    const colors = new Map();
    const supported = Boolean(window.Highlight && CSS.highlights);
    let pending = 0, finding = false;

    // 同一份 Markdown 只取代码正文，保留缩进、空行和末尾换行，拒绝空块。
    async function copy(value, button) {
        const ok = value && await send("copy_code", {text: value});
        if (button) {
            button.textContent = ok ? VditorI18n.copied : "无法复制";
            setTimeout(() => { button.textContent = VditorI18n.copy; }, 1400);
        } else {
            notice.textContent = ok ? VditorI18n.copied : "请将光标移入非空代码块。";
        }
    }

    // 只在独立文字节点上建立绘制范围，不切割或替换任何可编辑节点。
    function paint(node, language) {
        if (!supported || !node || node.nodeType !== Node.TEXT_NODE) return;
        for (const part of colorRanges(node.data, language)) {
            const range = document.createRange();
            range.setStart(node, part.from);
            range.setEnd(node, part.to);
            colors.get(part.name).add(range);
        }
    }

    // 让高亮副本的可见范围与 textarea 去除滚动条后的内容宽高完全一致。
    function scrollSource() {
        if (!area.classList.contains("colored")) return;
        mirror.style.width = area.clientWidth + "px";
        mirror.style.height = area.clientHeight + "px";
        mirror.scrollTop = area.scrollTop;
        mirror.scrollLeft = area.scrollLeft;
    }

    // 每个片段使用原始源码切片，不能把语法染色器生成的内容直接放进页面。
    function sourceColors() {
        mirror.replaceChildren();
        const text = area.value;
        const blocks = fencedBlocks(text);
        const active = supported && (finding || blocks.length > 0);
        area.classList.toggle("colored", active);
        mirror.hidden = !active;
        if (!active) return;
        let last = 0;
        for (const block of blocks) {
            const content = document.createTextNode(text.slice(block.content, block.stop));
            const open = document.createElement("span");
            open.textContent = text.slice(block.start, block.content);
            const close = document.createElement("span");
            close.textContent = text.slice(block.stop, block.end);
            mirror.append(text.slice(last, block.start), open, content, close);
            paint(content, codeLanguage(block.name).id);
            last = block.end;
        }
        mirror.append(text.slice(last));
        scrollSource();
    }

    // 滚动时只调整工具和行号的坐标，不重新分词。
    function relocate() {
        const outer = layer.getBoundingClientRect();
        for (const {box, block} of bars) {
            const rect = block.getBoundingClientRect();
            box.style.left = (rect.left - outer.left) + "px";
            box.style.top = (rect.top - outer.top) + "px";
            box.style.width = rect.width + "px";
        }
    }

    // 行号是仅用于展示的列，开关不改变选区、编辑序号或原始代码。
    function setNumbers(item, visible) {
        if (visible) hidden.delete(item.index);
        else hidden.add(item.index);
        item.toggle.setAttribute("aria-pressed", String(visible));
        item.numbers.hidden = !visible;
        item.block.classList.toggle("without-numbers", !visible);
    }

    // 信息栏附着于实际代码块的可视区域，所有按钮均可通过键盘聚焦。
    function decorate(block, index) {
        const code = block.querySelector("pre.vditor-ir__marker--pre > code");
        if (!code) return;
        const language = codeLanguage((block.querySelector('[data-type="code-block-info"]')?.textContent || "")
            .replaceAll("\u200b", "").trim().split(/\s/)[0]);
        const box = document.createElement("div");
        box.className = "code-bar";
        const title = document.createElement("span");
        title.textContent = language.label;
        const numbers = document.createElement("span");
        numbers.className = "code-numbers";
        numbers.setAttribute("aria-hidden", "true");
        const count = code.textContent.replace(/\n$/, "").split("\n").length;
        numbers.textContent = Array.from({length: count}, (_, i) => i + 1).join("\n");
        const toggle = document.createElement("button");
        toggle.title = "切换代码行号";
        toggle.setAttribute("aria-label", toggle.title);
        toggle.textContent = "行号";
        const button = document.createElement("button");
        button.className = "copy-code";
        button.textContent = VditorI18n.copy;
        button.setAttribute("aria-label", "复制代码");
        button.onclick = () => copy(code.textContent, button);
        box.onmousedown = event => event.preventDefault();
        box.append(title, toggle, button, numbers);
        layer.append(box);
        const item = {box, block, toggle, numbers, code, index};
        bars.push(item);
        setNumbers(item, !hidden.has(index));
        toggle.onclick = () => setNumbers(item, hidden.has(index));
        if (code.childNodes.length === 1) paint(code.firstChild, language.id);
    }

    // 每次正文更新清掉旧范围，IR 和源码不会同时持有另一模式的高亮 DOM。
    function render() {
        clearTimeout(pending);
        layer.replaceChildren();
        bars.length = 0;
        if (supported) {
            for (const name of ["identifier", "keyword", "string", "comment"]) {
                const highlight = new Highlight();
                colors.set(name, highlight);
                CSS.highlights.set("code-" + name, highlight);
            }
        }
        if (!sourcePane.hidden) sourceColors();
        else {
            mirror.replaceChildren();
            pre.querySelectorAll('[data-type="code-block"]').forEach(decorate);
            relocate();
        }
    }

    // 输入法和快速键入期间先显示原生文字，再合并刷新着色，避免旧副本遮住新输入。
    function schedule() {
        area.classList.remove("colored");
        mirror.hidden = true;
        clearTimeout(pending);
        pending = setTimeout(render, 70);
    }

    // 从代码菜单操作当前选区所在块，源码保持纯文本输入和文档连续行号。
    function command(key) {
        if (!sourcePane.hidden) {
            if (key === "toggleNumbers") gutter.hidden = !gutter.hidden;
            else {
                const block = fencedBlocks(area.value).find(b => area.selectionStart >= b.start && area.selectionStart <= b.end);
                copy(block ? area.value.slice(block.content, block.stop) : "");
            }
            area.focus();
        } else {
            const item = bars.find(row => row.block.contains(getSelection().anchorNode));
            if (!item) notice.textContent = "请将光标移入代码块。";
            else if (key === "toggleNumbers") setNumbers(item, hidden.has(item.index));
            else copy(item.code.textContent);
            pre.focus();
        }
    }

    reader.addEventListener("scroll", relocate);
    area.addEventListener("scroll", scrollSource);
    area.addEventListener("input", schedule);
    new ResizeObserver(relocate).observe(pre);
    new ResizeObserver(scrollSource).observe(area);
    // 查找与代码高亮共享一个镜像，先完成待处理的输入刷新，避免异步销毁范围。
    function forFind(enabled) {
        finding = enabled;
        if (!sourcePane.hidden) render();
        return mirror;
    }
    return {render, schedule, command, forFind};
}

if (typeof module !== "undefined") module.exports = {codeLanguage};
