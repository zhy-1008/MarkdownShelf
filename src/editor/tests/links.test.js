const test = require("node:test");
const assert = require("node:assert/strict");
global.fencedBlocks = require("../src/blocks.js").fencedBlocks;
const {linkLabel, sourceLink} = require("../src/links.js");
const {accepts} = require("../src/protocol.js");

// 标题内的方括号不得提前结束显示文字，行内代码和图片不响应。
test("源码链接和标题转义", () => {
    const url = "shelf://document/12345678-1234-1234-1234-123456789012";
    const md = "[" + linkLabel("测试[1]") + "](" + url + ")";
    assert.equal(sourceLink(md, 3).uri, url);
    for (const text of ["!"+md,"`"+md+"`","~~~\n"+md+"\n~~~"]) assert.equal(sourceLink(text, 6), null);
    const session = {doc_uuid:url.slice(17), editor_generation:2, edit_seq:1};
    const cmd = {...session,kind:"insert_document", protocol_version:1, title:"甲", uri:url};
    session.loaded = true;
    assert.ok(accepts(cmd, session));
    assert.ok(!accepts({...cmd, uri:url+"/path"}, session));
});
