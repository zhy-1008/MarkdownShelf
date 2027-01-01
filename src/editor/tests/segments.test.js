"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const {accepts} = require("../src/protocol.js");
const {segmentAt} = require("../src/segments.js");
const fixture = require("../../../tests/contracts/editor.v1.json");

// 同一轮只能按顺序追加非空片段，未完整接收时不允许越界定位。
test("分段协议拒绝重放、越界、孤立代理与超限", () => {
    const session = {...fixture.identity, edit_seq: 0, loaded: false, parts: []};
    const send = part => accepts({...fixture.identity, edit_seq: 0, ...part}, session);
    assert.ok(!send(fixture.assemble));
    assert.ok(send(fixture.segment));
    for (const markdown of ["", "x".repeat(fixture.body_limit + 1), "\ud83d"]) {
        assert.ok(!send({...fixture.segment, markdown}));
    }
    session.parts.push(fixture.segment.markdown);
    assert.ok(!send(fixture.segment));
    assert.ok(send(fixture.assemble));
    assert.ok(!send({...fixture.assemble, protected: "true"}));
    session.loaded = true;
    assert.ok(!send(fixture.assemble));
    assert.deepEqual(segmentAt(["甲📚", "乙"], 3), {index: 1, start: 3});
});
