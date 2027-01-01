const test = require("node:test");
const assert = require("node:assert/strict");
const {statistics} = require("../src/statistics.js");
const {accepts} = require("../src/protocol.js");
const rows = require("../../../tests/contracts/statistics.v1.json");

// 统计使用原始 Unicode 码点，扩展汉字、组合音标和末尾空行各有明确预期。
test("原文字数、字符数和行数", () => {
    for (const {text, ...expected} of rows) assert.deepEqual(statistics(text), expected);
});

// 底部模式按钮不能指定任意模式或绕开既有的序号与载入检查。
test("状态栏模式切换只接受当前页面的空载荷", () => {
    const identity = {doc_uuid:"12345678-1234-1234-1234-123456789012", editor_generation:2, edit_seq:1};
    const cmd = {...identity, protocol_version:1, kind:"toggle_mode"};
    const session = {...identity, loaded:true};
    assert.ok(accepts(cmd, session));
    assert.ok(!accepts(cmd, identity));
    for (const data of [{mode:"ir"}, {edit_seq:0}, {editor_generation:3}]) {
        assert.ok(!accepts({...cmd, ...data}, session));
    }
});
