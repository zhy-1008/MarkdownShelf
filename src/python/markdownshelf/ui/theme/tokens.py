import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping


# 第 44、89 页的双主题列，依次为浅色和深色。所有图标、控件和页面共享语义名。
COLORS = MappingProxyType({
    "background": ("#FFFFFF", "#122236"),
    "surface": ("#EDF7FE", "#0D1B2D"),
    "text": ("#1A3249", "#E6F1FC"),
    "muted": ("#4B6279", "#A0BBD2"),
    "accent": ("#87CEEB", "#87CEEB"),
    "onAccent": ("#102F44", "#102F44"),
    "selected": ("#C5E9FB", "#163F5B"),
    "focus": ("#1275AB", "#ACDEFF"),
    "error": ("#AF352F", "#FFABA4"),
    "errorSurface": ("#FCECE9", "#412B32"),
    "success": ("#19705A", "#84DBC4"),
    "link": ("#086A9E", "#87CEEB"),
    "line": ("#D2E5F3", "#304C66"),
    "chip": ("#EAF3FA", "#1B344C"),
    "hover": ("#DFEFFA", "#203D57"),
    "pressed": ("#AADDF6", "#275678"),
    "disabled": ("#67839B", "#89A3B9"),
    "match": ("#FFE49A", "#6B5020"),
    "star": ("#C57109", "#FFB851"),
    "code": ("#F1F7FB", "#0D1A2B"),
    "keyword": ("#77489A", "#D9B5FF"),
    "string": ("#126F5B", "#8FE0CC"),
    "shadow": ("#142A40", "#000B16"),
})
# 共享尺寸采用 Windows 逻辑像素；动画以毫秒计。
METRICS = MappingProxyType(dict(
    font="Segoe UI", chinese="Microsoft YaHei UI", mono="Consolas", serif="Georgia",
    body=16, nav=14, small=12, heading=24, weight=600, lineHeight=24,
    xs=4, sm=8, gap=12, pad=16, section=24, gutter=40, radius=6, border=1,
    ring=2, shadowBlur=5, icon=18, control=36, pressDuration=90, fadeDuration=140,
    easing="OutCubic", leftWidth=232, rightWidth=312, bar=60, tabs=46,
    hero=38, title=30, recentRow=86, welcomeWidth=530, brand=18,
    cardWidth=360, cardHeight=224, bookWidth=116, bookHeight=162, row=60,
))


# 封面绘画使用固定纸张和油墨色；不随窗口换色而改变书籍身份。
COVERS = (
    ("#166660", "#FFFAEE"), ("#335789", "#FFFDF6"), ("#EAB779", "#67401E"),
    ("#696096", "#FFF5EB"), ("#A64C42", "#FFF7E8"), ("#BDD4BE", "#1E5647"),
    ("#284958", "#FFF9EF"), ("#DDAB98", "#562629"), ("#2D7088", "#FFFAEE"),
)


# 跨端共享的一代只读主题；所有值为标量，快照不持有控件。
@dataclass(frozen=True)
class Snapshot:
    # 仅支持本地浅色和深色。
    theme_id: str
    # 进程内严格递增，供页面拒绝旧命令。
    generation: int
    # 包含配色、排版、间距和交互状态。
    tokens: Mapping[str, str | int]


# 完整校验两列，拒绝缺项、多余项及 CSS 注入，用独立字典隔离源的后续修改。
def snapshot(name: str, generation: int, colors=COLORS) -> Snapshot:
    if name not in ("light", "dark") or type(generation) is not int or not 0 < generation < 2**53:
        raise ValueError("theme.identity")
    if colors.keys() != COLORS.keys() or any(
        not isinstance(pair, tuple) or len(pair) != 2
        or any(not isinstance(v, str) or not re.fullmatch("#[0-9a-fA-F]{6}", v) for v in pair)
        for pair in colors.values()
    ):
        raise ValueError("theme.colors")
    values = {key: pair[int(name == "dark")] for key, pair in colors.items()}
    return Snapshot(name, generation, MappingProxyType({**values, **METRICS}))
