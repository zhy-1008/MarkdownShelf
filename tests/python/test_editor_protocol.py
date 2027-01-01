import json
import shutil
from pathlib import Path
from uuid import UUID

import pytest
from PySide6.QtCore import QObject
from PySide6.QtWebChannel import QWebChannel

from markdownshelf.editor.bridge import EditorBridge, MAX_BODY, MAX_MESSAGE, utf16_range
from markdownshelf.editor.resources import ROOT, resources


# Python 和 JS 共用同一份版本化信封与非 BMP 样例。
SAMPLE = json.loads((Path(__file__).parents[1] / "contracts/editor.v1.json").read_text("utf-8"))
# 固定模拟文档身份。
IDENTITY = SAMPLE["identity"]


# 独立的主线程桥接会话，不启动渲染器。
@pytest.fixture
def bridge():
    parent = QObject()
    channel = QWebChannel(parent)
    instance = EditorBridge(channel, UUID(IDENTITY["doc_uuid"]), IDENTITY["editor_generation"], "")
    yield instance
    instance.close()


# 在共用信封中编码各测试的消息。
def encode(**payload):
    return json.dumps({**IDENTITY, "edit_seq": 0, **payload})


# 验证未就绪、错文档、代次、编辑序号、重复键和宽松类型均不能替换当前缓冲。
def test_reject_invalid_events(bridge):
    change = SAMPLE["changed"]
    assert json.loads(bridge.bootstrap())["keys"] == SAMPLE["keys"]
    assert not bridge.post(encode(**change))
    assert bridge.post(encode(kind="ready"))
    assert not bridge.post(encode(kind="ready"))
    for fields in [
        {"doc_uuid": "x"}, {"protocol_version": True}, {"editor_generation": 4},
        {"edit_seq": True}, {"edit_seq": 2}, {"edit_seq": 0}, {"edit_seq": 1.0},
        {"kind": "read_file"}, {"markdown": None}, {"markdown": "\ud800"},
        {"markdown": "a\r\nb"}, {"position": [2, 3]}, {"position": [3, 4]},
        {"position": [True, 1]}, {"position": [0, 9]}, {"position": [0, 2, 4]}, {"extra": 1},
    ]:
        assert not bridge.post(encode(**{**change, **fields}))
    for bad in ["[1]", "{", "null", "x" * (MAX_MESSAGE + 1),
                '{"kind":"ready",' + encode(**change)[1:]]:
        assert not bridge.post(bad)
    assert bridge.edit_seq == 0 and bridge.markdown == ""
    assert bridge.post(encode(**change))
    assert not bridge.post(encode(**change))
    assert bridge.edit_seq == 1 and bridge.markdown == SAMPLE["markdown"]


# UTF-8 字节位置只允许码点边界，转换后的 UTF-16 区间含完整代理对。
def test_offset_contract(bridge):
    text = SAMPLE["markdown"]
    assert utf16_range(text, *SAMPLE["utf8_range"]) == SAMPLE["utf16_range"]
    for bounds in [(1, 2), (6, 7), (2, 1), (-1, 0), (0, 500), (True, 1)]:
        with pytest.raises(ValueError):
            utf16_range(text, *bounds)
    assert bridge.post(encode(kind="ready"))
    assert bridge.post(encode(**SAMPLE["changed"]))
    commands = []
    bridge.command.connect(commands.append)
    bridge.select_source(*SAMPLE["utf8_range"])
    assert json.loads(commands[-1])["position"] == SAMPLE["utf16_range"]


