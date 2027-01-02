#include "markdownshelf/documents.h"

#include "../platform/library_files_win.h"
#include "content.h"

#include <bcrypt.h>
#include <md4c.h>
#include <utf8proc.h>

#include <array>
#include <chrono>
#include <set>

namespace markdownshelf {
namespace {

using Code = LibraryErrorCode;
using Id = std::int64_t;

// 取统一的 UTC 毫秒，不依赖本地时区。
Id now_ms() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(
               std::chrono::system_clock::now().time_since_epoch())
        .count();
}

} // namespace

using detail::normalize;

// 先检查原始 UTF-8，再把 CRLF 和独立 CR 原地收缩为 LF。
void detail::normalize(std::string &text) {
    if (!text.empty() && !platform::valid_utf8(text)) {
        throw LibraryError(Code::invalid_input, "document.invalid_body");
    }
    std::size_t end = 0;
    for (std::size_t i = 0; i < text.size(); ++i) {
        if (text[i] == '\r') {
            if (i + 1 < text.size() && text[i + 1] == '\n') {
                ++i;
            }
            text[end++] = '\n';
        } else {
            text[end++] = text[i];
        }
    }
    text.resize(end);
}

// Windows CNG 一次性计算正文或查询签名的 SHA-256，不经过系统代码页。
std::string detail::digest(std::string &text) {
    std::array<unsigned char, 32> bytes{};
    if (BCryptHash(BCRYPT_SHA256_ALG_HANDLE, nullptr, 0, reinterpret_cast<PUCHAR>(text.data()),
                   static_cast<ULONG>(text.size()), bytes.data(),
                   static_cast<ULONG>(bytes.size())) < 0) {
        throw LibraryError(Code::io_error, "document.hash_failed");
    }
    constexpr std::string_view hex = "0123456789abcdef";
    std::string result;
    for (auto byte : bytes) {
        result += hex[byte >> 4];
        result += hex[byte & 15];
    }
    return result;
}

namespace {
// MD4C 同步回调借用的有界缓冲区，不在 C 回调内分配内存。
struct Excerpt {
    // 每个 UTF-8 码点最多四字节。
    std::array<char, 640> data{};
    // 当前已使用字节数。
    std::size_t used = 0;
    // 已输出的 Unicode 码点数。
    int count = 0;
    // 下个可见字符前是否需要分隔空格。
    bool space = false;
};

// 块边界仅记录待插入空格，避免首尾空白。
int block_boundary(MD_BLOCKTYPE, void *, void *context) {
    static_cast<Excerpt *>(context)->space = true;
    return 0;
}

// 行内样式不产生可见字符，保留连续文字。
int ignore_span(MD_SPANTYPE, void *, void *) {
    return 0;
}

// 只收集可见文字和代码，忽略 HTML 与链接目的地，达到长度时主动结束解析。
int collect_text(MD_TEXTTYPE type, const char *text, MD_SIZE size, void *context) {
    auto &out = *static_cast<Excerpt *>(context);
    if (type == MD_TEXT_HTML) {
        return 0;
    }
    if (type == MD_TEXT_BR || type == MD_TEXT_SOFTBR) {
        out.space = true;
        return 0;
    }
    // 解析器可能在中止请求后继续交付后续块；每次写入前独立守住码点与数组边界。
    for (MD_SIZE i = 0; i < size;) {
        if (out.count >= 160) {
            return 1;
        }
        utf8proc_int32_t cp = 0;
        const auto length =
            utf8proc_iterate(reinterpret_cast<const utf8proc_uint8_t *>(text + i), size - i, &cp);
        if (length <= 0) {
            return -1;
        }
        if (cp <= 32) {
            out.space = true;
        } else {
            if (out.space && out.count > 0) {
                if (out.count == 159) {
                    return 1;
                }
                out.data[out.used++] = ' ';
                ++out.count;
            }
            out.space = false;
            if (static_cast<std::size_t>(length) > out.data.size() - out.used) {
                return -1;
            }
            for (int j = 0; j < length; ++j) {
                out.data[out.used++] = text[i + j];
            }
            if (++out.count == 160) {
                return 1;
            }
        }
        i += static_cast<MD_SIZE>(length);
    }
    return 0;
}

} // namespace

