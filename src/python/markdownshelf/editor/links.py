import re
from uuid import UUID
from urllib.parse import unquote

from PySide6.QtCore import QUrl


# 仅接受规范小写标识和有效片段，拒绝额外路径、查询、非法转义和控制字符。
DOCUMENT = re.compile(r"shelf://document/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})"
                      r"(?:#(?:[\w.~-]|%[0-9a-fA-F]{2})+)?")

# 仅返回主文档 UUID，片段不构成另一个页签。
def document_key(uri):
    if not isinstance(uri, str) or len(uri) > 2048:
        return None
    hit = DOCUMENT.fullmatch(uri)
    if hit and UUID(hit[1]).int:
        try:
            fragment = unquote(uri.partition("#")[2], errors="strict")
        except UnicodeError:
            return None
        if not any(ord(c) < 32 or ord(c) == 127 for c in fragment):
            return hit[1]
    return None


# 按 Qt 严格模式解析绝对网页地址，不修复未知协议、空主机、凭据、反斜线或控制字符。
def browser_url(uri):
    if (not isinstance(uri, str) or len(uri) > 2048 or not uri.lower().startswith(("http://", "https://"))
            or re.search(r'[\s\\<>"\x00-\x1f\x7f]|%(?:0[0-9a-f]|1[0-9a-f]|7f)', uri, re.I)):
        return None
    url = QUrl(uri, QUrl.ParsingMode.StrictMode)
    if (not url.isValid() or url.scheme() not in ("http", "https") or not url.host()
            or "@" in url.authority() or url.port() == 0):
        return None
    return url
