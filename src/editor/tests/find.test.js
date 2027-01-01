const test = require("node:test");
const assert = require("node:assert/strict");
const {findHits} = require("../src/find.js");
const {accepts} = require("../src/protocol.js");

// 跨粗体的可见匹配只计一次。源码增加网址和分隔符，不能把标记当作词界重复统计。
test("字面量、去重与 UTF-16 投影", () => {
    const md = "📚a**B** [aB](ab)";
    const groups = [[{value:"📚a",offset:0},{value:"B",offset:5},{value:" ",offset:8},{value:"aB",offset:10}]];
    const q = {text:"ab", whole_word:true, mode:"ir"};
    assert.deepEqual(findHits(md, groups, q).map(row => row.map(r => r.from)), [[2,5],[10]]);
    q.mode = "source";
    assert.equal(findHits(md, groups, q).length, 3);
    assert.equal(findHits(md, groups, {...q, text:"a"}).length, 0);
    assert.equal(findHits(md, groups, {...q, match_case:true}).length, 1);
    assert.equal(findHits(md, groups, {...q, text:"**",whole_word:false}).length, 2);
});

// 仅允许已加载页面的新请求，查找与保存的请求号互不干扰。
test("查找命令上限和迟到拒绝", () => {
    const session = {doc_uuid:"12345678-1234-1234-1234-123456789012",editor_generation:2,edit_seq:1};
    const q = {...session,kind:"find",protocol_version:1,mode:"ir",request_id:2,text:"字",
        match_case:true,whole_word:false,action:"query"};
    session.loaded = true;
    session.findRequest = 1;
    assert.ok(accepts(q,session));
    for (const bad of [{action:"replace"},{request_id:1},{edit_seq:0},{text:"📚".repeat(257)},{mode:"sv"}]) {
        assert.ok(!accepts({...q,...bad},session));
    }
});