using detail::excerpt;

// 保存时解析一次，分页不会把整篇正文载入列表。
std::string detail::excerpt(const std::string &text) {
    Excerpt out;
    MD_PARSER parser{};
    parser.flags = MD_DIALECT_GITHUB;
    parser.enter_block = block_boundary;
    parser.leave_block = block_boundary;
    parser.enter_span = ignore_span;
    parser.leave_span = ignore_span;
    parser.text = collect_text;
    if (md_parse(text.data(), static_cast<MD_SIZE>(text.size()), &parser, &out) < 0) {
        throw LibraryError(Code::invalid_input, "document.parse_failed");
    }
    return {out.data.data(), out.used};
}

namespace detail {
// 详情与列表共用前十列，列表 SQL 永远不选择完整正文。
const std::string columns = "SELECT "
                            "d.id,d.uuid,d.title,c.uuid,c.name,d.summary,d.created_at,d.modified_"
                            "at,d.last_read_at,d.favorite ";
// 分类缺省时仍须保留文档。
const std::string source = " FROM documents d LEFT JOIN categories c ON c.id=d.category_id ";

// 在同一快照查询当前行的标签，按规范键排序，保留显示名。
DocumentSummary summary(db::Connection &db, db::Statement &row) {
    DocumentSummary item{};
    item.uuid = row.column_text(1).value();
    item.title = row.column_text(2).value();
    if (auto category = row.column_text(3)) {
        item.category = NamedItem{*category, row.column_text(4).value()};
    }
    item.summary = row.column_text(5).value();
    item.created_at = row.column_int64(6).value();
    item.modified_at = row.column_int64(7).value();
    item.last_read_at = row.column_int64(8);
    item.favorite = row.column_int64(9).value() != 0;
    auto tags =
        db.prepare("SELECT t.uuid,t.name FROM document_tags dt JOIN tags t ON t.id=dt.tag_id "
                   "WHERE dt.document_id=? ORDER BY t.name_key");
    tags.bind_int64(1, row.column_int64(0).value());
    while (tags.step()) {
        item.tags.push_back({tags.column_text(0).value(), tags.column_text(1).value()});
    }
    return item;
}

} // namespace detail

namespace {
using detail::columns;
using detail::source;
using detail::summary;

// 读取同一活跃文档的摘要、正文与修订号，不改变阅读时间。
DocumentDetail read_detail(db::Connection &db, const std::string &uuid) {
    detail::check_uuid(uuid);
    auto row = db.prepare(columns + ",d.body_md,d.body_sha256,d.revision" + source +
                          "WHERE d.uuid=? AND d.deleted_at IS NULL");
    row.bind_text(1, uuid);
    if (!row.step()) {
        throw LibraryError(Code::not_found, "document.not_found");
    }
    return {summary(db, row), row.column_text(10).value(), row.column_text(11).value(),
            row.column_int64(12).value()};
}

// 只接受明确的范围组合，使用递归集合保留分类本身及其全部后代。
std::string scope_filter(db::Connection &db, const ListQuery &q) {
    if (!q.category_uuid && q.scope == "recent") {
        return " AND d.last_read_at IS NOT NULL";
    }
    if (q.scope == "category" && q.category_uuid) {
        detail::entity_id(db, *q.category_uuid, true);
        return " AND d.category_id IN (WITH RECURSIVE tree(id) AS ("
               "SELECT id FROM categories WHERE uuid=:category UNION "
               "SELECT c.id FROM categories c JOIN tree t ON c.parent_id=t.id) SELECT id FROM "
               "tree)";
    }
    if (!q.category_uuid &&
        (q.scope == "all" || q.scope == "favorites" || q.scope == "uncategorized")) {
        return q.scope == "uncategorized" ? " AND d.category_id IS NULL" : "";
    }
    throw LibraryError(Code::invalid_input, "document.invalid_scope");
}

} // namespace

