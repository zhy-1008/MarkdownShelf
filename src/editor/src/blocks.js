"use strict";

// 逐行读取源码，围栏仅能由同符号、至少同长度且没有尾部文字的一行关闭。
// 所有边界均为源文本 UTF-16 半开区间，末尾未闭合的代码一直保护到文末。
function fencedBlocks(markdown) {
    const result = [];
    let open = null;
    let offset = 0;
    for (const line of markdown.split("\n")) {
        const end = offset + line.length;
        if (open) {
            const closing = /^ {0,3}(`+|~+)[ \t]*$/.exec(line);
            if (closing && closing[1][0] === open.char && closing[1].length >= open.width) {
                open.stop = offset;
                open.end = end;
                open.closed = true;
                open = null;
            }
        } else {
            const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
            if (marker && (marker[1][0] !== "`" || !marker[2].includes("`"))) {
                open = {char: marker[1][0], width: marker[1].length,
                    name: marker[2].trim().split(/\s/)[0], start: offset,
                    content: Math.min(markdown.length, end + 1), stop: markdown.length,
                    end: markdown.length, closed: false};
                result.push(open);
            }
        }
        offset = end + 1;
    }
    return result;
}

// 只允许经过解析器确认的封闭代码承载尖括号。原始 HTML 和危险协议继续使用源码。
function needsPlainView(markdown, lute) {
    if (!/<|(?:javascript|vbscript|data|file)\s*:/i.test(markdown)) return false;
    let last = 0;
    const blocks = fencedBlocks(markdown);
    for (const block of blocks) {
        if (!block.closed || /<|(?:javascript|vbscript|data|file)\s*:/i.test(markdown.slice(last, block.content))) return true;
        last = block.end;
    }
    if (/<|(?:javascript|vbscript|data|file)\s*:/i.test(markdown.slice(last))) return true;
    const parsed = document.createElement("template");
    parsed.innerHTML = lute.Md2VditorIRDOM(markdown);
    const codes = parsed.content.querySelectorAll('[data-type="code-block"] > pre > code');
    return codes.length !== blocks.length || blocks.some((block, index) =>
        codes[index].textContent !== markdown.slice(block.content, block.stop));
}

if (typeof module !== "undefined") module.exports = {fencedBlocks};
