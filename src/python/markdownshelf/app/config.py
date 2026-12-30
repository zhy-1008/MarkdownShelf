import json
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QIODevice, QSaveFile

from .profile_lock import exclusive
from .registry import _unique


# 在配置锁内读取旧字段。损坏副本独立保留，未来版本拒绝写入。
def _read(file: Path) -> dict:
    try:
        data = json.loads(file.read_bytes(), object_pairs_hook=_unique)
        if not isinstance(data, dict) or type(data.get("version")) is not int:
            raise ValueError
        if data["version"] != 1:
            raise OSError("config.version")
        if data.get("theme", "light") not in ("light", "dark"):
            raise ValueError
        return data
    except FileNotFoundError:
        return {"version": 1}
    except (ValueError, RecursionError):
        file.rename(file.with_suffix(f".broken-{uuid4()}.json"))
        raise OSError("config.broken") from None


# 无参数时返回当前配置，更新时跨进程合并顶层字段并原子替换，失败不覆盖原文件。
def configuration(file: Path, **changes) -> dict:
    with exclusive(file.parent, 0.1) as acquired:
        if not acquired:
            raise TimeoutError("config.busy")
        data = _read(file)
        if changes:
            data.update(changes)
            payload = json.dumps(data, ensure_ascii=False, indent=2).encode()
            output = QSaveFile(str(file))
            if not output.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError("config.open")
            if output.write(payload) != len(payload) or not output.commit():
                output.cancelWriting()
                raise OSError("config.write")
        return data