# 超限消息不得占用编辑序号，IR 的空位置合法。
def test_byte_limit(bridge):
    assert MAX_BODY == SAMPLE["body_limit"]
    assert bridge.post(encode(kind="ready"))
    text = "📚" * (MAX_BODY // 4)
    fields = dict(kind="changed", edit_seq=1, position=None)
    assert not bridge.post(encode(**fields, markdown=text + "a"))
    assert bridge.post(encode(**fields, markdown=text))
    assert bridge.markdown == text


# 同一序号只接受最新一次刷新回包，新编辑或关闭使之前的请求失效。
def test_flush_and_close(bridge):
    with pytest.raises(RuntimeError, match="not_ready"):
        bridge.flush()
    assert bridge.post(encode(kind="ready"))
    assert bridge.post(encode(**SAMPLE["changed"]))
    assert bridge.flush() == 1
    assert bridge.flush() == 2
    reply = {**SAMPLE["changed"], "kind": "flush_result", "request_id": 2}
    for fields in [{"request_id": 1}, {"request_id": True}, {"markdown": "重复的内容"}]:
        assert not bridge.post(encode(**{**reply, **fields}))
    assert bridge.post(encode(**reply))
    assert bridge.flushed == (2, 1, [2, 4])
    assert not bridge.post(encode(**reply))
    reply["request_id"] = bridge.flush()
    assert bridge.post(encode(kind="changed", edit_seq=2, markdown="新内容", position=None))
    assert not bridge.post(encode(**reply)) and bridge.flushed is None
    bridge.close()
    assert bridge.bootstrap() == "{}"
    with pytest.raises(RuntimeError, match="not_ready"):
        bridge.set_theme("light")
    assert not bridge.post(encode(kind="changed", edit_seq=3, markdown="迟到", position=None))


# 标题按 UTF-16 行首递增，未知或过期的跳转及单独阅读位置更新不得污染快照。
def test_outline_guard(bridge):
    commands = []
    bridge.command.connect(commands.append)
    assert bridge.post(encode(kind="ready"))
    change = dict(kind="changed", edit_seq=1, markdown=SAMPLE["outline_text"], position=None)
    assert bridge.post(encode(**change))
    assert bridge.post(encode(kind="viewport", mode="ir", scroll=0, selection=None, edit_seq=1))
    outline = SAMPLE["outline"]
    rows = outline["headings"]
    for invalid in (None, rows[::-1], rows * 1400, [dict(rows[1], offset=5)],
                    [dict(rows[0], level=True)], [dict(rows[0], title="字" * 513)]):
        assert not bridge.post(encode(**dict(outline, headings=invalid)))
    for fields in (dict(edit_seq=0), dict(mode="source"), dict(current_heading_id=3),
                   dict(truncated=True), dict(current_heading_id=True)):
        assert not bridge.post(encode(**{**outline, **fields}))
    assert bridge.post(encode(**outline))
    assert bridge.current_heading == 2 and bridge.goto_heading(2)
    assert json.loads(commands[-1]) == {**IDENTITY, **SAMPLE["goto_heading"]}
    assert bridge.post(encode(**dict(outline, headings=None, current_heading_id=None)))
    assert bridge.current_heading is None and len(bridge.headings) == 3
    assert bridge.post(encode(**dict(change, edit_seq=2, markdown="正文")))
    assert not bridge.goto_heading(2) and not bridge.post(encode(**outline))
    assert not bridge.post(encode(**dict(outline, edit_seq=2, headings=None)))


# 复制只能分发当前已加载缓冲中的原文。旧序号、其他内容和扩展字段都被拒绝。
def test_copy_guard(bridge):
    seen = []
    bridge.copy_requested.connect(seen.append)
    assert bridge.post(encode(kind="ready"))
    assert bridge.post(encode(**SAMPLE["changed"]))
    copy = SAMPLE["copy_code"]
    assert not bridge.post(encode(**copy))
    assert bridge.post(encode(kind="viewport", edit_seq=1, **SAMPLE["viewport"]))
    for change in ({"edit_seq": 0}, {"text": "其他"}, {"path": "file"}, {"text": ""}):
        assert not bridge.post(encode(**{**copy, **change}))
    assert bridge.post(encode(**copy))
    assert seen == [copy["text"]] and bridge.edit_seq == 1


# 主题不改变正文，未知诊断和包含原始内容的附加字段一律拒绝。
def test_theme_and_diagnostics(bridge):
    assert bridge.post(encode(kind="ready"))
    bridge.set_theme("dark")
    assert not bridge.post(encode(kind="theme_applied", generation=1))
    assert bridge.post(encode(kind="theme_applied", generation=2))
    assert not bridge.post(encode(kind="diagnostic", code="正文"))
    assert not bridge.post(encode(kind="diagnostic", code="EditorReady", body="正文"))
    assert bridge.post(encode(kind="diagnostic", code="EditorReady"))
    assert bridge.edit_seq == 0


# 锁文件覆盖全部随附资源和许可，模拟任一内容校验失败时不启动 WebEngine。
def test_vendor_manifest(tmp_path):
    lock = json.loads((ROOT / "vendor.lock.json").read_text("utf-8"))
    vendor = ROOT / "vendor"
    assert lock["version"] == "4.0.1"
    assert set(lock["sha256"]) == {
        p.relative_to(vendor).as_posix() for p in vendor.rglob("*") if p.is_file()
    }
    files = resources()
    assert not any("LICENSE" in url for url in files)
    (tmp_path / "src").mkdir()
    from markdownshelf.editor.resources import EDITOR_FILES
    for name in EDITOR_FILES:
        (tmp_path / "src" / name).write_bytes(b"")
    shutil.copytree(vendor, tmp_path / "vendor")
    (tmp_path / "vendor/apache-2.0-LICENSE").write_bytes(b"bad")
    (tmp_path / "vendor.lock.json").write_text(json.dumps(lock), encoding="utf-8")
    with pytest.raises(ValueError, match="vendor_integrity"):
        resources(tmp_path)


# 当前模式只随有效信封改变，位置变化不应推进编辑版本。
def test_viewport_guard(bridge):
    assert bridge.post(encode(kind="ready"))
    assert bridge.post(encode(**SAMPLE["changed"]))
    view = SAMPLE["viewport"]
    assert bridge.post(encode(kind="viewport", edit_seq=1, **view))
    for change in (dict(mode="sv"), dict(selection=[2, 3]), dict(scroll=True), dict(extra=True)):
        assert not bridge.post(encode(kind="viewport", edit_seq=1, **{**view, **change}))
    assert bridge.viewport == view and bridge.edit_seq == 1 and bridge.dirty
    assert not bridge.post(encode(kind="viewport", **view))
