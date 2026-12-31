#include "../db/sqlite_internal.h"
#include "tokenizer.h"
#include <algorithm>
#include <array>
#include <md4c.h>
#include <memory>
#include <set>

namespace markdownshelf::search {
namespace {
// 单次解析借用原文与已排序命中，回调只标记源 Markdown 内真实存在的字节。
struct Markdown {
    // 原文地址用于跳过 MD4C 合成的换行等字符。
    std::uintptr_t base;
    // 原文长度，单位为字节。
    std::size_t size;
    // 当前是否位于围栏或缩进代码块。
    bool block;
    // 需要标记来源的正文命中列表。
    std::vector<MatchRange> &ranges;
    // 记录分配失败，异常不越过 C 接口。
    bool failed = false;
};

// MD4C 进入代码块时切换来源，含缩进代码。
int enter(MD_BLOCKTYPE type, void *, void *data) {
    if (type == MD_BLOCK_CODE)
        static_cast<Markdown *>(data)->block = true;
    return 0;
}

// 离开代码块恢复普通正文来源。
int leave(MD_BLOCKTYPE type, void *, void *data) {
    if (type == MD_BLOCK_CODE)
        static_cast<Markdown *>(data)->block = false;
    return 0;
}

// 行内代码由 MD_TEXT_CODE 给出，其他样式不改变来源。
int ignore(MD_SPANTYPE, void *, void *) {
    return 0;
}

// 将原文中的代码片段与命中按字节位置关联，不搜索渲染后的字符串。
int annotate(MD_TEXTTYPE type, const char *text, MD_SIZE size, void *data) try {
    if (type != MD_TEXT_CODE)
        return 0;
    auto &md = *static_cast<Markdown *>(data);
    const auto start = reinterpret_cast<std::uintptr_t>(text) - md.base;
    if (start >= md.size || size > md.size - start)
        return 0;
    auto it =
        std::lower_bound(md.ranges.begin(), md.ranges.end(), static_cast<int>(start),
                         // 查找落在本次源文本中的首个词。
                         [](const MatchRange &range, int offset) { return range.start < offset; });
    for (; it != md.ranges.end() && static_cast<std::size_t>(it->start) < start + size; ++it)
        it->source = md.block ? "code_block" : "inline_code";
    return 0;
} catch (...) {
    static_cast<Markdown *>(data)->failed = true;
    return 1;
}

// 仅当前页的正文命中需要解析，元数据命中不额外读取 Markdown。
void sources(std::string_view text, std::vector<MatchRange> &ranges) {
    Markdown md{reinterpret_cast<std::uintptr_t>(text.data()), text.size(), false, ranges};
    MD_PARSER parser{};
    parser.flags = MD_DIALECT_GITHUB;
    parser.enter_block = enter;
    parser.leave_block = leave;
    parser.enter_span = ignore;
    parser.leave_span = ignore;
    parser.text = annotate;
    if (md_parse(text.data(), static_cast<MD_SIZE>(text.size()), &parser, &md) != 0 || md.failed)
        throw LibraryError(LibraryErrorCode::integrity_failed, "search.parse_failed");
}

// 辅助函数上下文只在一条查询连接上使用。全部引用均由搜索调用保存到语句销毁后。
struct Context {
    // 原查询各短语，顺序与 xInst 返回的编号一致。
    const Expression &expression;
    // 仅详情查询填充该行的结构化范围。
    SearchHit &output;
    // 可空的跨线程取消标志。
    const CancelToken *cancel;
};

// 短语在一列中的词位置，排序后只需单次扫描该字段。
struct Position {
    // 当前词的零基逻辑位置。
    int offset;
    // 所属查询项下标。
    std::size_t phrase;
    // 是否为此短语的首词。
    bool first;
};

// 截取每种来源的首个命中上下文，避开 UTF-8 续字节，限制跨语言传送的原文量。
void excerpts(std::string_view text, SearchHit &output) {
    for (const auto &range : output.matches.at("body")) {
        const auto &name = range.source.value();
        if (output.excerpts.count(name))
            continue;
        auto start = static_cast<std::size_t>(std::max(0, range.start - 54));
        auto end = std::min(text.size(), static_cast<std::size_t>(range.start) + 180);
        while (start > 0 && (text[start] & 0xc0) == 0x80)
            --start;
        while (end < text.size() && (text[end] & 0xc0) == 0x80)
            ++end;
        output.excerpts.emplace(name, std::make_pair(static_cast<int>(start),
                                                     std::string(text.substr(start, end - start))));
        if (output.excerpts.size() == 3)
            break;
    }
}

// SQLite 提供实际命中词位，再用同一分词器还原字节。增益按查询项去重。
double evaluate(const Fts5ExtensionApi *api, Fts5Context *fts, Context &ctx, bool details) {
    const auto &phrases = ctx.expression.phrases;
    constexpr std::array<const char *, 4> names{"title", "body", "category_path", "tag_names"};
    std::array<std::vector<Position>, 4> positions;
    int count = 0;
    db::check_sqlite(api->xInstCount(fts, &count), "Count matches");
    for (int i = 0; i < count; ++i) {
        if (ctx.cancel && i % 512 == 0)
            ctx.cancel->check();
        int p = 0, col = 0, offset = 0;
        db::check_sqlite(api->xInst(fts, i, &p, &col, &offset), "Read match");
        auto &column = positions.at(static_cast<std::size_t>(col));
        const int length = details ? api->xPhraseSize(fts, p) : 1;
        for (int j = 0; j < length; ++j)
            column.push_back({offset + j, static_cast<std::size_t>(p), j == 0});
    }
    std::set<std::size_t> exact;
    bool together = false;
    for (std::size_t col = 0; col < positions.size(); ++col) {
        auto &hits = positions[col];
        if (hits.empty())
            continue;
        std::sort(hits.begin(), hits.end(),
                  // 短语可以重叠，同一词位只提供一个高亮。
                  [](const Position &a, const Position &b) { return a.offset < b.offset; });
        const char *data = nullptr;
        int size = 0;
        db::check_sqlite(api->xColumnText(fts, static_cast<int>(col), &data, &size),
                         "Read search field");
        const std::string_view text(data, static_cast<std::size_t>(size));
        std::set<std::size_t> paragraph;
        int previous = -1;
        int index = -1;
        Token token;
        for (const auto &hit : hits) {
            while (index < hit.offset) {
                if (ctx.cancel && index % 512 == 0)
                    ctx.cancel->check();
                if (!next_token(text, token))
                    throw LibraryError(LibraryErrorCode::integrity_failed, "search.offset");
                ++index;
            }
            if (details) {
                auto &ranges = ctx.output.matches[names[col]];
                if (ranges.empty() || ranges.back().start != token.start) {
                    ranges.push_back({token.start, token.end, std::nullopt});
                    if (col == 1)
                        ranges.back().source = "body_text";
                }
            } else if (hit.first) {
                const auto &phrase = phrases.at(hit.phrase);
                if (!phrase.prefix || token.key == phrase.words.front())
                    exact.insert(hit.phrase);
                if (previous != token.paragraph)
                    paragraph.clear();
                previous = token.paragraph;
                paragraph.insert(hit.phrase);
                if (phrases.size() > 1 && paragraph.size() == phrases.size())
                    together = true;
                if (exact.size() == phrases.size() && (together || phrases.size() == 1))
                    break;
            }
        }
        if (details && col == 1) {
            sources(text, ctx.output.matches.at("body"));
            excerpts(text, ctx.output);
        }
    }
    return static_cast<double>(exact.size()) * 1e-6 + (together ? 2e-6 : 0.0);
}

// 第一遍只打分，第二遍只处理当前页。错误通过 SQLite 结果码返回。
void match_function(const Fts5ExtensionApi *api, Fts5Context *fts, sqlite3_context *result,
                    int argc, sqlite3_value **) try {
    auto &ctx = *static_cast<Context *>(api->xUserData(fts));
    sqlite3_result_double(result, evaluate(api, fts, ctx, argc > 0));
} catch (const std::bad_alloc &) {
    sqlite3_result_error_nomem(result);
} catch (const LibraryError &error) {
    sqlite3_result_error_code(result, error.code() == LibraryErrorCode::cancelled ? SQLITE_INTERRUPT
                                                                                  : SQLITE_CORRUPT);
} catch (...) {
    sqlite3_result_error_code(result, SQLITE_CORRUPT);
}

// 随 SQLite 连接释放辅助函数的上下文，不访问已结束的外部查询。
void release(void *context) {
    delete static_cast<Context *>(context);
}
} // namespace

// 每条只读连接只服务一个搜索请求，避免把命中或取消令牌交给其他调用。
void register_matches(db::Connection &db, const Expression &expression, SearchHit &output,
                      const CancelToken *cancel) {
    auto *api = db::fts_api(db);
    auto ctx = std::make_unique<Context>(Context{expression, output, cancel});
    db::check_sqlite(api->xCreateFunction(api, "shelf_match", ctx.get(), match_function, release),
                     "Register matches");
    ctx.release();
}
} // namespace markdownshelf::search
