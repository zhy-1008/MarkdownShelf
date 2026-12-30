import json
from pathlib import Path

import pytest

from _markdownshelf_core import Document, Library, LibraryError, LibraryLease, LibrarySettings, SortSpec


# 使用暂存的实际扩展检查旧库、非法载荷、重开和独立库的布局读写。
def test_library_shelf_state(tmp_path):
    state = (Path(__file__).parents[1] / "contracts/shelf.v1.json").read_text("utf-8")
    root = Library.create(tmp_path, "测试").root
    session = Library.open(root, LibraryLease.acquire(root))
    settings = LibrarySettings(session)
    assert settings.get_shelf_state() == "{}"
    settings.set_default_sort(SortSpec("title", "asc"))
    epoch = Document(session).list().content_epoch
    settings.set_shelf_state(state)
    for bad in ("", "[]", "{}", "a" * 65537, state.replace("list", "wrong"), state.replace("1", "2")):
        with pytest.raises(LibraryError) as failure:
            settings.set_shelf_state(bad)
        assert failure.value.code == "InvalidInput"
    assert Document(session).list().content_epoch == epoch
    session.close()
    for name in (root, Library.create(tmp_path, "其他").root):
        active = Library.open(name, LibraryLease.acquire(name))
        try:
            service = LibrarySettings(active)
            assert json.loads(service.get_shelf_state()) == (json.loads(state) if name == root else {})
            assert service.get_shelf_sort().field == ("title" if name == root else "modified_at")
        finally:
            active.close()
