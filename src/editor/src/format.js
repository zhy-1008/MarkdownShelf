"use strict";

// 只替换半开区间中的字符，返回新原文和下一次操作应使用的 UTF-16 选区。
function spliceMarkdown(text, from, to, value, start = 0, length = value.length) {
    return {text: text.slice(0, from) + value + text.slice(to),
        range: [from + start, from + start + length]};
}

// 支持首尾可选的竖线及转义竖线，保留单元格里的原始标记。
function tableCells(line) {
    const cells = [];
    let start = 0;
    for (let i = 0; i < line.length; i++) {
        if (line[i] === "\\") i++;
        else if (line[i] === "|") {
            if (start || line.slice(0, i).trim()) cells.push(line.slice(start, i).trim());
            start = i + 1;
        }
    }
    if (!start) return null;
    if (line.slice(start).trim()) cells.push(line.slice(start).trim());
    return cells;
}

// 只修改光标所在的规则表格，畸形行和最后一列都不能被静默删除。
function adjustTable(text, cursor, command, canonical) {
    const lines = text.split("\n");
    const current = text.slice(0, cursor).split("\n").length - 1;
    let first = current, last = current;
    while (first && tableCells(lines[first - 1])) first--;
    while (last + 1 < lines.length && tableCells(lines[last + 1])) last++;
    const rows = lines.slice(first, last + 1).map(tableCells);
    if (rows.length < 2 || !rows[0]?.length || rows.some(row => row?.length !== rows[0].length)
        || rows[1].some(cell => !/^:?-+:?$/.test(cell))) return null;
    const offset = text.lastIndexOf("\n", cursor - 1) + 1;
    const prefix = text.slice(offset, cursor);
    const col = Math.min(rows[0].length - 1, (tableCells(prefix + "x")?.length || 1) - 1);
    const row = current - first;
    let next = row;
    switch (command) {
        case "addRow":
            next = Math.max(row, 1) + 1;
            rows.splice(next, 0, Array(rows[0].length).fill(""));
            break;
        case "deleteRow":
            if (row < 2) return null;
            rows.splice(row, 1);
            next = row === 2 ? 0 : row - 1;
            break;
        case "addColumn":
            rows.forEach((cells, i) => cells.splice(col + 1, 0, i === 1 ? "---" : ""));
            break;
        case "deleteColumn":
            if (rows[0].length === 1) return null;
            rows.forEach(cells => cells.splice(col, 1));
            break;
        case "left": case "center": case "right":
            rows[1][col] = {left: ":---", center: ":---:", right: "---:"}[command];
            break;
        default: return null;
    }
    const from = first ? lines.slice(0, first).join("\n").length + 1 : 0;
    const end = lines.slice(0, last + 1).join("\n").length;
    const value = canonical(rows.map(cells => "| " + cells.join(" | ") + " |").join("\n"));
    const target = value.split("\n").slice(0, next);
    return spliceMarkdown(text, from, end, value, target.join("\n").length + (next ? 1 : 0) + 2, 0);
}

// 组装独立块；保留选区两侧正文及已有空行，不重排未涉及的段落。
function insertBlock(text, from, to, block, inner, length) {
    const before = text.slice(0, from), after = text.slice(to);
    const left = !before || before.endsWith("\n\n") ? "" : before.endsWith("\n") ? "\n" : "\n\n";
    const right = !after.trim() || after.startsWith("\n\n") ? "" : after.startsWith("\n") ? "\n" : "\n\n";
    return spliceMarkdown(text, from, to, left + block + right, left.length + inner, length);
}

// 两种编辑模式和快捷键共享的确定性变换；无法可靠调整的选区返回空值。
function formatMarkdown(text, range, command, canonical = value => value) {
    const [from, to] = range;
    const selected = text.slice(from, to);
    const mark = {bold: "**", italic: "*", strike: "~~", inline: "`"}[command];
    if (mark) {
        let delimiter = mark;
        if (command === "inline") {
            const longest = (selected.match(/`+/g) || []).reduce((n, s) => Math.max(n, s.length), 0);
            delimiter = "`".repeat(longest + 1);
        }
        if (from >= delimiter.length && text.slice(from - delimiter.length, from) === delimiter
            && text.startsWith(delimiter, to) && !(mark === "*" &&
                (text[from - 2] === "*" || text[to + 1] === "*"))) {
            return spliceMarkdown(text, from - delimiter.length, to + delimiter.length, selected);
        }
        const value = selected || (command === "inline" ? "代码" : "文字");
        const pad = command === "inline" && /^`|`$/.test(value) ? " " : "";
        return spliceMarkdown(text, from, to, delimiter + pad + value + pad + delimiter,
            delimiter.length + pad.length, value.length);
    }
    if (command.startsWith("code:")) {
        const name = command.slice(5);
        if (!/^[\w+#.-]{0,32}$/.test(name)) return null;
        const width = (selected.match(/^ {0,3}`+/gm) || []).reduce((n, s) => Math.max(n, s.trim().length + 1), 3);
        const fence = "`".repeat(width);
        const start = fence + name + "\n";
        const value = selected || "代码";
        return insertBlock(text, from, to, start + value + (value.endsWith("\n") ? "" : "\n") + fence,
            start.length, value.length);
    }
    if (command === "line") return insertBlock(text, to, to, "---", 3, 0);
    if (command === "table") {
        const cell = selected.replaceAll("|", "\\|").replaceAll("\n", " ") || "内容";
        const block = canonical("| 名称 | 说明 |\n| --- | --- |\n| " + cell + " |  |");
        if (!block.includes(cell)) return null;
        return insertBlock(text, from, to, block, block.lastIndexOf(cell), cell.length);
    }
    if (command.startsWith("table:")) return adjustTable(text, from, command.slice(6), canonical);
    const start = from ? text.lastIndexOf("\n", from - 1) + 1 : 0;
    const last = text.indexOf("\n", to > from && text[to - 1] === "\n" ? to - 1 : to);
    const end = last === -1 ? text.length : last;
    const lines = text.slice(start, end).split("\n");
    const heading = /^h([1-6])$/.exec(command);
    const lists = {ul: "- ", ol: "1. ", task: "- [ ] "};
    if (!heading && !(command in lists) && !["quote", "unquote", "paragraph"].includes(command)) return null;
    const rows = lines.map((line, i) => {
        if (heading || command === "paragraph") {
            return (heading ? "#".repeat(+heading[1]) + " " : "") + line.replace(/^ {0,3}#{1,6}(?:\s+|$)/, "");
        }
        if (command === "quote") return ">" + (line.startsWith(">") ? "" : " ") + line;
        if (command === "unquote") return line.replace(/^> ?/, "");
        return (command === "ol" ? (i + 1) + ". " : lists[command])
            + line.replace(/^(?:[-+*]|\d+[.)])\s+(?:\[[xX ]\]\s+)?/, "");
    });
    const value = rows.join("\n");
    const shift = Math.max(0, rows[0].length - lines[0].length);
    return spliceMarkdown(text, start, end, value, shift, value.length - shift);
}

if (typeof module !== "undefined") module.exports = {formatMarkdown};
