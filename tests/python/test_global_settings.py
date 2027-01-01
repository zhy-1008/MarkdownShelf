import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from markdownshelf.app.config import configuration


# 子进程使用与应用相同的锁和原子替换，在共同起跑点后仅改写自己负责的字段。
def writer(file, index):
    file.with_suffix(f".ready{index}").touch()
    deadline = time.monotonic() + 10
    while not file.with_suffix(".go").exists():
        if time.monotonic() >= deadline:
            raise TimeoutError
        time.sleep(.005)
    for i in range(20):
        fields = ({"window": [i, 20, 1100, 700]}, {"theme": "dark" if i % 2 else "light"},
                  {"autosave_seconds": i + 1, "debug_log": True})
        for _ in range(10):
            try:
                configuration(file, **fields[index])
                break
            except TimeoutError:
                continue
        else:
            raise TimeoutError


# 三个真实进程并行更新窗口、主题和保存策略，旧字段和未知的备份时间必须保持。
def test_process_merge(tmp_path):
    file = tmp_path / "config.json"
    configuration(file, default_view="list", backup="02:00")
    workers = [subprocess.Popen([sys.executable, __file__, str(file), str(i)]) for i in range(3)]
    try:
        deadline = time.monotonic() + 15
        while not all(file.with_suffix(f".ready{i}").exists() for i in range(3)):
            assert time.monotonic() < deadline
            time.sleep(.01)
        file.with_suffix(".go").touch()
        assert [p.wait(timeout=20) for p in workers] == [0, 0, 0]
        assert configuration(file) == dict(version=1, theme="dark", default_view="list", backup="02:00",
                                           window=[19, 20, 1100, 700], autosave_seconds=20, debug_log=True)
    finally:
        for p in workers:
            if p.poll() is None:
                p.terminate()
                p.wait()


# 拒绝坏类型和无效几何，写入前的失败必须保留原文件，读取坏文件时另存原始字节。
def test_invalid_settings(tmp_path):
    file = tmp_path / "config.json"
    configuration(file, autosave=False)
    original = file.read_bytes()
    for bad in (dict(window=[1, 2, True, 3]), dict(window=[0, 0, -1, 1]), dict(autosave=1),
                dict(debug_log=0), dict(autosave_seconds=0), dict(default_view="unknown"),
                dict(left_width=0), dict(autosave_seconds=2147484), dict(version=2)):
        with pytest.raises(ValueError):
            configuration(file, **bad)
        assert file.read_bytes() == original
    data = json.dumps({"version": 1, "right_visible": []}).encode()
    file.write_bytes(data)
    with pytest.raises(OSError):
        configuration(file)
    assert next(tmp_path.glob("*.broken-*.json")).read_bytes() == data
    assert configuration(file) == {"version": 1}


# 实际临时文件写完后模拟提交失败，旧配置仍能成功读取。
def test_atomic_failure(tmp_path, monkeypatch):
    from PySide6.QtCore import QSaveFile
    file = tmp_path / "config.json"
    before = configuration(file, theme="light", autosave=True)
    monkeypatch.setattr(QSaveFile, "commit", lambda self: False)
    with pytest.raises(OSError):
        configuration(file, theme="dark", autosave=False)
    assert configuration(file) == before


if __name__ == "__main__":
    writer(Path(sys.argv[1]), int(sys.argv[2]))
