import json
from uuid import UUID

from PySide6.QtCore import QObject

from markdownshelf.editor.bridge import EditorBridge
from markdownshelf.editor.segments import Segments
from test_editor_protocol import IDENTITY, SAMPLE, encode


# 字节数与结构复杂度独立触发保护，超长无换行行及密集表格不截断。
def test_structure():
    assert not Segments.prepare("短文")
    assert Segments.prepare("表|" * 12001).protected
    for text in ("📚" * 262145, "甲\n" * 30000, "a" * 1048576):
        plan = Segments.prepare(text)
        assert plan.protected == (len(text.encode()) > 1048576 or text.count("\n") > 24000)
        assert "".join(plan.parts) == text


# 错序确认不推进传输，错误段号不消费编辑，刷新不能用未确认或错误正文蒙混过关。
def test_delivery():
    owner = QObject()
    parts = [SAMPLE["segment"]["markdown"], "乙"]
    bridge = EditorBridge(owner, UUID(IDENTITY["doc_uuid"]), IDENTITY["editor_generation"], "".join(parts),
                          segments=Segments(11, True, parts), mode="source")
    assert bridge.post(encode(kind="ready"))
    assert not bridge.post(encode(kind="received", index=1))
    assert bridge.post(encode(**SAMPLE["received"]))
    assert not bridge.post(encode(**SAMPLE["received"]))
    assert bridge.post(encode(kind="received", index=1))
    assert bridge.post(encode(kind="viewport", mode="source", selection=[0, 0], scroll=0))
    change = dict(kind="changed", edit_seq=1, markdown="乙!", position=[2, 2])
    for index in [None, True, -1, 2]:
        assert not bridge.post(encode(**change, index=index))
    assert bridge.post(encode(**change, index=1))
    assert bridge.markdown == parts[0] + "乙!"
    reply = dict(change, index=1, kind="flush_result", request_id=bridge.flush())
    assert not bridge.post(encode(**dict(reply, markdown="错")))
    assert bridge.post(encode(**reply))
    assert bridge.flushed == (1, 1, [6, 6])