// 绑定分类与标签关系输入，两个页面都不能把失效条件放宽为全部。
std::string detail::list_filter(db::Connection &db, const ListQuery &query, std::string &ids,
                                std::string &signature) {
    const std::set<std::string> tags(query.tag_uuids.begin(), query.tag_uuids.end());
    auto filter = scope_filter(db, query);
    if (query.scope == "favorites" || query.favorite_only) {
        filter += " AND d.favorite=1";
        signature += "|favorite";
    }
    ids = "[";
    for (const auto &tag : tags) {
        signature += "|" + tag;
        if (ids.size() > 1) {
            ids += ",";
        }
        ids += std::to_string(detail::entity_id(db, tag, false));
    }
    ids += "]";
    if (!tags.empty()) {
        filter += " AND NOT EXISTS (SELECT 1 FROM json_each(:tags) t WHERE NOT EXISTS "
                  "(SELECT 1 FROM document_tags r WHERE r.document_id=d.id AND "
                  "r.tag_id=t.value))";
    }
    return filter;
}

// 分类和标签外键在同一事务中解析，任意失效标签使新文档一并回滚。
DocumentDetail Document::create(std::string title, std::optional<std::string> category_uuid,
                                std::vector<std::string> tag_uuids) {
    title = detail::display_name(title);
    const auto key = detail::name_key(title);
    const auto uuid = detail::make_uuid();
    std::string empty;
    const auto hash = detail::digest(empty);
    return detail::transact(
        session_, true,
        // 写入空正文和去重后的初始关系，再返回事务内读取的完整值。
        [&](db::Connection &db) {
            auto insert =
                db.prepare("INSERT INTO documents(uuid,title,title_sort_key,category_id,body_md,"
                           "body_sha256,summary,revision,created_at,modified_at) "
                           "VALUES(?1,?2,?3,?4,'',?5,'',1,?6,?6) RETURNING id");
            insert.bind_text(1, uuid);
            insert.bind_text(2, title);
            insert.bind_text(3, key);
            if (category_uuid) {
                insert.bind_int64(4, detail::entity_id(db, *category_uuid, true));
            } else {
                insert.bind_null(4);
            }
            insert.bind_text(5, hash);
            insert.bind_int64(6, now_ms());
            if (!insert.step()) {
                throw LibraryError(Code::integrity_failed, "document.insert_failed");
            }
            const auto id = insert.column_int64(0).value();
            insert.step();
            auto link = db.prepare("INSERT INTO document_tags(document_id,tag_id) VALUES(?,?)");
            for (auto &tag : std::set<std::string>(tag_uuids.begin(), tag_uuids.end())) {
                link.bind_int64(1, id);
                link.bind_int64(2, detail::entity_id(db, tag, false));
                link.step();
                link.reset();
            }
            detail::changed(db, {id});
            return read_detail(db, uuid);
        });
}

// 同步读取只借用调用线程的连接。
DocumentDetail Document::get(std::string uuid) {
    return detail::transact(session_, false,
                            // 使用同一快照装配文档与关系。
                            [&](db::Connection &db) { return read_detail(db, uuid); });
}

// 在同一个读快照中复用准备语句，后台恢复页签时无需载入所有大文档。
std::vector<DocumentSummary> Document::summaries(std::vector<std::string> uuids) {
    return detail::transact(session_, false,
                            // 仅使用本库可见的文档，不对已失效标签执行阅读操作。
                            [&](db::Connection &db) {
                                auto row = db.prepare(detail::columns + detail::source +
                                                      " WHERE d.uuid=? AND d.deleted_at IS NULL");
                                std::vector<DocumentSummary> items;
                                std::set<std::string> seen;
                                for (const auto &uuid : uuids) {
                                    detail::check_uuid(uuid);
                                    if (!seen.insert(uuid).second) {
                                        continue;
                                    }
                                    row.bind_text(1, uuid);
                                    if (row.step()) {
                                        items.push_back(detail::summary(db, row));
                                    }
                                    row.reset();
                                }
                                return items;
                            });
}

