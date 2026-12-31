"use strict";

const {test} = require("node:test");
const assert = require("node:assert/strict");
const {fencedBlocks} = require("../src/blocks.js");
const {codeLanguage} = require("../src/code.js");
const hljs = require("../vendor/vditor/dist/js/highlight.min.js");

// 对每种语言实际调用锁定的本地包，验证返回了词法标记。
test("十种离线语言", () => {
    const snippets = {cpp: "std::vector<int> v;", c: "int main(void) {}", python: "def f(): return 2",
        javascript: "const a = 1", sql: "SELECT count(*) FROM docs", bash: "echo $HOME",
        cmake: "project(Shelf)", json: '{"a":1}', xml: "<tag/>", yaml: "title: hello"};
    for (const [key, value] of Object.entries(snippets)) {
        const language = codeLanguage(key).id;
        assert.match(hljs.highlight(value, {language}).value, /class="hljs-/);
    }
    for (const key of ["mermaid", "math", "unknown", "", "constructor"]) assert.equal(codeLanguage(key).id, null);
    assert.equal(codeLanguage("C++").id, "cpp");
    assert.equal(codeLanguage("YML").id, "yaml");
});

// 开头的非 BMP 字符、较短终止标记、波浪线、未闭合和缩进围栏。
test("围栏边界", () => {
    const md = "📚\n````cpp\n```\ncode\n````\n    ~~~\n~~~js\nfoo";
    const [one, two] = fencedBlocks(md);
    assert.equal(one.start, 3);
    assert.equal(md.slice(one.content, one.stop), "```\ncode\n");
    assert.equal(md.slice(two.content, two.stop), "foo");
    assert.equal(two.closed, false);
});
