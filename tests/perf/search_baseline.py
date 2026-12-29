"""Windows Release 搜索与索引基准。只使用临时夹具，不打开用户库。"""

import ctypes
import hashlib
import json
import os
import platform
import random
import shutil
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from math import ceil
from pathlib import Path
from threading import Event
from time import perf_counter, sleep
from uuid import UUID

import PySide6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

import _markdownshelf_core as core


SEED = 211
COUNT = 10_000
MIB = 1024 * 1024


# 生成可复算的规范 UUID，独立于测试库自身身份。
def uid(i):
    return str(UUID(int=i, version=4))


# 计算最近秩分位数和超出产品目标的次数，所有时长单位为毫秒。
def distribution(values):
    ordered = sorted(values)
    return {**{key: round(ordered[ceil(len(values) * q) - 1], 3)
               for key, q in (("p50", .5), ("p95", .95), ("max", 1))},
            "n": len(values), "over_1s": sum(v > 1000 for v in values)}


# Windows x64 的 PROCESS_MEMORY_COUNTERS_EX 尾字段为 PrivateUsage。此基准进程无子进程。
def private_bytes():
    counters = (ctypes.c_uint64 * 10)()
    if not ctypes.windll.kernel32.K32GetProcessMemoryInfo(
            ctypes.c_void_p(-1), ctypes.byref(counters), ctypes.sizeof(counters)):
        raise ctypes.WinError()
    return counters[9]


# 固定字节数的 Markdown。包含中英文、重复技术词、代码及共享和独立图片。
def markdown(i, size):
    independent = f" ![示例](pic{i}.svg)" if i < 100 else ""
    first = (f"# 技术笔记 {i}\n\nallocator bucket{i % 100:02d} item{i:05d} 内存管理\n\n"
             f"[下一篇](shelf://document/{uid((i + 1) % COUNT)})\n"
             f"![图](shared.svg){independent}\n\n"
             "```cpp\nstd::vector<int> data;\n```\n\n|字段|值|\n|---|---|\n|用途|测试|\n\n")
    line = "中文开发记录 Memory management and standard library examples. 代码阅读与测试。\n"
    n = size - len(first.encode())
    times, tail = divmod(n, len(line.encode()))
    return first + line * times + "x" * tail


# 用隔离库的夹具事务批量准备无索引数据，避免把导入耗时混入首建。
def fixture(parent):
    root = core.Library.create(parent, "基准").root
    sizes = [1024] * 1000 + [4096] * 8000 + [32768] * 1000
    random.Random(SEED).shuffle(sizes)
    checksum = hashlib.sha256()
    with closing(sqlite3.connect(root / "library.db")) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        for i in range(12):
            name = ["技术", "笔记", "C++"][i] if i < 3 else f"分支{i}"
            db.execute("INSERT INTO categories VALUES(?,?,?,?,?,?)",
                       (i+1, uid(20000+i), None if not i else min(2, i), name, name.lower(), max(0, i-2)))
        for i in range(20):
            db.execute("INSERT INTO tags VALUES(?,?,?,?)", (i+1, uid(30000+i), f"tag{i}", f"tag{i}"))
        for i, size in enumerate(sizes):
            body = markdown(i, size)
            raw = body.encode()
            checksum.update(raw)
            title = f"文档 {i:05d}"
            db.execute("INSERT INTO documents(id,uuid,category_id,title,title_sort_key,body_md,"
                       "body_sha256,summary,revision,created_at,modified_at) VALUES(?,?,?,?,?,?,?,?,1,?,?)",
                       (i+1, uid(i), 3+i%10, title, title, body, hashlib.sha256(raw).hexdigest(),
                        f"技术笔记 {i} allocator", 1700000000000+i, 1700000000000+i))
            db.executemany("INSERT INTO document_tags VALUES(?,?)", [(i+1, 1+i%10), (i+1, 11+i%10)])
    images = 0
    for i in range(101):
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8">'
               f'<rect width="8" height="8" fill="#{i:06x}"/></svg>').encode()
        images += (root / "assets" / (f"pic{i}.svg" if i < 100 else "shared.svg")).write_bytes(svg)
    long_samples = {}
    for size in (MIB, 10*MIB):
        for kind, text in (("plain", "x"*size), ("mixed", markdown(0, size))):
            path = parent / f"{kind}-{size}.md"
            long_samples[path.name] = path.write_bytes(text.encode())
    print(json.dumps(dict(seed=SEED, documents=COUNT, bytes=sum(sizes), images=101, image_bytes=images,
                          sha256=checksum.hexdigest(), categories=12, tags=20, links=COUNT,
                          long_samples=long_samples, expected_hits=1000, median=4096, p95=32768)), flush=True)
    return root


