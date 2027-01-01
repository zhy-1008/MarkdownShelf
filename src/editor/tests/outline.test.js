"use strict";

const {test} = require("node:test");
const assert = require("node:assert/strict");
const sample = require("../../../tests/contracts/editor.v1.json");
const {scanHeadings, sectionAt, OUTLINE_LIMIT} = require("../src/outline.js");
const {accepts} = require("../src/protocol.js");

// 真实标题允许跳级、重复、关闭标记和下划线标题，行首坐标不能按字节数推算。
test("大纲层级和 UTF-16 行首", () => {
    assert.deepEqual(scanHeadings(sample.outline_text).rows.map(({level, offset, title}) => ({level, offset, title})),
        sample.outline.headings);
    const markdown = "一\n===\n\n**二**\n---\n\n### 三 ###\n#### [四](a)\n##### 五\n###### 六\n";
    const result = scanHeadings(markdown).rows;
    assert.deepEqual(result.map(r => r.level), [1, 2, 3, 4, 5, 6]);
    assert.equal(result.map(r => r.title).join(""), "一二三四五六");
    assert.deepEqual(scanHeadings("> # 引用\n\n- ## 列表").rows.map(r => r.title), ["引用", "列表"]);
});

// 代码围栏长度、缩进、无效语法、注释以及未闭合段不能泄漏成标题。
test("围栏与缩进代码", () => {
    const markdown = [
        "````py", "# 伪", "```", "# 伪", "````", "    # 伪", "\t# 伪", "####### 伪", "#缺空格",
        "<!--", "# 伪", "-->", "   # 有效", "> ~~~", "> # 伪", "> ~~~", "~~~", "### 伪",
    ].join("\n");
    assert.deepEqual(scanHeadings(markdown).rows.map(r => r.title), ["有效"]);
    assert.deepEqual(scanHeadings("~~~\n> ~~~\n# 伪\n~~~\n# 真").rows.map(r => r.title), ["真"]);
    assert.equal(scanHeadings("# 1\n".repeat(OUTLINE_LIMIT + 1)).truncated, true);
    assert.equal(Array.from(scanHeadings("# " + "📚".repeat(513)).rows[0].title).length, 512);
});

// 首节前清空高亮，跨越时选择已到达的最后一节。
test("阅读位置", () => {
    assert.equal(sectionAt([], 0), null);
    assert.equal(sectionAt([20, 80, 150], 0), null);
    assert.equal(sectionAt([20, 80, 150], 79), 0);
    assert.equal(sectionAt([20, 80, 150], 80), 1);
    assert.equal(sectionAt([20, 80, 150], 400), 2);
});

// 未匹配到当前序号和锚点时，不向文档执行跳转。
test("跳转身份和坐标", () => {
    const session = {...sample.identity, loaded: true, edit_seq: 1, headings: sample.outline.headings};
    const command = {...sample.identity, ...sample.goto_heading};
    assert.ok(accepts(command, session));
    for (const change of [{heading_id: 1}, {heading_id: true}, {offset: 5}, {edit_seq: 0}, {extra: 1}]) {
        assert.equal(accepts({...command, ...change}, session), false);
    }
});
