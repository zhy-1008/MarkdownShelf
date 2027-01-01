"use strict";

// 消息上限与桌面一致，过量标题只截断导航，编辑和保存保留完整原文。
const OUTLINE_LIMIT = 4096;

// 去掉常用行内样式和链接目标，纯文本标题仅用于显示，身份与跳转均使用原文锚点。
function headingLabel(value) {
    // 限定行内标记的匹配窗口，避免超长未闭合标记拖慢整个大纲。
    const sample = value.slice(0, 2048).replace(/[\uD800-\uDBFF]$/, "");
    const label = sample.replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
        .replace(/(\*\*|__|~~|`+|\*)(.+?)\1/g, "$2").replace(/\\([\\*#`_])/g, "$1").trim();
    return Array.from(label || "未命名标题").slice(0, 512).join("");
}

// 以源码行而非标题字符串确定身份。支持 ATX 和 Setext，过滤缩进、围栏和注释内的伪标题。
function scanHeadings(text) {
    const rows = [];
    const lines = text.split("\n");
    let offset = 0, fence = null, comment = false, paragraph = null;
    const metadata = lines[0] === "---" ? lines.indexOf("---", 1) : -1;
    // 仅按来源顺序追加，跳级与父子关系由右栏基于真实深度建树。
    function add(level, value, position, line) {
        rows.push({level, title: headingLabel(value), offset: position, line});
    }
    for (let line = 0; line < lines.length; line++) {
        if (rows.length > OUTLINE_LIMIT) break;
        const raw = lines[line];
        const start = offset;
        offset += raw.length + 1;
        if (line <= metadata) continue;
        let content = raw;
        let quote = 0;
        // 只剥离围栏外层的引用符，代码正文中的引用符不能提前闭合围栏。
        while ((!fence || quote < fence.quote) && /^ {0,3}>/.test(content)) {
            content = content.replace(/^ {0,3}>[ \t]?/, "");
            quote++;
        }
        if (fence && quote < fence.quote) fence = null;
        if (fence) {
            const end = /^ {0,3}(`+|~+)[ \t]*$/.exec(content);
            if (end && end[1][0] === fence.mark[0] && end[1].length >= fence.mark.length) fence = null;
            continue;
        }
        if (comment || /^ {0,3}<!--/.test(content)) {
            comment = !content.includes("-->");
            paragraph = null;
            continue;
        }
        if (/^(?: {4}| {0,3}\t|\s*$)/.test(content)) {
            paragraph = null;
            continue;
        }
        const list = /^ {0,3}(?:[-+*]|\d{1,9}[.)])[ \t]+/.exec(content);
        if (list) content = content.slice(list[0].length);
        const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(content);
        if (marker && (marker[1][0] !== "`" || !marker[2].includes("`"))) {
            fence = {mark: marker[1], quote};
            paragraph = null;
            continue;
        }
        const heading = /^ {0,3}(#{1,6})([ \t].*|$)/.exec(content);
        const underline = /^ {0,3}(=+|-+)[ \t]*$/.exec(content);
        if (heading) {
            add(heading[1].length, heading[2].replace(/[ \t]+#+[ \t]*$/, ""), start, line);
            paragraph = null;
        } else if (underline && paragraph && paragraph.quote === quote) {
            add(underline[1][0] === "=" ? 1 : 2, paragraph.text.join(" "), paragraph.start, paragraph.line);
            paragraph = null;
        } else if (list || underline || /^ {0,3}(?:[*_][ \t]*){3,}$/.test(content)) {
            paragraph = null;
        } else {
            if (!paragraph || paragraph.quote !== quote) paragraph = {start, line, quote, text: []};
            paragraph.text.push(content.trim());
        }
    }
    return {rows: rows.slice(0, OUTLINE_LIMIT), truncated: rows.length > OUTLINE_LIMIT};
}

// 依据顶部阅读线定位最近经过的章节。首标题之前返回空值。
function sectionAt(positions, reading) {
    let low = 0, high = positions.length;
    while (low < high) {
        const middle = Math.floor((low + high) / 2);
        if (positions[middle] <= reading + 0.5) low = middle + 1;
        else high = middle;
    }
    return low ? low - 1 : null;
}

// 每个页面独立维护原文锚点和可见坐标。滚动时只更新当前序号，编辑后再重算标题。
function documentOutline({reader, pre, area, sourcePane, session, send}) {
    let rows = [], locations = [], nodes = [], current = null;
    let visible = [], coordinates = [];
    let timer, frame, revision = -1, mode, truncated = false;

    // 以两端真实排版换算阅读位置，末节允许向上滚动至阅读线。
    function measure() {
        if (mode === "source") {
            const style = getComputedStyle(area);
            const height = parseFloat(style.lineHeight);
            locations = rows.map(row => row.line * height);
        } else {
            const top = reader.getBoundingClientRect().top + parseFloat(getComputedStyle(pre).paddingTop);
            const headings = pre.querySelectorAll("h1,h2,h3,h4,h5,h6");
            let at = 0;
            nodes = rows.map(row => headings[at]?.tagName === "H" + row.level ? headings[at++] : null);
            locations = nodes.map(node => node
                ? Math.max(0, node.getBoundingClientRect().top - top + reader.scrollTop) : null);
        }
        // 未找到实际节点时跳过该锚点，保持二分查找有序，后续同名标题继续使用原序号。
        visible = [];
        coordinates = [];
        for (let i = 0; i < locations.length; i++) {
            if (!Number.isFinite(locations[i])) continue;
            visible.push(i);
            coordinates.push(locations[i]);
        }
    }

    // 只有正文与当前可见模式一致的快照才允许同步，滚动不重复传输整张标题表。
    function sync(full) {
        if (revision !== session.edit_seq || mode !== (sourcePane.hidden ? "ir" : "source")) return;
        const scroll = mode === "source" ? area.scrollTop : reader.scrollTop;
        const section = sectionAt(coordinates, scroll);
        const next = section === null ? null : visible[section];
        if (!full && next === current) return;
        current = next;
        const headings = full ? rows.map(({level, title, offset}) => ({level, title, offset})) : null;
        send("outline_sync", {mode, headings, current_heading_id: current, truncated});
    }

    // 通过协议里的序号和源码偏移双重定位，避免同名标题或旧选区错跳。
    function go(id, offset, focus = true) {
        if (session.edit_seq !== revision || rows[id]?.offset !== offset) return;
        measure();
        if (!Number.isFinite(locations[id])) return;
        if (mode === "source") {
            if (focus) {
                area.focus({preventScroll: true});
                area.setSelectionRange(offset, offset);
            }
            area.scrollTop = locations[id];
        } else {
            if (focus) {
                pre.focus({preventScroll: true});
                const node = nodes[id];
                getSelection().collapse(node, node.firstElementChild?.dataset.type === "heading-marker" ? 1 : 0);
            }
            reader.scrollTop = locations[id];
        }
        sync(false);
    }

    // 布局切换时保留正在阅读的章节。标题没有改变时复用同一组源码锚点。
    function refresh(restoreView) {
        clearTimeout(timer);
        const previous = mode;
        const unchanged = revision === session.edit_seq;
        mode = sourcePane.hidden ? "ir" : "source";
        if (!unchanged) {
            ({rows, truncated} = scanHeadings(session.markdown));
            revision = session.edit_seq;
        }
        session.headings = rows;
        pre.classList.toggle("has-headings", rows.length > 0);
        sourcePane.classList.toggle("has-headings", rows.length > 0);
        if (restoreView) restoreView(mode);
        measure();
        if (unchanged && previous !== mode && current !== null) go(current, rows[current].offset, false);
        sync(true);
    }

    // 只在编辑静止后解析，滚动事件按帧合并。
    function schedule() {
        clearTimeout(timer);
        timer = setTimeout(refresh, 160);
    }

    // 可见区域变化不改变源码和编辑序号。
    function scroll() {
        if (!frame) frame = requestAnimationFrame(() => {
            frame = 0;
            sync(false);
        });
    }
    reader.addEventListener("scroll", scroll);
    area.addEventListener("scroll", scroll);
    new ResizeObserver(() => {
        if (revision === session.edit_seq) {
            measure();
            scroll();
        }
    }).observe(pre);
    return {refresh, schedule, go};
}

if (typeof module !== "undefined") module.exports = {scanHeadings, sectionAt, OUTLINE_LIMIT};
