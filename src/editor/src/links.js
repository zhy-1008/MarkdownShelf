"use strict";

// 标题仅作为普通行内文字使用，防止括号、反斜线或换行改变链接结构。
function linkLabel(title) {
    return title.replace(/\n/g, " ").replace(/[\\[\]*_~\x60]/g, "\\$&");
}

// 源码以当前行和光标为准，排除代码、图片和不在点击位置的其他链接。
function sourceLink(text, cursor) {
    if (fencedBlocks(text).some(b => cursor >= b.start && cursor < b.end)) return null;
    const offset = text.lastIndexOf("\n", cursor - 1) + 1;
    const end = text.indexOf("\n", cursor);
    const line = text.slice(offset, end === -1 ? text.length : end);
    if (/^(?: {4}|\t)/.test(line)) return null;
    const pattern = /(\x60+).*?\1|!?\[((?:\\.|[^\]\\])*)\]\(((?:[^\s()]|\([^()\s]*\))+)\)/gu;
    for (const match of line.matchAll(pattern)) {
        const start = offset + match.index, stop = start + match[0].length;
        if (cursor >= start && cursor <= stop && match[3] && !match[0].startsWith("!")) {
            return {uri:match[3], title:match[2], start, stop};
        }
    }
    return null;
}

// 只有光标或选择完全位于已有网页链接内时才编辑原链接，其他选区作为新链接文字。
function externalForm(text, range) {
    const current = sourceLink(text, range[0]);
    if (current && range[1] <= current.stop && /^https?:\/\//i.test(current.uri)) {
        return {title:current.title.replace(/\\([\\[\]*_~\x60])/g, "$1"), uri:current.uri,
            position:[current.start, current.stop]};
    }
    return {title:text.slice(...range).replace(/\n/g, " "), uri:"", position:range};
}

// 对可能提前结束 Markdown 地址的括号逐个编码，保留已有查询串和片段。
function externalMarkdown(title, uri) {
    return "[" + linkLabel(title) + "](" + uri.replaceAll("(", "%28").replaceAll(")", "%29") + ")";
}

// IR 的真实地址由当前行内节点保存。只有主动点击文字时才允许路由。
function clickedLink(event, pre, area) {
    if (!event.isTrusted || event.button !== 0) return null;
    if (event.target === area && event.ctrlKey) return sourceLink(area.value, area.selectionStart)?.uri;
    const link = event.target.closest(".vditor-ir__link");
    if (link && pre.contains(link)) {
        return link.closest('[data-type="a"]')?.querySelector(".vditor-ir__marker--link")?.textContent;
    }
    return null;
}

if (typeof module !== "undefined") module.exports = {linkLabel, sourceLink, externalForm, externalMarkdown};
