from .tokens import Snapshot


# 无状态 Web 适配器，仅投影编辑器用到的固定字段，不允许页面解析外部样式。
class WebThemeAdapter:
    # 版本二增加代码、状态色及字号，序列化前复制不可变值。
    @staticmethod
    def payload(theme: Snapshot) -> dict:
        keys = ("background", "surface", "text", "muted", "accent", "focus", "selected", "link",
                "code", "keyword", "string", "disabled", "line", "match", "body", "nav", "lineHeight")
        return dict(schema_version=2, theme_id=theme.theme_id, generation=theme.generation,
                    tokens={key: theme.tokens[key] for key in keys})
