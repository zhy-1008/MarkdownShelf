#include "index.h"
#include "../domain/content.h"

namespace markdownshelf::search {
// 表名是 SQL 标识符，只接受两个固定值。
std::string table_name(const std::string &slot) {
    if (slot != "a" && slot != "b")
        throw LibraryError(LibraryErrorCode::integrity_failed, "search.invalid_slot");
    return "search_fts_" + slot;
}

// 表结构与词典版本一起更新，SQL 列顺序即 BM25 权重顺序。
void create_slot(db::Connection &db, const std::string &slot) {
    db.execute("CREATE VIRTUAL TABLE " + table_name(slot) +
               " USING fts5(title,body,category_path,tag_names,tokenize='shelf_v1')");
}

// 分隔符与显示字符等长，回传时直接替换，单个组件内原有的斜杠不引入边界。
std::string metadata_sql(bool boundaries) {
    const std::string path = boundaries ? "' '||char(31)||' '" : "' / '";
    const std::string tags = boundaries ? "char(31)" : "' '";
    return R"sql(coalesce((WITH RECURSIVE path(id,parent_id,name,depth) AS (
        SELECT id,parent_id,name,0 FROM categories WHERE id=d.category_id
        UNION ALL SELECT c.id,c.parent_id,c.name,p.depth+1
        FROM categories c JOIN path p ON p.parent_id=c.id LIMIT (SELECT count(*) FROM categories)
    ) SELECT group_concat(name,)sql" +
           path + R"sql( ORDER BY depth DESC) FROM path),'未分类'),
    coalesce((SELECT group_concat(t.name,)sql" +
           tags + R"sql( ORDER BY t.name_key)
        FROM tags t JOIN document_tags dt ON dt.tag_id=t.id WHERE dt.document_id=d.id),'') )sql";
}

// 软删除和永久删除只移除旧行，恢复、保存与分类调整均按最新业务状态重算。
void project(db::Connection &db, const std::string &slot, const std::vector<std::int64_t> &ids,
             bool boundaries) {
    const auto table = table_name(slot);
    auto remove = db.prepare("DELETE FROM " + table + " WHERE rowid=?");
    auto insert = db.prepare(
        "INSERT INTO " + table +
        "(rowid,title,body,category_path,tag_names) SELECT d.id,d.title,d.body_md," +
        metadata_sql(boundaries) + " FROM documents d WHERE d.id=? AND d.deleted_at IS NULL");
    for (auto id : ids) {
        remove.bind_int64(1, id);
        remove.step();
        remove.reset();
        insert.bind_int64(1, id);
        insert.step();
        insert.reset();
    }
}
} // namespace markdownshelf::search

namespace markdownshelf {
// 只为全新空库提供一次性入口，非空库必须走有校验和追补的重建。
void Search::initialize_empty() {
    detail::SessionAccess::run(
        session_, true,
        // 事务内再次检查，避免覆盖其他任务的待发布槽。
        [](db::Connection &db) {
            auto ready = db.prepare(
                "SELECT 1 FROM library_meta WHERE active_fts_slot IS NULL AND NOT EXISTS(SELECT 1 "
                "FROM documents) AND NOT EXISTS(SELECT 1 FROM search_rebuild)");
            if (!ready.step())
                throw LibraryError(LibraryErrorCode::invalid_input, "search.not_empty");
            ready.step();
            search::create_slot(db, "a");
            db.execute("UPDATE library_meta SET active_fts_slot='a',search_index_version=" +
                       std::to_string(search::version));
            detail::changed(db);
        });
}
} // namespace markdownshelf