// 锁内取时钟，重复毫秒内的激活不产生额外失效，也不重写全文投影。
ReadResult Document::mark_read(std::string uuid) {
    detail::check_uuid(uuid);
    return detail::transact(
        session_, true,
        // 已回收和不存在的目标统一拒绝，版本更新失败会一并撤销时间写入。
        [&](db::Connection &db) {
            auto row = db.prepare(
                "SELECT last_read_at FROM documents WHERE uuid=? AND deleted_at IS NULL");
            row.bind_text(1, uuid);
            if (!row.step()) {
                throw LibraryError(Code::not_found, "document.not_found");
            }
            const auto time = now_ms();
            if (row.column_int64(0) == time) {
                return ReadResult{uuid, time, detail::epoch(db)};
            }
            auto update = db.prepare("UPDATE documents SET last_read_at=? WHERE uuid=?");
            update.bind_int64(1, time);
            update.bind_text(2, uuid);
            update.step();
            return ReadResult{uuid, time, detail::changed(db)};
        });
}

// 在加写锁前计算规范正文、哈希与摘录，锁内只执行条件更新与失效登记。
SaveResult Document::save(std::string uuid, Id expected_revision, std::string markdown,
                          std::string reason, EditToken edit_token,
                          std::optional<std::string> title, std::vector<std::string> asset_leases) {
    detail::check_uuid(uuid);
    detail::check_uuid(edit_token.edit_session_id);
    if (expected_revision <= 0 || edit_token.edit_seq < 0 ||
        (reason != "manual" && reason != "auto" && reason != "close")) {
        throw LibraryError(Code::invalid_input, "document.invalid_save");
    }
    if (title) {
        title = detail::display_name(*title);
    }
    normalize(markdown);
    const auto hash = detail::digest(markdown);
    const auto plain = excerpt(markdown);
    return detail::transact(
        session_, true,
        // WHERE 与 revision 递增在单条语句内完成，避免先读后写覆盖其他提交。
        [&](db::Connection &db) {
            auto update = db.prepare(
                "UPDATE documents SET body_md=?,body_sha256=?,summary=?,"
                "modified_at=?,title=coalesce(?,title),title_sort_key=coalesce(?,title_sort_key),"
                "revision=revision+1 WHERE uuid=? AND deleted_at IS NULL AND revision=? RETURNING "
                "id,revision");
            const auto saved = now_ms();
            update.bind_text(1, markdown);
            update.bind_text(2, hash);
            update.bind_text(3, plain);
            update.bind_int64(4, saved);
            if (title) {
                update.bind_text(5, *title);
                update.bind_text(6, detail::name_key(*title));
            } else {
                update.bind_null(5);
                update.bind_null(6);
            }
            update.bind_text(7, uuid);
            update.bind_int64(8, expected_revision);
            if (!update.step()) {
                auto exists =
                    db.prepare("SELECT 1 FROM documents WHERE uuid=? AND deleted_at IS NULL");
                exists.bind_text(1, uuid);
                if (!exists.step()) {
                    throw LibraryError(Code::not_found, "document.not_found");
                }
                throw LibraryError(Code::revision_conflict, "document.revision_conflict");
            }
            const auto id = update.column_int64(0).value();
            const auto revision = update.column_int64(1).value();
            update.step();
            detail::link_assets(db, session_.info(), id, false, markdown, edit_token, asset_leases);
            detail::acknowledge_draft(db, id, edit_token, revision);
            return SaveResult{uuid, revision, edit_token, saved, false, detail::changed(db, {id})};
        });
}

