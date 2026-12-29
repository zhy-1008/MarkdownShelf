#include "../db/sqlite_internal.h"
#include "../domain/content.h"
#include "tokenizer.h"
#include <algorithm>

namespace markdownshelf {
namespace {
using Code = LibraryErrorCode;

// SQLite 按虚拟机步数轮询，回调不进入 Python。
int interrupt(void *token) {
    return static_cast<const CancelToken *>(token)->cancelled() ? 1 : 0;
}

// 在读快照内确认索引兼容。没有可用索引时仍可独立执行空文本关系过滤。
std::string active(db::Connection &db) {
    auto row = db.prepare("SELECT active_fts_slot,search_index_version FROM library_meta");
    if (!row.step() || !row.column_text(0) || row.column_int64(1) != search::version)
        throw LibraryError(Code::library_busy, "search.index_required");
    return search::table_name(row.column_text(0).value());
}

// 先验证显式方向与字段，默认排序不读取分类树的独立偏好。
std::string ordering(db::Connection &db, const SearchQuery &q, bool blank) {
    if (!q.sort && !blank)
        return "score DESC,d.modified_at DESC,d.id ASC";
    if (q.sort && q.sort->field == "relevance") {
        if (blank || q.sort->direction != "desc")
            throw LibraryError(Code::invalid_input, "search.invalid_sort");
        return "score DESC,d.modified_at DESC,d.id ASC";
    }
    auto sort = q.sort ? *q.sort : detail::default_sort(db);
    return "d." + detail::sort_column(sort) + (sort.direction == "asc" ? " ASC" : " DESC") +
           " NULLS LAST,d.id ASC";
}

// 先按完整精度排定所有候选，以同版本排序中的末行标识定位续页，再为当前页取详情。
SearchPage execute(db::Connection &db, const std::string &library, const SearchQuery &q,
                   const search::Expression &expr, const CancelToken *cancel) {
    if (cancel) {
        cancel->check();
        sqlite3_progress_handler(db::SqliteAccess::handle(db), 500, interrupt,
                                 const_cast<CancelToken *>(cancel));
    }
    SearchPage page{};
    page.content_epoch = detail::epoch(db);
    const auto order = ordering(db, q, expr.blank);
    std::string signature =
        "search|" + library + "|" + q.scope + "|" + q.category_uuid.value_or("") + "|" + order;
    ListQuery scope{};
    scope.scope = q.scope;
    scope.category_uuid = q.category_uuid;
    scope.tag_uuids = q.tag_uuids;
    std::string tags;
    const auto filter = detail::list_filter(db, scope, tags, signature);
    signature += "|text|" + q.text;
    signature = detail::digest(signature);
    if (q.cursor && (q.cursor->content_epoch != page.content_epoch || q.cursor->query != signature))
        throw LibraryError(Code::invalid_input, "search.stale_cursor");
    if (!expr.blank && expr.match.empty())
        return page;
    SearchHit hit{};
    std::string from = " FROM documents d WHERE d.deleted_at IS NULL";
    std::string score = "NULL";
    std::string fields = search::metadata_sql(false);
    std::string match;
    if (!expr.blank) {
        const auto table = active(db);
        search::register_matches(db, expr, hit, cancel);
        match = " JOIN " + table + " ON " + table + ".rowid=d.id AND " + table + " MATCH :query ";
        from = " FROM documents d" + match + " WHERE d.deleted_at IS NULL";
        score = "-bm25(" + table + ",6,1,2,2)+shelf_match(" + table + ")";
        fields = table + ".category_path," + table + ".tag_names,shelf_match(" + table + ",1)";
    }
    auto rows =
        db.prepare("SELECT d.id," + score + " AS score" + from + filter + " ORDER BY " + order);
    int param = 1;
    if (!expr.blank)
        rows.bind_text(param++, expr.match);
    if (q.category_uuid)
        rows.bind_text(param++, *q.category_uuid);
    if (!q.tag_uuids.empty())
        rows.bind_text(param, tags);
    auto data = db.prepare(detail::columns + "," + fields + detail::source + match +
                           " WHERE d.id=:id AND d.deleted_at IS NULL");
    bool found = !q.cursor;
    std::int64_t last = 0;
    while (rows.step()) {
        if (cancel)
            cancel->check();
        const auto id = rows.column_int64(0).value();
        if (!found) {
            found = id == q.cursor->id;
            continue;
        }
        if (page.items.size() == static_cast<std::size_t>(q.page_size)) {
            page.cursor = PageCursor{signature, page.content_epoch, last};
            break;
        }
        last = id;
        hit = SearchHit{};
        if (!expr.blank)
            data.bind_text(1, expr.match);
        data.bind_int64(expr.blank ? 1 : 2, id);
        if (!data.step())
            throw LibraryError(Code::integrity_failed, "search.missing_hit");
        static_cast<DocumentSummary &>(hit) = detail::summary(db, data);
        hit.category_path = data.column_text(10).value();
        hit.tag_names = data.column_text(11).value();
        if (!expr.blank) {
            std::replace(hit.category_path.begin(), hit.category_path.end(), '\x1f', '/');
            std::replace(hit.tag_names.begin(), hit.tag_names.end(), '\x1f', ' ');
        }
        hit.relevance_score = rows.column_double(1);
        page.items.push_back(std::move(hit));
        data.reset();
    }
    if (!found)
        throw LibraryError(Code::invalid_input, "search.stale_cursor");
    if (cancel)
        cancel->check();
    return page;
}
} // namespace

// 工作线程统一使用库错误传递取消，不泄露原查询。
void CancelToken::check() const {
    if (cancelled())
        throw LibraryError(Code::cancelled, "search.cancelled");
}

// 值参数先于读事务解析。连接只在当前线程使用，读快照一直覆盖到结果装配结束。
SearchPage Search::query(SearchQuery query, const CancelToken *cancel_token) {
    if (cancel_token)
        cancel_token->check();
    if (query.page_size < 1 || query.page_size > 200 ||
        (query.scope != "all" && query.scope != "category" && query.scope != "uncategorized"))
        throw LibraryError(Code::invalid_input, "search.invalid_query");
    const auto expr = search::parse(query.text);
    const std::shared_lock reader(session_.readers_);
    return detail::transact(session_, false,
                            // 会话共享锁保证关闭与本次查询互斥。
                            [&](db::Connection &db) {
                                return execute(db, session_.info().library_uuid, query, expr,
                                               cancel_token);
                            });
}
} // namespace markdownshelf