# 计量一次核心调用并返回实际耗时和值，调用方还须核对结果。
def timed(action, *args, **kwargs):
    start = perf_counter()
    result = action(*args, **kwargs)
    return (perf_counter() - start) * 1000, result


# 每轮从同一无活动槽的文件副本开始。只在后台工作线程中使用库服务。
def measure(root, lap):
    session = core.Library.open(root, core.LibraryLease.acquire(root))
    try:
        search = core.Search(session)
        docs = core.Document(session)
        tree = core.Taxonomy(session)
        result = {"round": lap}
        for name, slot in (("first", "a"), ("shadow", "b")):
            elapsed, report = timed(search.rebuild)
            assert (report.documents, report.active_slot, report.cleanup_pending) == (COUNT, slot, False)
            result[name] = [round(elapsed, 3), round(report.publish_ms, 3), round(COUNT*1000/elapsed, 2)]
            assert search.query(core.SearchQuery('"item09999"')).items[0].uuid == uid(9999)
        query = core.SearchQuery("C++ allocator", page_size=50)
        samples = []
        expected = {uid(i) for i in range(0, COUNT, 10)}
        for _ in range(30):
            elapsed, page = timed(search.query, query)
            samples.append(elapsed)
            assert len(page.items) == 50 and all(row.uuid in expected for row in page.items)
            assert all(row.matches["body"][0].source == "body_text" for row in page.items)
            for row in page.items:
                index = int(row.title.split()[1])
                hit = row.matches["body"][0]
                assert hit.start == len(f"# 技术笔记 {index}\n\n".encode())
                assert hit.end - hit.start == len("allocator")
        result["search_ms"] = distribution(samples)
        seen = []
        while True:
            seen.extend(hit.uuid for hit in page.items)
            if page.cursor is None:
                break
            page = search.query(core.SearchQuery(query.text, cursor=page.cursor))
        assert len(seen) == len(expected) and set(seen) == expected
        result["checked"] = len(seen)
        changed = []
        for i in range(30):
            start = perf_counter()
            docs.save(uid(1), i+1, f"increment{i} " + markdown(1, 32768), "auto", core.EditToken(uid(50000), i))
            page = search.query(core.SearchQuery(f'"increment{i}"'))
            assert len(page.items) == 1 and page.items[0].uuid == uid(1)
            changed.append((perf_counter()-start)*1000)
        result["save_visible_ms"] = distribution(changed)
        for name, rename, key, old in (("category", tree.rename_category, uid(20002), "C++"),
                                       ("tag", tree.rename_tag, uid(30000), "tag0")):
            times = []
            for i in range(10):
                term = f"{name}change{i}"
                start = perf_counter()
                rename(key, term)
                assert not search.query(core.SearchQuery(f'"{old}"')).items
                assert len(search.query(core.SearchQuery(term + " allocator")).items) == 50
                times.append((perf_counter()-start)*1000)
                old = term
            result[name + "_1000_ms"] = distribution(times)
        result.update(interruptions(search, docs))
        return result
    finally:
        session.close()


