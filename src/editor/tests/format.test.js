"use strict";

const {test} = require("node:test");
const assert = require("node:assert/strict");
const {formatMarkdown: format} = require("../src/format.js");

// 按 UTF-16 保留中文和非 BMP 选区，反向命令仅去除本次包裹。
test("行内格式和反向选择", () => {
    for (const [key, mark] of Object.entries({bold: "**", italic: "*", strike: "~~", inline: "`"})) {
        const first = format("甲📚乙", [1, 3], key);
        assert.equal(first.text, "甲" + mark + "📚" + mark + "乙");
        assert.equal(format(first.text, first.range, key).text, "甲📚乙");
    }
    assert.equal(format("a`b", [0, 3], "inline").text, "``a`b``");
});

// 块命令只改相交的行，选择恰好终止于换行时不波及下一段。
test("六级标题、列表和多级引用", () => {
    for (let level = 1; level <= 6; level++) {
        assert.equal(format("## 甲", [3, 4], "h" + level).text, "#".repeat(level) + " 甲");
    }
    assert.equal(format("甲\n乙\n丙", [0, 4], "ol").text, "1. 甲\n2. 乙\n丙");
    assert.equal(format("1. 甲\n2. 乙", [0, 9], "ul").text, "- 甲\n- 乙");
    assert.equal(format("- 甲", [0, 3], "task").text, "- [ ] 甲");
    const quote = format("> 甲\n> 乙", [0, 7], "quote");
    assert.equal(quote.text, ">> 甲\n>> 乙");
    assert.equal(format(quote.text, quote.range, "unquote").text, "> 甲\n> 乙");
});

// 插入的围栏比选区内的连续反引号更长，普通正文不会被当成代码。
test("语言围栏及分隔线", () => {
    assert.equal(format("a\n```", [0, 5], "code:cpp").text, "````cpp\na\n```\n````");
    assert.equal(format("前后", [1, 1], "line").text, "前\n\n---\n\n后");
    assert.equal(format("文本", [0, 2], "code:非法"), null);
});

// 行列调整、对齐及转义竖线共用原文，异常位置不生成写入。
test("表格编辑和异常选区", () => {
    let table = format("a|b", [0, 3], "table");
    assert.ok(table.text.includes("a\\|b"));
    for (const cmd of ["addColumn", "center", "addRow", "deleteRow", "deleteColumn"]) {
        table = format(table.text, table.range, "table:" + cmd);
        assert.ok(table);
        if (cmd === "center") assert.ok(table.text.includes(":---:"));
    }
    assert.equal(table.text.split("\n").length, 3);
    assert.equal(format("正文", [0, 0], "table:addColumn"), null);
    assert.equal(format("|a|\n|-|", [1, 1], "table:deleteColumn"), null);
});
