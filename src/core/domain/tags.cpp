#include "markdownshelf/taxonomy.h"

#include "content.h"

#include <utility>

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

// 级联前按两端反向索引收集引用，合并时用并集覆盖最终目标，重叠文档只刷新一次。
std::vector<Id> references(Connection &db, Id id, std::optional<Id> target = {}) {
    auto query = db.prepare("SELECT document_id FROM document_tags WHERE tag_id=? "
                            "UNION SELECT document_id FROM document_tags WHERE tag_id=? "
                            "ORDER BY document_id");
    query.bind_int64(1, id);
    if (target) {
        query.bind_int64(2, *target);
    } else {
        query.bind_null(2);
    }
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

// 删除与合并共用级联入口，确保来源行确实被删除后才允许刷新投影。
void erase_tag(Connection &db, Id id) {
    auto remove = db.prepare("DELETE FROM tags WHERE id=? RETURNING id");
    remove.bind_int64(1, id);
    if (!remove.step()) {
        throw LibraryError(Code::integrity_failed, "tag.delete_failed");
    }
    remove.step();
}

// 仅在本次事务内使用的合并计划，整数主键不跨预览和写入复用。
struct MergePlan {
    // 即将删除的标签主键。
    Id source;
    // 继续保留的标签主键。
    Id target;
    // 基于当前快照统计的影响范围与实际需要新增的关系数。
    TagMutationResult result;
};

// 来源文档均失去一条关系，只有此前没有目标标签的文档才增加一条。
MergePlan plan_merge(Connection &db, const std::string &source_uuid,
                     const std::string &target_uuid) {
    const auto source = detail::entity_id(db, source_uuid, false);
    const auto target = detail::entity_id(db, target_uuid, false);
    if (source == target) {
        throw LibraryError(Code::invalid_input, "tag.same_target");
    }
    auto result = impact(db, source, source_uuid);
    auto missing = db.prepare("SELECT count(*) FROM document_tags s WHERE s.tag_id=? "
                              "AND NOT EXISTS (SELECT 1 FROM document_tags t "
                              "WHERE t.document_id=s.document_id AND t.tag_id=?)");
    missing.bind_int64(1, source);
    missing.bind_int64(2, target);
    missing.step();
    result.added_links = missing.column_int64(0).value();
    result.retained_uuid = target_uuid;
    return {source, target, std::move(result)};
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
TagMutationResult Taxonomy::delete_tag(std::string uuid, std::optional<Id> expected_epoch) {
    return detail::transact(session_, true,
                            // 在写事务内先检查确认过的版本，再读取真实计数并删除。
                            [&](Connection &db) {
                                detail::check_epoch(db, expected_epoch);
                                auto id = detail::entity_id(db, uuid, false);
                                auto ids = references(db, id);
                                auto result = impact(db, id, uuid);
                                erase_tag(db, id);
                                result.content_epoch = detail::changed(db, ids);
                                return result;
                            });
}

// 只向调用方返回自有统计和 UUID，预览结束即释放读事务。
TagMutationResult Taxonomy::preview_merge_tags(std::string source_uuid, std::string target_uuid) {
    return detail::transact(
        session_, false,
        // 在同一快照校验两端并统计重叠，包括仍在回收站的关联。
        [&](Connection &db) { return plan_merge(db, source_uuid, target_uuid).result; });
}

// 写锁内重新计算计划，先补齐目标关系，再删除来源，最后按最终状态刷新两端文档。
TagMutationResult Taxonomy::merge_tags(std::string source_uuid, std::string target_uuid,
                                       std::optional<Id> expected_epoch) {
    return detail::transact(
        session_, true,
        // 仅忽略同一文档已有目标的主键冲突，其他异常由事务统一回滚。
        [&](Connection &db) {
            detail::check_epoch(db, expected_epoch);
            auto plan = plan_merge(db, source_uuid, target_uuid);
            const auto ids = references(db, plan.source, plan.target);
            auto insert =
                db.prepare("INSERT INTO document_tags(document_id,tag_id) "
                           "SELECT document_id,? FROM document_tags WHERE tag_id=? "
                           "ON CONFLICT(document_id,tag_id) DO NOTHING RETURNING document_id");
            insert.bind_int64(1, plan.target);
            insert.bind_int64(2, plan.source);
            Id added = 0;
            while (insert.step()) {
                ++added;
            }
            if (added != plan.result.added_links) {
                throw LibraryError(Code::integrity_failed, "tag.incomplete_merge");
            }
            erase_tag(db, plan.source);
            plan.result.content_epoch = detail::changed(db, ids);
            return plan.result;
        });
}

} // namespace markdownshelf