# 每轮对两类工作各做十次跨线程取消，在发布校验附近排入一次普通写入。
def interruptions(search, docs):
    results = {}
    with ThreadPoolExecutor(1) as pool:
        for kind in ("query", "rebuild"):
            values = []
            for _ in range(10):
                ready = Event()
                token = core.CancelToken()

                # 收到首批进度后，允许主线程以外的独立调用方并发取消。
                def progress(step):
                    if step.done:
                        ready.set()

                # 大结果读请求进入原生服务后再从另一线程请求取消。
                def work():
                    if kind == "query":
                        ready.set()
                        return search.query(core.SearchQuery("中文 memory"), token)
                    return search.rebuild(token, progress)

                task = pool.submit(work)
                assert ready.wait(10)
                sleep(.003)
                start = perf_counter()
                assert token.cancel()
                try:
                    task.result(timeout=15)
                    raise AssertionError("任务提前完成")
                except core.LibraryError as exc:
                    assert exc.code == "Cancelled"
                values.append((perf_counter() - start) * 1000)
                assert not search.needs_rebuild()
                assert search.query(core.SearchQuery('"item09999"')).items
            results[kind + "_cancel_ms"] = distribution(values)
        verify = Event()

        # 从最终检查入场处发出信号，测量随后写入的实际等待与提交总时间。
        def preparing(step):
            if step.phase == core.IndexPhase.VERIFY:
                verify.set()

        task = pool.submit(search.rebuild, None, preparing)
        assert verify.wait(15)
        sleep(.02)
        elapsed, _ = timed(docs.mark_read, uid(1))
        results["queued_write_ms"] = round(elapsed, 3)
        assert task.result().documents == COUNT
    return results


# SQLite 检查点可能在目录枚举后立即移除辅助文件，只统计采样瞬间仍在的条目。
def disk_usage(root):
    total = 0
    for path in root.glob("library.db*"):
        try:
            total += path.stat().st_size
        except FileNotFoundError:
            if path.name not in {"library.db-wal", "library.db-shm", "library.db-journal"}:
                raise
    return total


# 同一进程运行真实 Qt 定时器与按钮输入，采样事件循环停顿、Private Bytes 和库文件尺寸。
def main():
    app = QApplication([])
    button = QPushButton("索引基准")
    button.show()
    timer = QTimer()
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    print(json.dumps(dict(platform=platform.platform(), python=platform.python_version(),
                          qt=PySide6.__version__, cpu=os.cpu_count(), free=shutil.disk_usage(".").free)), flush=True)
    with tempfile.TemporaryDirectory(dir="build/tmp") as folder, ThreadPoolExecutor(1) as pool:
        parent = Path(folder).resolve()
        source = fixture(parent)
        for lap in range(1, 4):
            root = Path(shutil.copytree(source, parent / f"run-{lap}"))
            idle = private_bytes()
            memory, disk, ticks, feedback = [idle], [], [], []
            initial_disk = disk_usage(root)
            start = click_start = perf_counter()

            # 实际点击信号由 Qt 主线程接收，按钮反馈和事件循环间隔分别计时。
            def clicked():
                feedback.append((perf_counter()-click_start)*1000)

            # 每次心跳测量一次按钮反馈，检查真实工作线程是否已经释放资源。
            def tick():
                nonlocal start, click_start
                now = perf_counter()
                ticks.append((now-start)*1000)
                click_start = perf_counter()
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                start = now
                memory.append(private_bytes())
                disk.append(disk_usage(root))
                if task.done():
                    timer.stop()
                    app.quit()

            button.clicked.connect(clicked)
            timer.timeout.connect(tick)
            task = pool.submit(measure, root, lap)
            timer.start(16)
            app.exec()
            timer.timeout.disconnect(tick)
            button.clicked.disconnect(clicked)
            values = task.result()
            assert len(feedback) == len(ticks) == len(disk)
            values.update(heartbeat_ms=distribution(ticks), input_ms=distribution(feedback),
                          missed_16ms=sum(max(0, round(t/16)-1) for t in ticks),
                          private_mib=[round(n/MIB, 2) for n in (idle, max(memory), private_bytes())],
                          disk_extra_mib=round((max(disk)-initial_disk)/MIB, 2))
            print(json.dumps(values), flush=True)


if __name__ == "__main__":
    main()
