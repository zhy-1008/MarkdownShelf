#include "content.h"

namespace markdownshelf {
namespace {
using Id = std::int64_t;

// 所有标签都须存在，移除尚未关联的标签也不能传入失效 UUID。
std::vector<Id> tag_ids(db::Connection &db, const std::set<std::string> &uuids) {
    std::vector<Id> ids;
    for (const auto &uuid : uuids) {
        ids.push_back(detail::entity_id(db, uuid, false));
    }
    return ids;
}

// 对一篇文档复用增删语句，累计 RETURNING 真正返回的关系数。
Id apply_links(db::Statement &statement, Id document, const std::vector<Id> &tags) {
    Id count = 0;
    for (auto tag : tags) {
        statement.bind_int64(1, document);
        statement.bind_int64(2, tag);
        while (statement.step()) {
            ++count;
        }
        statement.reset();
    }
    return count;
}
} // namespace

// 只写用户明确指定的差集，保留每篇文档其余标签及正文修订号。
TagMutationResult Document::change_tags(std::vector<std::string> document_uuids,
                                        std::vector<std::string> add_tag_uuids,
                                        std::vector<std::string> remove_tag_uuids,
                                        std::optional<Id> expected_epoch) {
    const std::set<std::string> documents(document_uuids.begin(), document_uuids.end());
    const std::set<std::string> add(add_tag_uuids.begin(), add_tag_uuids.end());
    const std::set<std::string> remove(remove_tag_uuids.begin(), remove_tag_uuids.end());
    if (add.empty() && remove.empty()) {
        throw LibraryError(LibraryErrorCode::invalid_input, "tag.empty_change");
    }
    for (const auto &uuid : add) {
        if (remove.count(uuid)) {
            throw LibraryError(LibraryErrorCode::invalid_input, "tag.conflicting_change");
        }
    }
    return detail::transact(
        session_, true,
        // 预检、关系变化、最终投影和结果版本共用一笔写事务。
        [&](db::Connection &db) {
            detail::check_epoch(db, expected_epoch);
            const auto selection = detail::active_documents(db, documents);
            const auto additions = tag_ids(db, add);
            const auto removals = tag_ids(db, remove);
            auto insert = db.prepare("INSERT INTO document_tags(document_id,tag_id) VALUES(?,?) "
                                     "ON CONFLICT(document_id,tag_id) DO NOTHING RETURNING tag_id");
            auto erase = db.prepare("DELETE FROM document_tags WHERE document_id=? AND tag_id=? "
                                    "RETURNING tag_id");
            TagMutationResult result{};
            std::vector<Id> affected;
            for (const auto &doc : selection) {
                const auto added = apply_links(insert, doc.id, additions);
                const auto removed = apply_links(erase, doc.id, removals);
                if (added || removed) {
                    affected.push_back(doc.id);
                    ++result.active_documents;
                    result.added_links += added;
                    result.removed_links += removed;
                }
            }
            result.content_epoch =
                affected.empty() ? detail::epoch(db) : detail::changed(db, affected);
            return result;
        });
}
} // namespace markdownshelf
