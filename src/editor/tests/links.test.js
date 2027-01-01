const test = require("node:test");
const assert = require("node:assert/strict");
global.fencedBlocks = require("../src/blocks.js").fencedBlocks;
const {linkLabel, sourceLink} = require("../src/links.js");
const {accepts} = require("../src/protocol.js");

// 选择重复链接中的第二项，仅替换选定的一处，地址括号不溢出标记。
test("外链编辑范围", () => {
    const {externalForm, externalMarkdown} = require("../src/links.js");
    const md = externalMarkdown("中文[📚]", "https://example.invalid/a(b)?q=1#c");
    const start = md.length + 1;
    const row = externalForm(md+" "+md, [start+2, start+2]);
    assert.equal(row.uri, "https://example.invalid/a%28b%29?q=1#c");
    assert.equal(row.title, "中文[📚]");
    assert.deepEqual(row.position, [start,start+md.length]);
    assert.deepEqual(externalForm("文字", [0,2]), {title:"文字",uri:"",position:[0,2]});
});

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
