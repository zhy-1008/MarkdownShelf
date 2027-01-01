from dataclasses import dataclass


# 单次排版的字符目标，任意 Unicode 片段编码后仍小于原有消息限额。
PAGE = 32_768


# 后台生成、主线程接管的分段缓冲。每段是原文的连续切片，拼回时不增加换行。
@dataclass
class Segments:
    # 仅用于提示和选择初始降级策略，不能代替保存时的实际长度。
    size: int
    # 高复杂度或超出常规预算时，初次只呈现源码。
    protected: bool
    # 每次真实编辑只替换所在段，按需拼接整篇用于保存。
    parts: list[str]

    # 使用 Python 码点切分，优先空行和完整行，超长单行也可无损重组。
    @classmethod
    def prepare(cls, text):
        size = len(text.encode())
        dense = (text.count("\n") > 24_000 or text.count("|") > 12_000
                 or text.count("![") > 256 or text.count("\x60\x60\x60") > 1000)
        if not dense and size < 256 * 1024:
            return None
        protected = dense or size > 1024 * 1024
        width = PAGE if protected else PAGE // 2
        parts = []
        start = 0
        while start < len(text):
            end = min(start + width, len(text))
            if end < len(text):
                for marker in ("\n\n", "\n"):
                    at = text.rfind(marker, start + width // 2, end)
                    if at >= 0:
                        end = at + len(marker)
                        break
            parts.append(text[start:end])
            start = end
        return cls(size, protected, parts)

    # 页内坐标与全局坐标的换算以 UTF-16 为单位，避免用 Python 字符数代替。
    def offset(self, index):
        return sum(len(part.encode("utf-16-le")) // 2 for part in self.parts[:index])