// 恢复、另存及放弃在同一事务核对预览令牌。正文、索引和草稿任一步失败都回滚。
std::string Document::resolve_draft(std::string uuid, EditToken token, std::string action,
                                    Id expected_revision) {
    if (action != "restore" && action != "apply" && action != "copy" && action != "discard")
        throw LibraryError(Code::invalid_input, "draft.action");
    return detail::transact(
        session_, true,
        // 仅显式应用允许基础版本漂移，当前正文必须仍为用户刚对照过的版本。
        [&](db::Connection &db) {
            auto [text, base] = detail::draft_body(db, uuid, token);
            auto current = db.prepare(
                "SELECT id,revision,title FROM documents WHERE uuid=? AND deleted_at IS NULL");
            current.bind_text(1, uuid);
            if (!current.step())
                throw LibraryError(Code::not_found, "document.not_found");
            const auto source_id = current.column_int64(0).value();
            const auto revision = current.column_int64(1).value();
            if (action == "discard") {
                detail::acknowledge_draft(db, source_id, token, revision);
                return uuid;
            }
            if (action != "copy" &&
                (revision != expected_revision || (action == "restore" && base != revision)))
                throw LibraryError(Code::revision_conflict, "draft.conflict");
            normalize(text);
            const auto hash = detail::digest(text);
            const auto plain = excerpt(text);
            const bool copy = action == "copy";
            const auto key = copy ? detail::make_uuid() : uuid;
            auto write =
                db.prepare(copy ? "INSERT INTO "
                                  "documents(uuid,title,title_sort_key,category_id,body_md,body_"
                                  "sha256,summary,revision,created_at,modified_at) "
                                  "SELECT ?5,?6,?7,category_id,?1,?2,?3,1,?4,?4 FROM documents "
                                  "WHERE id=?8 RETURNING id"
                                : "UPDATE documents SET "
                                  "body_md=?1,body_sha256=?2,summary=?3,modified_at=?4,revision="
                                  "revision+1 WHERE uuid=?5 AND revision=?6 RETURNING id");
            write.bind_text(1, text);
            write.bind_text(2, hash);
            write.bind_text(3, plain);
            write.bind_int64(4, now_ms());
            write.bind_text(5, key);
            if (copy) {
                const auto title = current.column_text(2).value() + "（草稿）";
                write.bind_text(6, title);
                write.bind_text(7, detail::name_key(title));
                write.bind_int64(8, source_id);
            } else {
                write.bind_int64(6, expected_revision);
            }
            if (!write.step())
                throw LibraryError(Code::revision_conflict, "draft.conflict");
            const auto id = write.column_int64(0).value();
            write.step();
            detail::changed(db, {id});
            detail::link_assets(db, session_.info(), id, false, text, token, {});
            detail::acknowledge_draft(db, source_id, token, copy ? revision : revision + 1);
            return key;
        });
}

// 游标携带上页最后一行的位置，按同一版本重新取排序值，主键始终升序打破平局。
DocumentPage Document::list(ListQuery query) {
    if (query.page_size < 1 || query.page_size > 200) {
        throw LibraryError(Code::invalid_input, "document.invalid_page");
    }
    const auto sort = query.effective_sort();
    const auto field = detail::sort_column(sort);
    const bool asc = sort.direction == "asc";
    return detail::transact(
        session_, false,
        // 读版本、校验范围和装配一页摘要必须位于同一个读快照。
        [&](db::Connection &db) {
            DocumentPage page{};
            page.content_epoch = detail::epoch(db);
            std::string signature = session_.info().library_uuid + "|" + field + "|" +
                                    sort.direction + "|" + query.scope + "|" +
                                    query.category_uuid.value_or("");
            std::string ids;
            auto filter = detail::list_filter(db, query, ids, signature);
            // 空阅读时间两种方向都排末尾，游标和排序复用完全相同的表达式。
            const auto key = [&](std::string alias) {
                auto value = alias + "." + field;
                return field == "last_read_at"
                           ? "coalesce(" + value + (asc ? ",9223372036854775807)" : ",-1)")
                           : value;
            };
            const auto current = key("d");
            std::string join;
            if (query.cursor) {
                if (query.cursor->query != signature ||
                    query.cursor->content_epoch != page.content_epoch) {
                    throw LibraryError(Code::invalid_input, "document.stale_cursor");
                }
                join = " JOIN documents anchor ON anchor.id=:anchor ";
                const auto previous = key("anchor");
                filter += " AND (" + current + (asc ? ">" : "<") + previous + " OR (" + current +
                          "=" + previous + " AND d.id>anchor.id))";
            }
            auto row = db.prepare(columns + source + join + " WHERE d.deleted_at IS NULL" + filter +
                                  " ORDER BY " + current + (asc ? " ASC" : " DESC") +
                                  ",d.id ASC LIMIT :size");
            int index = 1;
            if (query.cursor) {
                row.bind_int64(index++, query.cursor->id);
            }
            if (query.category_uuid) {
                row.bind_text(index++, *query.category_uuid);
            }
            if (!query.tag_uuids.empty()) {
                row.bind_text(index++, ids);
            }
            row.bind_int64(index, query.page_size + 1);
            Id last = 0;
            while (row.step()) {
                if (page.items.size() == static_cast<std::size_t>(query.page_size)) {
                    page.cursor = PageCursor{signature, page.content_epoch, last};
                    break;
                }
                last = row.column_int64(0).value();
                page.items.push_back(summary(db, row));
            }
            return page;
        });
}

