import re
from uuid import UUID


# 仅接受规范小写标识和有效片段，拒绝额外路径、查询、非法转义和控制字符。
DOCUMENT = re.compile(r"shelf://document/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})"
                      r"(?:#(?:[\w.~-]|%[0-9a-fA-F]{2})+)?")

# 仅返回主文档 UUID，片段不构成另一个页签。
def document_key(uri):
    if not isinstance(uri, str) or len(uri) > 2048:
        return None
    hit = DOCUMENT.fullmatch(uri)
    if hit and UUID(hit[1]).int:
        return hit[1]
    return None
