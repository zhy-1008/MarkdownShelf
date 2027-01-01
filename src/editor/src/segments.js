"use strict";

// 按全局 UTF-16 位置找段。边界属于下一段，文末属于最后一段。
function segmentAt(parts, offset) {
    let index = 0, start = 0;
    while (index + 1 < parts.length && start + parts[index].length <= offset) {
        start += parts[index++].length;
    }
    return {index, start};
}

// 同一编辑会话只为当前段建立 DOM。其它段保留原文，统计、查找与大纲仍以全文为准。
function segmentedEditor({session, area, pre, ir, sourcePane, codeBlocks, send, capture, show, notice}) {
    const {parts} = session;
    const nav = document.getElementById("segments");
    const previous = document.getElementById("previous"), next = document.getElementById("next");
    const outline = document.getElementById("outline");
    let start = 0, revision = -1, timer, truncated = false, current = null;
    let signature = "", number = 0, total = 0, enabled = false;

    // 分段切换不构成编辑，只有当前段有效原文进入本地控件。
    function select(index) {
        session.index = index;
        session.markdown = parts[index];
        start = 0;
        for (let i = 0; i < index; i++) start += parts[i].length;
        previous.disabled = !index;
        next.disabled = index === parts.length - 1;
        nav.querySelector("span").textContent = (index + 1) + " / " + parts.length;
    }

    // 源码选区以整篇坐标恢复，过期的跨段选区只还原起点。
    function load(command) {
        nav.hidden = false;
        session.protected = command.protected;
        nav.querySelector("strong").textContent = command.protected ? "受保护源码 · 保存整篇" : "分段编辑 · 保存整篇";
        const view = command.viewport;
        select(segmentAt(parts, view.selection?.[0] || 0).index);
        if (view.selection) {
            view.selection = view.selection.map(n => Math.min(n - start, session.markdown.length));
        }
        enabled = !command.protected;
        outline.hidden = enabled;
        return view;
    }

    // 只在跨桥时换算绝对选区，段内命令与撤销历史仍使用局部坐标。
    function absolute(view) {
        return {...view, selection: view.selection?.map(n => n + start) || [start, start]};
    }

    // 按段累计，跨段的词保持连续。计算期间允许下一次输入、滚动或取消。
    async function count() {
        const seq = session.edit_seq;
        const state = {};
        for (let i = 0; i < parts.length; i++) {
            if (seq !== session.edit_seq) return;
            Object.assign(state, statistics(parts[i], state));
            if (i % 2 === 1) await new Promise(resolve => setTimeout(resolve, 0));
        }
        if (seq === session.edit_seq) {
            const {words, characters, lines} = state;
            send("statistics", {words, characters, lines});
        }
    }

    // 用全局行首偏移计算阅读线，避免把每段的第一个标题当作首节。
    function sync(full) {
        if (revision !== session.edit_seq) return;
        let offset = start;
        if (!sourcePane.hidden) {
            const rows = Math.floor(area.scrollTop / parseFloat(getComputedStyle(area).lineHeight));
            for (let n = 0; n < rows; n++) {
                const end = session.markdown.indexOf("\n", offset - start);
                if (end < 0) break;
                offset = start + end + 1;
            }
        } else {
            const top = pre.getBoundingClientRect().top + parseFloat(getComputedStyle(pre).paddingTop);
            let index = session.headings.findIndex(row => row.offset >= start);
            for (const node of pre.querySelectorAll("h1,h2,h3,h4,h5,h6")) {
                if (node.getBoundingClientRect().top > top + 1 || !session.headings[index]) break;
                offset = session.headings[index++].offset;
            }
        }
        const value = sectionAt(session.headings.map(row => row.offset), offset);
        if (!full && current === value) return;
        current = value;
        const headings = full ? session.headings.map(({level, title, offset}) => ({level, title, offset})) : null;
        send("outline_sync", {mode: sourcePane.hidden ? "ir" : "source", headings, current_heading_id: value, truncated});
    }

    // 保护路径只在用户请求后解析大纲，之后沿用防抖更新。
    function refresh(restore) {
        clearTimeout(timer);
        if (enabled && revision !== session.edit_seq) {
            const result = scanHeadings(parts.join(""));
            session.headings = result.rows;
            truncated = result.truncated;
            revision = session.edit_seq;
        }
        if (restore) restore(sourcePane.hidden ? "ir" : "source");
        sync(true);
    }

    // 视口移动不触发整篇重建。
    function schedule() {
        if (!enabled) return;
        clearTimeout(timer);
        timer = setTimeout(refresh, 300);
    }

    // 已确认输入再翻段，避免将未完成的组字或超限文字静默替换掉。
    function move(index, source = !sourcePane.hidden) {
        if (!capture() || index < 0 || index >= parts.length) return false;
        if (index !== session.index || source !== !sourcePane.hidden) {
            select(index);
            show(source);
        }
        return true;
    }

    // 目标在其它段时先装载。大纲的源码锚点不依赖同名标题。
    function go(id, offset) {
        const {index} = segmentAt(parts, offset);
        if (revision !== session.edit_seq || !move(index)) return;
        if (sourcePane.hidden) {
            const first = session.headings.findIndex(row => row.offset >= start);
            const node = pre.querySelectorAll("h1,h2,h3,h4,h5,h6")[id - first];
            if (node) {
                node.scrollIntoView();
                getSelection().collapse(node, 0);
                return;
            }
            if (!move(index, true)) return;
        }
        const local = offset - start;
        area.setSelectionRange(local, local);
        area.scrollTop = (area.value.slice(0, local).split("\n").length - 1) * parseFloat(getComputedStyle(area).lineHeight);
    }

    // 全文按字面量扫描，仅保留目标和末项，避免高频词产生数百万个 DOM Range。
    function find(query) {
        session.findRequest = query.request_id;
        const key = JSON.stringify([query.text, query.match_case, query.whole_word, query.mode, session.edit_seq]);
        if (key !== signature) number = total = 0;
        signature = key;
        const step = query.action === "previous" ? -1 : query.action === "next" ? 1 : 0;
        const wanted = total ? (number - 1 + step + total) % total + 1 : step < 0 ? -1 : 1;
        let target, last, omitted = false;
        total = number = 0;
        CSS.highlights.delete("find-active");
        if (query.text && query.action !== "clear") {
            if (query.mode === "source") {
                occurrences(parts.join(""), query, (from, to) => {
                    total++;
                    if (total === wanted || wanted < 0) target = {from, to};
                });
            } else {
                const template = document.createElement("template");
                for (let i = 0; i < parts.length; i++) {
                    const text = parts[i];
                    if (needsPlainView(text, ir.vditor.lute)) {
                        omitted = true;
                        continue;
                    }
                    template.innerHTML = ir.vditor.lute.Md2VditorIRDOM(text);
                    const hits = findHits(text, findGroups(template.content, text), query);
                    if (hits.length) last = {index: i, hit: hits.length - 1};
                    if (total < wanted && wanted <= total + hits.length) target = {index: i, hit: wanted - total - 1};
                    total += hits.length;
                }
                if (wanted < 0) target = last;
            }
        } else codeBlocks.forFind(false);
        if (target) {
            number = wanted < 0 ? total : wanted;
            let ranges = [];
            if (query.mode === "source") {
                if (!move(segmentAt(parts, target.from).index, true)) return;
                const from = target.from - start, to = Math.min(area.value.length, target.to - start);
                const project = sourceRanges(codeBlocks.forFind(true));
                ranges = [project({from, size: to - from})];
                area.setSelectionRange(from, to);
                if (to < target.to - start) notice.textContent = "命中延续至下一段。";
            } else {
                if (!move(target.index, false)) return;
                const spans = findHits(session.markdown, findGroups(pre, session.markdown), query)[target.hit];
                for (const span of spans || []) {
                    const range = document.createRange();
                    range.setStart(span.node, span.local);
                    range.setEnd(span.node, span.local + span.size);
                    ranges.push(range);
                }
            }
            if (ranges[0]) {
                CSS.highlights.set("find-active", new Highlight(...ranges));
                const pane = sourcePane.hidden ? pre : area;
                const rect = ranges[0].getBoundingClientRect(), bounds = pane.getBoundingClientRect();
                pane.scrollTop += rect.top - bounds.top - pane.clientHeight / 2;
                pane.scrollLeft += rect.left - bounds.left - pane.clientWidth / 3;
            } else omitted = true;
        }
        send("find_result", {request_id: query.request_id, mode: query.mode, current: number, total, omitted});
    }

    previous.onclick = () => move(session.index - 1);
    next.onclick = () => move(session.index + 1);
    area.addEventListener("scroll", () => sync(false));
    pre.addEventListener("scroll", () => sync(false));
    outline.onclick = () => {
        enabled = true;
        outline.hidden = true;
        refresh();
    };
    // 预览使用当前段的受控转换结果。原始 HTML 与不可安全解析的片段仅显示原文。
    document.getElementById("preview").onclick = () => {
        if (!capture()) return;
        const dialog = document.getElementById("sample"), article = dialog.querySelector("article");
        const text = session.markdown;
        if (needsPlainView(text, ir.vditor.lute)) article.textContent = text;
        else article.innerHTML = ir.vditor.lute.Md2VditorIRDOM(text);
        dialog.querySelector("button").onclick = () => dialog.close();
        dialog.showModal();
    };
    return {absolute, count, find, go, load, refresh, schedule};
}

if (typeof module !== "undefined") module.exports = {segmentAt};