// 明确写入目标状态，调用方重复发送同一批命令不会反转既有收藏。
BatchResult Document::mutate_batch(std::vector<std::string> uuids, std::string action,
                                   std::optional<bool> value, std::optional<Id> expected_epoch,
                                   std::optional<std::string> category_uuid) {
    const std::set<std::string> selection(uuids.begin(), uuids.end());
    return detail::transact(
        session_, true,
        // 仅将写入前的输入错误转换为未更改清单，写入和提交失败必须交给事务回滚。
        [&](db::Connection &db) {
            BatchResult result{};
            std::vector<detail::ActiveDocument> documents;
            const bool moving = action == "move";
            std::optional<Id> category;
            try {
                if (moving ? value.has_value()
                           : (action != "favorite" || !value || category_uuid)) {
                    throw LibraryError(Code::invalid_input, "document.invalid_action");
                }
                detail::check_epoch(db, expected_epoch);
                if (moving && category_uuid) {
                    category = detail::entity_id(db, *category_uuid, true);
                }
                documents = detail::active_documents(db, selection);
            } catch (const LibraryError &error) {
                if (error.code() != Code::invalid_input && error.code() != Code::not_found) {
                    throw;
                }
                result.unchanged_uuids.assign(selection.begin(), selection.end());
                result.error =
                    BatchFailure{std::string(library_error_code_name(error.code())),
                                 error.message_key(), error.retryable(), error.operation_id()};
                result.content_epoch = detail::epoch(db);
                return result;
            }
            auto update = db.prepare(moving ? "UPDATE documents SET category_id=? WHERE id=? AND "
                                              "deleted_at IS NULL RETURNING id"
                                            : "UPDATE documents SET favorite=? WHERE id=? AND "
                                              "deleted_at IS NULL RETURNING id");
            std::vector<Id> affected;
            for (const auto &doc : documents) {
                if (moving ? doc.category_id == category : doc.favorite == *value) {
                    result.unchanged_uuids.push_back(doc.uuid);
                    continue;
                }
                if (!moving) {
                    update.bind_int64(1, *value ? 1 : 0);
                } else if (category) {
                    update.bind_int64(1, *category);
                } else {
                    update.bind_null(1);
                }
                update.bind_int64(2, doc.id);
                if (!update.step()) {
                    throw LibraryError(Code::integrity_failed, moving ? "document.move_failed"
                                                                      : "document.favorite_failed");
                }
                update.step();
                update.reset();
                result.changed_uuids.push_back(doc.uuid);
                if (moving) {
                    affected.push_back(doc.id);
                }
            }
            // 收藏仅改变范围，移动还要在同一事务重算分类路径和重建追补。
            result.content_epoch =
                result.changed_uuids.empty() ? detail::epoch(db) : detail::changed(db, affected);
            return result;
        });
}

} // namespace markdownshelf
