"use strict";

const {test} = require("node:test");
const assert = require("node:assert/strict");
const {validLanguage, validText, validPosition, accepts} = require("../src/protocol.js");
const sample = require("../../../tests/contracts/editor.v1.json");

// 与实际发布文件核对必填文案及版本，拒绝未知语言和空状态。
test("语言注册表", () => {
    const {errors, ...language} = require("../../python/markdownshelf/i18n/zh_CN.json");
    assert.ok(validLanguage(language));
    for (const change of [{locale: "../x"}, {schema_version: true}, {session: " "}, {extra: 1}]) {
        assert.equal(validLanguage({...language, ...change}), false);
    }
});

// 当前模拟状态已经接收一次编辑和一次刷新。
const session = {...sample.identity, markdown: sample.markdown,
    loaded: true, edit_seq: 1, request: 1, theme: 1};
// 最新请求号为 2。
const request = {...sample.identity, ...sample.flush};

// 校验身份、代次、版本、序号、重复请求和未知操作。
test("过期命令与越权字段", () => {
    assert.ok(accepts(request, session));
    for (const change of [
        {protocol_version: 2}, {doc_uuid: "old"}, {editor_generation: 2}, {edit_seq: 0},
        {edit_seq: 2}, {request_id: 1}, {request_id: true}, {request_id: 2 ** 53},
        {kind: "read_file"}, {path: "x"},
    ]) assert.equal(accepts({...request, ...change}, session), false);
});

// 检查空选区、非 BMP 的半开边界、数量限制与类型。
test("UTF-16 选区", () => {
    const text = sample.markdown;
    assert.equal(text.slice(...sample.utf16_range), "📚");
    assert.ok(validPosition(text, sample.utf16_range));
    assert.ok(validPosition(text, null));
    for (const value of [[2], [2, 4, 5], [3, 4], [4, 2], [-1, 1], [0, 10], [0, true]]) {
        assert.equal(validPosition(text, value), false);
    }
    const select = {...sample.identity, kind: "select_source", edit_seq: 1};
    assert.ok(accepts({...select, position: [2, 4]}, session));
    assert.equal(accepts({...select, position: null}, session), false);
});

// 拒绝超限、非法代理项及非 LF 换行，禁止重复初始化覆盖编辑。
test("按字节限制正文和一次载入", () => {
    const text = "📚".repeat(sample.body_limit / 4);
    assert.ok(validText(text));
    for (const value of [text + "a", "\ud800", "a\r\n", null]) assert.equal(validText(value), false);
    const load = {...sample.identity, kind: "load", edit_seq: 0, markdown: ""};
    assert.ok(accepts(load, {...session, loaded: false, edit_seq: 0}));
    assert.equal(accepts(load, {...session, edit_seq: 0}), false);
});

// 主题命令必须携带完整白名单颜色，不允许注入任意 CSS 或重放。
test("只应用新主题", () => {
    const theme = require("../../../tests/contracts/theme.v2.json");
    const {tokens} = theme;
    const command = {...sample.identity, edit_seq: 1, kind: "set_theme", theme};
    assert.ok(accepts(command, session));
    const initial = {...session, loaded: false, edit_seq: 0, theme: 0};
    assert.ok(accepts({...command, edit_seq: 0}, initial));
    assert.equal(accepts({...request, edit_seq: 0}, initial), false);
    for (const change of [{generation: 1}, {schema_version: 1}, {tokens: null}, {tokens: {...tokens, nav: -1}}, {tokens: {...tokens, text: "url(x)"}}]) {
        assert.equal(accepts({...command, theme: {...theme, ...change}}, session), false);
    }
});


// 初始模式只允许双模式白名单和合法位置，不接受越界或代理对中点。
test("模式与视口恢复", () => {
    const initial = {...session, loaded: false, edit_seq: 0};
    const load = {...sample.identity, kind: "load", edit_seq: 0,
        markdown: sample.markdown, viewport: sample.viewport};
    assert.ok(accepts(load, initial));
    for (const change of [{mode: "sv"}, {selection: [2, 3]}, {scroll: -1}, {extra: true}]) {
        assert.equal(accepts({...load, viewport: {...sample.viewport, ...change}}, initial), false);
    }
});
