const test = require("node:test");
const assert = require("node:assert/strict");
const {accepts} = require("../src/protocol.js");

// 图片命令只接受同代当前编辑版本和精确形式的 UUID，不接受本地文件参数。
test("受控图片命令", () => {
    const state = {doc_uuid:"12345678-1234-1234-1234-123456789012", editor_generation:2, edit_seq:1};
    const q = {...state, protocol_version:1, kind:"insert_image", uri:"shelf-asset://" + state.doc_uuid};
    state.loaded = true;
    assert.ok(accepts(q,state));
    for (const bad of [{uri:q.uri+"/a"}, {path:"x"}, {uri:"file:///test"}, {edit_seq:0}]) {
        assert.ok(!accepts({...q,...bad},state));
    }
});
