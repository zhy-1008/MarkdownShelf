"""Windows 源码版长文实测。须把 tests/gui 加到 PYTHONPATH，使用 Release 暂存扩展。"""

import ctypes
import json
import os
from time import perf_counter

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest

from markdownshelf.editor.resources import register_schemes
from search_baseline import distribution, MIB
from test_large import sample, create, large
from test_shelf import desktop, script, settle

register_schemes()


# 通过 Toolhelp 快照列出当前进程及所有后代，按 Windows x64 的结构布局读取。
def tree_mib():
    kernel = ctypes.windll.kernel32
    kernel.CreateToolhelp32Snapshot.restype = kernel.OpenProcess.restype = ctypes.c_void_p
    snap = ctypes.c_void_p(kernel.CreateToolhelp32Snapshot(2, 0))
    entry = ctypes.create_string_buffer(568)
    ctypes.c_ulong.from_buffer(entry).value = len(entry)
    children = {}
    try:
        ok = kernel.Process32FirstW(snap, entry)
        while ok:
            pid = ctypes.c_ulong.from_buffer(entry, 8).value
            parent = ctypes.c_ulong.from_buffer(entry, 32).value
            children.setdefault(parent, []).append(pid)
            ok = kernel.Process32NextW(snap, entry)
    finally:
        kernel.CloseHandle(snap)
    queue = [os.getpid()]
    total = 0
    for pid in queue:
        queue.extend(p for p in children.get(pid, []) if p not in queue)
        process = ctypes.c_void_p(kernel.OpenProcess(0x1010, False, pid))
        if process:
            try:
                counters = (ctypes.c_uint64 * 10)()
                if kernel.K32GetProcessMemoryInfo(process, ctypes.byref(counters), ctypes.sizeof(counters)):
                    total += counters[9]
            finally:
                kernel.CloseHandle(process)
    return round(total / MIB, 2), len(queue)


# 实测 Qt 事件循环和渲染进程往返，记录已绘制进度、加载、输入到桥接确认和提交后正文。
def test_large_baseline(desktop, qtbot):
    shelf, _ = desktop(True)
    ws = shelf.workspace
    ws.set_autosave(False)
    for size in (1, 10):
        for mixed in (False, True):
            text = sample(size * MIB, mixed)
            key = create(shelf, text)
            clock = [perf_counter()]
            memory = [tree_mib()]
            beat, watch = QTimer(interval=10), QTimer(interval=50)
            beat.timeout.connect(lambda: clock.append(perf_counter()))
            watch.timeout.connect(lambda: memory.append(tree_mib()))
            beat.start()
            watch.start()
            start = perf_counter()
            ws.open(key)
            assert not ws.page.loading.grab().isNull()
            feedback = perf_counter()
            qtbot.waitUntil(lambda: ws.current == key, timeout=30000)
            view = ws.tabs[key].view
            assert not view.grab().isNull()
            opened = perf_counter()
            bridge = view.bridge
            modes = {}
            for mode in (("ir", "source") if size == 1 else ("source",)):
                if bridge.mode != mode:
                    bridge.toggle_mode()
                    qtbot.waitUntil(lambda: bridge.mode == mode)
                samples = []
                script(qtbot, view, """{
                    const a = document.querySelector('#source textarea');
                    if (!document.querySelector('#source').hidden) {
                        a.focus(); a.scrollTop = 120; a.setSelectionRange(2, 2);
                    } else {
                        const p = document.querySelector('#ir .vditor-ir pre');
                        p.focus(); p.scrollTop = 120;
                        getSelection().collapse(p.querySelector('h1').lastChild, 0);
                    }
                }""")
                for n in range(30):
                    seq = bridge.edit_seq
                    before = perf_counter()
                    value = "字" if n % 2 else "a"
                    view.page().runJavaScript("document.execCommand('insertText', false, '" + value + "')")
                    while bridge.edit_seq == seq and perf_counter() - before < 5:
                        QTest.qWait(2)
                    assert bridge.edit_seq == seq + 1
                    samples.append((perf_counter() - before) * 1000)
                modes[mode] = distribution(samples)
                ws.find()
                ws.page.find.query.setText("长文")
                qtbot.waitUntil(lambda: ws.page.find.count.text() == "1 / 1", timeout=15000)
                ws.page.find.step("clear")
                previous = bridge.markdown
                script(qtbot, view, """document.querySelector('[data-cmd="undo"]').click()""")
                qtbot.waitUntil(lambda: bridge.markdown != previous)
                script(qtbot, view, """document.querySelector('[data-cmd="redo"]').click()""")
                qtbot.waitUntil(lambda: bridge.markdown == previous)
            if mixed:
                ws.find()
                ws.page.find.query.setText("int i")
                qtbot.waitUntil(lambda: ws.page.find.count.text() == "1 / 1")
                ws.page.find.step("clear")
                assert script(qtbot, view, "document.querySelector('#source textarea').value.includes('local.png')")
                script(qtbot, view, "document.querySelector('#preview').click()")
                assert script(qtbot, view, "document.querySelector('#sample table') !== null")
                script(qtbot, view, "document.querySelector('#sample button').click()")
            ws.manual()
            qtbot.waitUntil(lambda: not bridge.dirty, timeout=30000)
            assert shelf.docs.get(key).body_md.encode() == bridge.markdown.encode()
            assert bridge.markdown.endswith(text[-1024:]) and len(bridge.markdown) == len(text) + (60 if size == 1 else 30)
            beat.stop()
            watch.stop()
            ws.remove([key])
            settle(qtbot, shelf)
            QTest.qWait(300)
            print(json.dumps(dict(bytes=len(text.encode()), mixed=mixed, feedback_ms=round((feedback-start)*1000, 2),
                                  ready_ms=round((opened-start)*1000, 2), input_ms=modes,
                                  heartbeat=distribution([(b-a)*1000 for a,b in zip(clock, clock[1:])]),
                                  private_mib=[memory[0], max(memory), tree_mib()])), flush=True)
    times = []
    for _ in range(30):
        ws.open(key)
        qtbot.waitUntil(lambda: ws.preparing is not None, timeout=15000)
        start = perf_counter()
        ws.page.cancel_open.click()
        assert not ws.page.loading.isVisible() and not ws.preparing
        ack = perf_counter()
        qtbot.waitUntil(lambda: not ws.page.views.findChildren(type(view)), timeout=5000)
        times.append([(stamp-start)*1000 for stamp in (ack, perf_counter())])
    print(json.dumps(dict(cancel=[distribution(metric) for metric in zip(*times)])))
