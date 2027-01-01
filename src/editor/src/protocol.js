"use strict";

// 样机与 Python 共用 UTF-8 正文字节上限。
const BODY_LIMIT = 1048576;
// 仅接受规范小写 UUID。
const UUID_PATTERN = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

// 消息字段须与定义完全相同，数组和空对象不能冒充指定载荷。
function exact(value, keys) {
    return value !== null && typeof value === "object" && !Array.isArray(value)
        && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
}

// 拒绝非 LF、孤立代理项及按字节超限的编辑缓冲。
function validText(value) {
    return typeof value === "string" && value.length <= BODY_LIMIT && !value.includes("\r")
        && value.isWellFormed() && new TextEncoder().encode(value).length <= BODY_LIMIT;
}

// 源码使用 UTF-16 半开区间，未建立 IR 映射时允许空值。
function validPosition(text, position) {
    return position === null || (Array.isArray(position) && position.length === 2
        && position[0] <= position[1] && position.every(n => Number.isSafeInteger(n)
            && n >= 0 && n <= text.length && !/[\uDC00-\uDFFF]/.test(text.charAt(n))));
}

// 校验完整颜色集和逻辑像素，拒绝 CSS 表达式与重复版本。
function validTheme(theme, generation) {
    const colors = ["background", "surface", "text", "muted", "accent", "focus", "selected",
        "link", "code", "keyword", "string", "disabled", "line", "match"];
    const sizes = ["body", "nav", "lineHeight"];
    return exact(theme, ["schema_version", "theme_id", "generation", "tokens"])
        && theme.schema_version === 2 && ["light", "dark"].includes(theme.theme_id)
        && Number.isSafeInteger(theme.generation) && theme.generation > generation
        && exact(theme.tokens, [...colors, ...sizes])
        && colors.every(k => typeof theme.tokens[k] === "string" && /^#[\da-f]{6}$/i.test(theme.tokens[k]))
        && sizes.every(k => Number.isInteger(theme.tokens[k]) && theme.tokens[k] >= 12 && theme.tokens[k] <= 64);
}

// 纯源码位置按原文校验，渲染位置由载入后的 DOM 在恢复时再次校验。
function validViewport(view, text) {
    if (!exact(view, ["mode", "selection", "scroll"]) || !["source", "ir"].includes(view.mode)
        || !Number.isSafeInteger(view.scroll) || view.scroll < 0 || view.scroll >= 2 ** 31) return false;
    const range = view.selection;
    if (view.mode === "source") return validPosition(text, range);
    return range === null || (Array.isArray(range) && range.length === 2 && range[0] <= range[1]
        && range.every(n => Number.isSafeInteger(n) && n >= 0 && n < 2 ** 31));
}

// 命令必须来自同一文档、代次及当前序号。重复载入和已经处理的刷新不得重放。
function accepts(command, session) {
    const common = ["kind", "protocol_version", "doc_uuid", "editor_generation", "edit_seq"];
    if (!command || command.protocol_version !== 1 || command.doc_uuid !== session.doc_uuid
        || !UUID_PATTERN.test(command.doc_uuid) || !Number.isSafeInteger(command.editor_generation)
        || command.editor_generation < 1 || command.editor_generation !== session.editor_generation
        || !Number.isSafeInteger(command.edit_seq) || command.edit_seq < 0
        || (command.kind !== "set_theme" && command.edit_seq !== session.edit_seq)
        || command.edit_seq > session.edit_seq) return false;
    if (command.kind === "segment") {
        return !session.loaded && command.edit_seq === 0 && exact(command, [...common, "index", "markdown"])
            && Number.isSafeInteger(command.index) && command.index === session.parts.length
            && validText(command.markdown) && command.markdown.length > 0;
    }
    if (command.kind === "assemble") {
        return !session.loaded && command.edit_seq === 0 && session.parts.length > 0
            && exact(command, [...common, "viewport", "protected"]) && typeof command.protected === "boolean"
            && validViewport(command.viewport, session.parts.join(""));
    }
    if (command.kind === "load") {
        return !session.loaded && !session.parts?.length && command.edit_seq === 0 && validText(command.markdown)
            && (exact(command, [...common, "markdown"]) || (exact(command, [...common, "markdown", "viewport"])
                && validViewport(command.viewport, command.markdown)));
    }
    // 初始字号和行高必须在载入正文、恢复滚动之前就绪。
    if (!session.loaded && command.kind !== "set_theme") return false;
    switch (command.kind) {
        case "flush":
            return exact(command, [...common, "request_id"]) && Number.isSafeInteger(command.request_id)
                && command.request_id > session.request;
        case "toggle_mode":
            return exact(command, common);
        case "apply_external":
            return exact(command, [...common, "uri", "title", "position"])
                && validText(command.title) && !!command.title.trim() && command.title.length <= 4096
                && validText(command.uri) && command.uri.length <= 2048
                && /^https?:\/\/[^\s\\<>"]+$/i.test(command.uri)
                && command.position !== null && validPosition(session.markdown, command.position);
        case "insert_document":
            return exact(command, [...common, "uri", "title"]) && typeof command.uri === "string"
                && command.uri.startsWith("shelf://document/") && UUID_PATTERN.test(command.uri.slice(17))
                && validText(command.title) && !!command.title.trim() && command.title.length <= 4096;
        case "insert_image":
            return exact(command, [...common, "uri"]) && typeof command.uri === "string"
                && command.uri.startsWith("shelf-asset://") && UUID_PATTERN.test(command.uri.slice(14));
        case "find":
            return exact(command, [...common, "request_id", "mode", "text", "match_case", "whole_word", "action"])
                && Number.isSafeInteger(command.request_id) && command.request_id > (session.findRequest || 0)
                && ["source", "ir"].includes(command.mode) && validText(command.text) && command.text.length <= 512
                && typeof command.match_case === "boolean" && typeof command.whole_word === "boolean"
                && ["query", "previous", "next", "clear"].includes(command.action);
        case "goto_heading":
            return exact(command, [...common, "heading_id", "offset"])
                && Number.isSafeInteger(command.heading_id) && command.heading_id >= 0
                && Number.isSafeInteger(command.offset) && command.offset >= 0
                && session.headings?.[command.heading_id]?.offset === command.offset;
        case "select_source":
            return exact(command, [...common, "position"]) && command.position !== null
                && validPosition(session.markdown, command.position);
        case "set_theme":
            return exact(command, [...common, "theme"]) && validTheme(command.theme, session.theme);
        default:
            return false;
    }
}

// 仅接受本地语言注册表第一个版本的完整中文资源。
function validLanguage(value) {
    const keys = ["ir", "source", "fallback", "composing", "rejected", "placeholder",
        "session", "loading", "loadFailed", "toolbar"];
    return exact(value, ["locale", "schema_version", ...keys])
        && value.schema_version === 1 && value.locale === "zh_CN"
        && keys.every(k => typeof value[k] === "string" && value[k].trim().length > 0);
}

// 浏览器与 Node 测试使用相同的校验实现。
if (typeof module !== "undefined") module.exports = {validLanguage, validText, validPosition, accepts};
