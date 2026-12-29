#include "tokenizer.h"
#include "../domain/content.h"
#include "../platform/library_files_win.h"
#include "markdownshelf/fts5.h"
#include <algorithm>
#include <array>
#include <new>
#include <sqlite3.h>
#include <utf8proc.h>

namespace markdownshelf::search {
namespace {
// 版本一内置技术词典，最长优先。未收录汉字逐字索引，保持离线可查。
constexpr std::string_view dictionary[] = {
    "分配器", "数据库", "未分类", "关键词", "代码块", "技术", "笔记", "内存", "管理",
    "文档",   "中文",   "全文",   "搜索",   "索引",   "分类", "标签", "代码", "正文",
    "标题",   "编程",   "开发",   "测试",   "算法",   "数据", "结构", "函数", "指针",
    "线程",   "并发",   "回收",   "阅读",   "缓存",   "查询", "高亮", "向量"};

// 检查常用及扩展汉字区，非 BMP 汉字也按完整码点处理。
bool han(int cp) {
    return (cp >= 0x3400 && cp <= 0x9fff) || (cp >= 0x20000 && cp <= 0x323af);
}

// 按给定字节位置解码并返回长度，避免向 FTS 传递非法偏移。
int decode(std::string_view text, std::size_t at, int &cp) {
    const auto *bytes = reinterpret_cast<const utf8proc_uint8_t *>(text.data() + at);
    if (*bytes < 128) {
        cp = *bytes;
        return 1;
    }
    auto n = utf8proc_iterate(bytes, static_cast<utf8proc_ssize_t>(text.size() - at), &cp);
    if (n <= 0)
        throw LibraryError(LibraryErrorCode::invalid_input, "search.invalid_text");
    return static_cast<int>(n);
}

// 普通词可含字母、数字、组合记号及下划线，汉字由词典另行切分。
bool word(int cp) {
    if (cp < 128)
        return (cp >= 'a' && cp <= 'z') || (cp >= 'A' && cp <= 'Z') || (cp >= '0' && cp <= '9') ||
               cp == '_';
    auto cat = utf8proc_category(cp);
    return !han(cp) && cat >= UTF8PROC_CATEGORY_LU && cat <= UTF8PROC_CATEGORY_NO;
}

// 分词器没有连接外状态，只需为 SQLite 提供独占的实例身份。
int create(void *, const char **, int count, Fts5Tokenizer **out) {
    if (count != 0)
        return SQLITE_ERROR;
    *out = reinterpret_cast<Fts5Tokenizer *>(new (std::nothrow) char{});
    return *out ? SQLITE_OK : SQLITE_NOMEM;
}

// SQLite 关闭表时同步归还实例。
void destroy(Fts5Tokenizer *self) {
    delete reinterpret_cast<char *>(self);
}

// 顺序回送原字节边界，捕获所有异常，禁止向 SQLite 的 C 栈传播。
int tokenize(Fts5Tokenizer *, void *context, int, const char *text, int size,
             int (*emit)(void *, int, const char *, int, int, int)) try {
    Token token;
    const std::string_view input(text, static_cast<std::size_t>(size));
    while (next_token(input, token)) {
        auto rc = emit(context, 0, token.key.data(), static_cast<int>(token.key.size()),
                       token.start, token.end);
        if (rc != SQLITE_OK)
            return rc;
    }
    return SQLITE_OK;
} catch (const std::bad_alloc &) {
    return SQLITE_NOMEM;
} catch (...) {
    return SQLITE_ERROR;
}

// 编译一个查询项，始终用双引号保护 FTS 操作符，前缀星号只由服务生成。
void append(Expression &out, Phrase phrase) {
    if (phrase.words.empty())
        return;
    if (!out.match.empty())
        out.match += " AND ";
    out.match += '"';
    for (const auto &key : phrase.words) {
        if (out.match.back() != '"')
            out.match += ' ';
        out.match += key;
    }
    out.match += phrase.prefix ? "\"*" : "\"";
    out.phrases.push_back(std::move(phrase));
}
} // namespace

// 每条业务连接在任何投影读写前注册相同的分词器。
void register_tokenizer(db::Connection &db) {
    db::register_fts5_tokenizer(db, "shelf_v1", {create, destroy, tokenize});
}

// 先定位词起点，再识别汉字、作用域标识和运算符，规范键与原文起止分别保存。
bool next_token(std::string_view text, Token &token) {
    auto at = static_cast<std::size_t>(token.end);
    int cp = 0;
    bool newline = false;
    token.key.clear();
    while (at < text.size()) {
        const auto length = static_cast<std::size_t>(decode(text, at, cp));
        token.start = static_cast<int>(at);
        token.prefix = false;
        if (cp == 31) {
            token.key = "\x1f";
            ++token.paragraph;
            ++at;
            break;
        }
        if (han(cp)) {
            auto size = length;
            for (auto entry : dictionary) {
                if (entry.size() > size && text.substr(at, entry.size()) == entry)
                    size = entry.size();
            }
            token.key = text.substr(at, size);
            token.prefix = true;
            at += size;
            break;
        }
        if (word(cp)) {
            auto start = at;
            bool ascii = true;
            bool technical = false;
            while (at < text.size()) {
                const auto n = decode(text, at, cp);
                if (word(cp)) {
                    ascii = ascii && cp < 128;
                    technical = technical || cp == '_';
                    at += static_cast<std::size_t>(n);
                } else if (text.substr(at, 2) == "::" && at + 2 < text.size()) {
                    int next = 0;
                    decode(text, at + 2, next);
                    if (!word(next))
                        break;
                    at += 2;
                    technical = true;
                } else
                    break;
            }
            token.key = text.substr(start, at - start);
            if (ascii) {
                for (auto &c : token.key)
                    if (c >= 'A' && c <= 'Z')
                        c = static_cast<char>(c - 'A' + 'a');
            } else
                token.key = detail::name_key(token.key);
            if (token.key == "c" && text.substr(at, 2) == "++") {
                token.key += "++";
                at += 2;
                technical = true;
            } else if (token.key == "operator") {
                constexpr std::string_view ops = "+-*/%<>=!&|^~";
                while (at < text.size() && ops.find(text[at]) != ops.npos) {
                    token.key += text[at++];
                    technical = true;
                }
            }
            token.prefix = !technical;
            break;
        }
        if (cp == '\n') {
            if (newline) {
                ++token.paragraph;
                token.key = "\x1f";
                ++at;
                break;
            }
            newline = true;
        } else if (cp != ' ' && cp != '\t' && cp != '\r') {
            newline = false;
        }
        at += length;
    }
    if (token.key.empty())
        return false;
    token.end = static_cast<int>(at);
    return true;
}

// 空白查询不执行 MATCH，保留用户引号内的同字段短语约束。
Expression parse(std::string_view text) {
    Expression out;
    if (text.empty())
        return out;
    if (!platform::valid_utf8(text))
        throw LibraryError(LibraryErrorCode::invalid_input, "search.invalid_text");
    for (std::size_t i = 0; i < text.size();) {
        int cp = 0;
        i += static_cast<std::size_t>(decode(text, i, cp));
        auto cat = utf8proc_category(cp);
        if ((cp < 9 || cp > 13) && cp != 0x85 &&
            (cat < UTF8PROC_CATEGORY_ZS || cat > UTF8PROC_CATEGORY_ZP))
            out.blank = false;
    }
    bool quoted = false;
    for (std::size_t pos = 0; pos < text.size();) {
        auto end = text.find('"', pos);
        const auto part = text.substr(pos, end - pos);
        Token token;
        Phrase phrase;
        while (next_token(part, token)) {
            if (token.key == "\x1f")
                continue;
            if (quoted)
                phrase.words.push_back(token.key);
            else
                append(out, {{token.key}, token.prefix});
        }
        if (quoted)
            append(out, std::move(phrase));
        if (end == text.npos)
            break;
        quoted = !quoted;
        pos = end + 1;
    }
    return out;
}
} // namespace markdownshelf::search
