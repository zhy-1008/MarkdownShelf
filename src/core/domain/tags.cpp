#include "markdownshelf/taxonomy.h"

#include "content.h"

namespace markdownshelf {
namespace {
using Id = std::int64_t;
using Code = LibraryErrorCode;
using db::Connection;

// 在写事务内判重，排除当前标签以允许只调整显示大小写。
void check_available(Connection &db, const std::string &key, Id except = 0) {
    auto query = db.prepare("SELECT 1 FROM tags WHERE name_key=? AND id<>?");
    query.bind_text(1, key);
    query.bind_int64(2, except);
    if (query.step()) {
        throw LibraryError(Code::invalid_input, "tag.name_conflict");
    }
}

// 级联前收集全部引用，主键约束保证每份文档仅出现一次。
std::vector<Id> references(Connection &db, Id id) {
    auto query =
        db.prepare("SELECT document_id FROM document_tags WHERE tag_id=? ORDER BY document_id");
    query.bind_int64(1, id);
    std::vector<Id> ids;
    while (query.step()) {
        ids.push_back(query.column_int64(0).value());
    }
    return ids;
}

// 使用反向索引统计该标签实际关联的活跃和回收站文档。
TagMutationResult impact(Connection &db, Id id, const std::string &uuid) {
    auto counts =
        db.prepare("SELECT count(*) FILTER (WHERE d.deleted_at IS NULL),"
                   "count(*) FILTER (WHERE d.deleted_at IS NOT NULL) FROM document_tags dt "
                   "JOIN documents d ON d.id=dt.document_id WHERE dt.tag_id=?");
    counts.bind_int64(1, id);
    counts.step();
    const auto active = counts.column_int64(0).value();
    const auto trash = counts.column_int64(1).value();
    return {active, trash, 0, active + trash, std::nullopt, uuid, detail::epoch(db)};
}

} // namespace

// 唯一名称键提供严格顺序，计数使用关联子查询以保留没有文档的标签。
TagPage Taxonomy::list_tags(TagListQuery query) {
    if (query.page_size < 1 || query.page_size > 200) {
        throw LibraryError(Code::invalid_input, "tag.invalid_page");
    }
    return detail::transact(
        session_, false,
        // 与文档分页区分游标用途，改名、删除、创建或关系变更后拒收旧页。
        [&](Connection &db) {
            TagPage page{};
            page.content_epoch = detail::epoch(db);
            const auto signature = session_.info().library_uuid + "|tags";
            if (query.cursor && (query.cursor->content_epoch != page.content_epoch ||
                                 query.cursor->query != signature)) {
                throw LibraryError(Code::invalid_input, "tag.stale_cursor");
            }
            auto rows = db.prepare(
                "SELECT t.id,t.uuid,t.name,(SELECT count(*) FROM document_tags dt "
                "JOIN documents d ON d.id=dt.document_id WHERE dt.tag_id=t.id AND d.deleted_at IS "
                "NULL) "
                "FROM tags t WHERE t.name_key>coalesce((SELECT name_key FROM tags WHERE id=?),'') "
                "ORDER BY t.name_key LIMIT ?");
            if (query.cursor) {
                rows.bind_int64(1, query.cursor->id);
            } else {
                rows.bind_null(1);
            }
            rows.bind_int64(2, query.page_size + 1);
            Id last = 0;
            while (rows.step()) {
                if (page.items.size() == static_cast<std::size_t>(query.page_size)) {
                    page.cursor = PageCursor{signature, page.content_epoch, last};
                    break;
                }
                last = rows.column_int64(0).value();
                page.items.push_back({rows.column_text(1).value(), rows.column_text(2).value(),
                                      rows.column_int64(3).value()});
            }
            return page;
        });
}

// 原始显示名与去重键分别存储，创建空标签也会使管理列表失效。
TagSummary Taxonomy::create_tag(std::string name) {
    name = detail::display_name(name);
    auto key = detail::name_key(name);
    auto uuid = detail::make_uuid();
    return detail::transact(session_, true,
                            // 唯一性检查和插入共用写锁，失败不发布新 UUID。
                            [&](Connection &db) {
                                check_available(db, key);
                                auto insert = db.prepare(
                                    "INSERT INTO tags(uuid,name,name_key) VALUES(?,?,?)");
                                insert.bind_text(1, uuid);
                                insert.bind_text(2, name);
                                insert.bind_text(3, key);
                                insert.step();
                                detail::changed(db);
                                return TagSummary{uuid, name, 0};
                            });
}

// 保持联接不动，基于提交时的新显示名更新所有受影响的投影。
TagSummary Taxonomy::rename_tag(std::string uuid, std::string new_name) {
    new_name = detail::display_name(new_name);
    auto key = detail::name_key(new_name);
    return detail::transact(session_, true,
                            // 改名不会改变引用集合，只需要收集一次。
                            [&](Connection &db) {
                                auto id = detail::entity_id(db, uuid, false);
                                check_available(db, key, id);
                                auto ids = references(db, id);
                                auto update =
                                    db.prepare("UPDATE tags SET name=?,name_key=? WHERE id=?");
                                update.bind_text(1, new_name);
                                update.bind_text(2, key);
                                update.bind_int64(3, id);
                                update.step();
                                const auto active = impact(db, id, uuid).active_documents;
                                detail::changed(db, ids);
                                return TagSummary{uuid, new_name, active};
                            });
}

// 预览不分配写事务，统计结果只对应此时的快照。
TagMutationResult Taxonomy::preview_delete_tag(std::string uuid) {
    return detail::transact(
        session_, false,
        // 标签已被移除时报告 NotFound，不能把失效标签当成空标签。
        [&](Connection &db) { return impact(db, detail::entity_id(db, uuid, false), uuid); });
}

// 标签级联仅作用于联接表，依据删除前的文档集重算剩余标签。
TagMutationResult Taxonomy::delete_tag(std::string uuid) {
    return detail::transact(session_, true,
                            // 在当前事务重新取得计数，避免依赖已过时的预览。
                            [&](Connection &db) {
                                auto id = detail::entity_id(db, uuid, false);
                                auto ids = references(db, id);
                                auto result = impact(db, id, uuid);
                                auto remove =
                                    db.prepare("DELETE FROM tags WHERE id=? RETURNING id");
                                remove.bind_int64(1, id);
                                if (!remove.step()) {
                                    throw LibraryError(Code::integrity_failed, "tag.delete_failed");
                                }
                                remove.step();
                                result.content_epoch = detail::changed(db, ids);
                                return result;
                            });
}

} // namespace markdownshelf
