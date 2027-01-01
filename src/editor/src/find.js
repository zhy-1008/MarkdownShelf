"use strict";

// 只匹配字面量。Unicode 字母、组合标记、数字和下划线视作词内字符。
function occurrences(text, query, visit) {
    if (!query.text) return;
    const pattern = query.text.replace(/[.*+?^{}$()|[\]\\]/g, "\\$&");
    const word = "[\\p{L}\\p{M}\\p{N}_]";
    const expression = query.whole_word ? "(?<!" + word + ")" + pattern + "(?!" + word + ")" : pattern;
    for (const hit of text.matchAll(new RegExp(expression, query.match_case ? "gu" : "giu"))) {
        visit(hit.index, hit.index + hit[0].length);
    }
}

// 将共同命中拆为若干原文区间。源码独有命中须实际穿过非正文字符。
function findHits(markdown, groups, query) {
    const visible = new Uint8Array(markdown.length);
    const hits = [];
    for (const parts of groups) {
        let length = 0, first = 0;
        for (const part of parts) {
            part.start = length;
            length += part.value.length;
            if (part.offset >= 0) visible.fill(1, part.offset, part.offset + part.value.length);
        }
        occurrences(parts.map(part => part.value).join(""), query, (start, end) => {
            while (parts[first].start + parts[first].value.length <= start) first++;
            const spans = [];
            for (let i = first; i < parts.length && parts[i].start < end; i++) {
                const part = parts[i];
                const a = Math.max(start - part.start, 0);
                const b = Math.min(end - part.start, part.value.length);
                spans.push({from: part.offset < 0 ? -1 : part.offset + a, size: b - a,
                    node: part.node, local: a + (part.skip || 0)});
            }
            hits.push(spans);
        });
    }
    if (query.mode === "source") {
        occurrences(markdown, query, (from, end) => {
            if (visible.subarray(from, end).includes(0)) hits.push([{from, size: end - from}]);
        });
        hits.sort((a, b) => a[0].from - b[0].from);
    }
    return hits;
}

// 遍历锁定版 IR，隐藏标记只推进源码坐标，不纳入共同段。
function findGroups(root, markdown) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const groups = [];
    let source = 0, previous = null;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const parent = node.parentElement;
        const value = node.data.replace(/^\u200b+/, "");
        if (!value || !parent || parent.closest(".vditor-ir__preview")) continue;
        const offset = markdown.indexOf(value, source);
        if (offset >= 0) source = offset + value.length;
        if (parent.closest('.vditor-ir__marker,[data-type="code-block"] > span,[data-type="img"]')) continue;
        const block = parent.closest("p,li,td,th,h1,h2,h3,h4,h5,h6,pre,blockquote") || root;
        if (block !== previous) groups.push([]);
        groups.at(-1).push({value, offset, node, skip: node.length - value.length});
        previous = block;
    }
    return groups;
}

// 将有颜色的源码副本索引为连续文字，避免改动 textarea 的原生选区。
function sourceRanges(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const entries = [];
    let end = 0;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        entries.push({node, start: end, end: end += node.length});
    }
    // 找到包含指定 UTF-16 位置的唯一非空叶子。
    function point(offset) {
        let low = 0, high = entries.length;
        while (low < high) {
            const mid = (low + high) >> 1;
            if (entries[mid].end <= offset) low = mid + 1;
            else high = mid;
        }
        return entries[low];
    }
    return ({from, size}) => {
        const a = point(from), b = point(from + size - 1);
        if (!a || !b || from < 0) return null;
        const range = document.createRange();
        range.setStart(a.node, from - a.start);
        range.setEnd(b.node, from + size - b.start);
        return range;
    };
}

// 每个页面只保留最后一次逻辑命中的源码锚点，范围随查询和视图重建。
function documentFind({pre, area, sourcePane, lute, session, codeBlocks, send}) {
    let anchor = -1, signature = "";

    // 清除绘制无需改变光标、撤销栈或正文。
    function clear() {
        CSS.highlights.delete("find-all");
        CSS.highlights.delete("find-active");
    }

    // 按真实矩形滚动两轴，围栏代码还有独立的水平滚动容器。
    function reveal(range, source) {
        const rect = range.getBoundingClientRect();
        const pane = source ? area : pre;
        const bounds = pane.getBoundingClientRect();
        pane.scrollTop += rect.top - bounds.top - pane.clientHeight / 2;
        const horizontal = source ? area : range.startContainer.parentElement.closest("pre");
        if (horizontal) {
            const box = horizontal.getBoundingClientRect();
            if (rect.left < box.left || rect.right > box.right) {
                horizontal.scrollLeft += rect.left - box.left - horizontal.clientWidth / 3;
            }
        }
    }

    // 跳转前在已确认缓冲重建映射。不能还原的区间不计入可跳转数量。
    function run(query) {
        const source = !sourcePane.hidden;
        if (query.mode !== (source ? "source" : "ir")) return;
        session.findRequest = query.request_id;
        clear();
        const key = JSON.stringify([query.text, query.match_case, query.whole_word]);
        if (key !== signature) anchor = -1;
        signature = key;
        const text = session.markdown;
        const matches = [];
        let omitted = false;
        if (query.text && query.action !== "clear") {
            let root = pre, project;
            if (source) {
                const template = document.createElement("template");
                if (!needsPlainView(text, lute)) template.innerHTML = lute.Md2VditorIRDOM(text);
                root = template.content;
                project = sourceRanges(codeBlocks.forFind(true));
            }
            for (const spans of findHits(text, findGroups(root, text), query)) {
                const ranges = spans.map(part => {
                    if (source) return project(part);
                    const range = document.createRange();
                    range.setStart(part.node, part.local);
                    range.setEnd(part.node, part.local + part.size);
                    return range;
                });
                if (ranges.some(r => !r || (!source && !r.getClientRects().length))) omitted = true;
                else matches.push({offset: spans[0].from, ranges});
            }
        } else {
            anchor = -1;
            codeBlocks.forFind(false);
        }
        const total = matches.length;
        let index = matches.findIndex(hit => hit.offset === anchor && anchor >= 0);
        if (total) {
            const step = query.action === "next" ? 1 : query.action === "previous" ? -1 : 0;
            index = index < 0 ? (step < 0 ? total - 1 : 0) : (index + step + total) % total;
            anchor = matches[index].offset;
            const all = new Highlight(), current = new Highlight();
            all.priority = 2;
            current.priority = 3;
            for (const hit of matches) for (const range of hit.ranges) {
                (hit === matches[index] ? current : all).add(range);
            }
            CSS.highlights.set("find-all", all);
            CSS.highlights.set("find-active", current);
            reveal(matches[index].ranges[0], source);
        }
        send("find_result", {request_id: query.request_id, mode: query.mode, current: index + 1, total, omitted});
    }
    return {run, clear};
}

if (typeof module !== "undefined") module.exports = {findHits};
