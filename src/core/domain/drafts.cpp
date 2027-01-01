#include "../platform/library_files_win.h"
#include "content.h"
#include <algorithm>

namespace markdownshelf {
namespace {
using Code = LibraryErrorCode;
using Id = std::int64_t;

// 延续工作区的可选表方案，首次写入与建表同事务，旧库只读打开不发生升级。
void ensure_tables(db::Connection &db) {
    db.execute(
        "CREATE TABLE IF NOT EXISTS drafts("
        "document_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,"
        "base_revision INTEGER NOT NULL CHECK(base_revision>0),edit_session_id TEXT NOT NULL,"
        "edit_seq INTEGER NOT NULL CHECK(edit_seq>0),body_md TEXT NOT NULL,"
        "viewport TEXT NOT NULL CHECK(json_valid(viewport)),updated_at INTEGER NOT NULL) STRICT");
    db.execute("CREATE TABLE IF NOT EXISTS draft_receipts("
               "document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,"
               "edit_session_id TEXT NOT NULL,edit_seq INTEGER NOT NULL,revision INTEGER NOT NULL,"
               "PRIMARY KEY(document_id,edit_session_id)) STRICT");
}

// 已确认或明确放弃的序号即使在草稿删除后仍然有效。回执不含正文或视口。
void retire(db::Connection &db, Id id, const EditToken &token, Id revision) {
    auto guard = db.prepare(
        "INSERT INTO draft_receipts VALUES(?,?,?,?) ON CONFLICT(document_id,edit_session_id) "
        "DO UPDATE SET "
        "edit_seq=max(edit_seq,excluded.edit_seq),revision=max(revision,excluded.revision)");
    guard.bind_int64(1, id);
    guard.bind_text(2, token.edit_session_id);
    guard.bind_int64(3, token.edit_seq);
    guard.bind_int64(4, revision);
    guard.step();
    auto drop =
        db.prepare("DELETE FROM drafts WHERE document_id=? AND edit_session_id=? AND edit_seq<=?");
    drop.bind_int64(1, id);
    drop.bind_text(2, token.edit_session_id);
    drop.bind_int64(3, token.edit_seq);
    drop.step();
}

// 只读探测不创建表；未写过草稿的库返回空列表。
bool available(db::Connection &db) {
    auto query = db.prepare("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='drafts'");
    return query.step();
}
} // namespace

// 晚于本次保存的草稿沿用同一条编辑链，基础版本同时推进，其他会话保持原样。
void detail::acknowledge_draft(db::Connection &db, Id id, const EditToken &token, Id revision) {
    ensure_tables(db);
    retire(db, id, token, revision);
    auto next = db.prepare("UPDATE drafts SET base_revision=? WHERE document_id=? AND "
                           "edit_session_id=? AND base_revision=?");
    next.bind_int64(1, revision);
    next.bind_int64(2, id);
    next.bind_text(3, token.edit_session_id);
    next.bind_int64(4, revision - 1);
    next.step();
}

// 令牌与基础版本均在写锁内验证。遇到外部正式写入仍保留旧基础供恢复时对比。
bool Document::put_draft(std::string uuid, Id base_revision, EditToken token, std::string markdown,
                         std::string viewport, std::vector<std::string> asset_leases) {
    detail::check_uuid(uuid);
    detail::check_uuid(token.edit_session_id);
    if (base_revision < 1 || token.edit_seq < 1 || viewport.size() > 1024 ||
        markdown.find('\r') != std::string::npos ||
        (!markdown.empty() && !platform::valid_utf8(markdown))) {
        throw LibraryError(Code::invalid_input, "draft.invalid");
    }
    return detail::transact(
        session_, true,
        // 同一事务检查先到的正式回执、当前草稿归属与视口格式，再决定是否替换。
        [&](db::Connection &db) {
            ensure_tables(db);
            auto row = db.prepare(
                "SELECT d.id,d.revision,r.edit_seq,r.revision,f.edit_session_id,f.edit_seq "
                "FROM documents d LEFT JOIN draft_receipts r ON d.id=r.document_id AND "
                "r.edit_session_id=? "
                "LEFT JOIN drafts f ON d.id=f.document_id WHERE d.uuid=? AND d.deleted_at IS NULL");
            row.bind_text(1, token.edit_session_id);
            row.bind_text(2, uuid);
            if (!row.step())
                throw LibraryError(Code::not_found, "document.not_found");
            if (row.column_int64(2).value_or(0) >= token.edit_seq)
                return false;
            if (row.column_text(4).value_or(token.edit_session_id) != token.edit_session_id ||
                base_revision > row.column_int64(1).value())
                throw LibraryError(Code::revision_conflict, "draft.conflict");
            if (row.column_int64(5).value_or(0) >= token.edit_seq)
                return false;
            auto check = db.prepare(
                "SELECT CASE WHEN json_valid(?1) THEN json_extract(?1,'$.mode') IN ('ir','source') "
                "AND json_type(?1,'$.scroll')='integer' AND json_extract(?1,'$.scroll') BETWEEN 0 "
                "AND 2147483647 "
                "AND (json_type(?1,'$.selection')='null' OR (json_array_length(?1,'$.selection')=2 "
                "AND json_type(?1,'$.selection[0]')='integer' AND "
                "json_type(?1,'$.selection[1]')='integer' "
                "AND json_extract(?1,'$.selection[0]') BETWEEN 0 AND "
                "json_extract(?1,'$.selection[1]') "
                "AND json_extract(?1,'$.selection[1]')<2147483648)) ELSE 0 END");
            check.bind_text(1, viewport);
            if (!check.step() || check.column_int64(0) != 1)
                throw LibraryError(Code::invalid_input, "draft.viewport");
            auto write = db.prepare(
                "INSERT INTO drafts VALUES(?,?,?,?,?,?,CAST(unixepoch('subsec')*1000 AS INTEGER)) "
                "ON CONFLICT(document_id) DO UPDATE SET base_revision=excluded.base_revision,"
                "edit_seq=excluded.edit_seq,body_md=excluded.body_md,viewport=excluded.viewport,"
                "updated_at=excluded.updated_at WHERE "
                "drafts.edit_session_id=excluded.edit_session_id "
                "AND drafts.edit_seq<excluded.edit_seq RETURNING document_id");
            write.bind_int64(1, row.column_int64(0).value());
            write.bind_int64(2, std::max(base_revision, row.column_int64(3).value_or(0)));
            write.bind_text(3, token.edit_session_id);
            write.bind_int64(4, token.edit_seq);
            write.bind_text(5, markdown);
            write.bind_text(6, viewport);
            if (!write.step())
                return false;
            write.step();
            detail::link_assets(db, session_.info(), row.column_int64(0).value(), true, markdown,
                                token, asset_leases);
            return true;
        });
}

// 启动时只取活跃文档的元数据，正文按选中项另读。
std::vector<DraftSummary> Document::list_drafts() {
    return detail::transact(
        session_, false,
        // 时间相同时按文档整数键保持稳定。
        [](db::Connection &db) {
            std::vector<DraftSummary> result;
            if (!available(db))
                return result;
            auto row = db.prepare("SELECT "
                                  "d.uuid,d.title,f.base_revision,f.edit_session_id,f.edit_seq,f."
                                  "viewport,f.updated_at "
                                  "FROM drafts f JOIN documents d ON d.id=f.document_id WHERE "
                                  "d.deleted_at IS NULL ORDER BY f.updated_at DESC,d.id");
            while (row.step()) {
                result.push_back({row.column_text(0).value(),
                                  row.column_text(1).value(),
                                  row.column_int64(2).value(),
                                  {row.column_text(3).value(), row.column_int64(4).value()},
                                  row.column_text(5).value(),
                                  row.column_int64(6).value()});
            }
            return result;
        });
}

// 预览和执行使用同一个精确令牌条件，拒绝已被替换的旧选择。
std::pair<std::string, Id> detail::draft_body(db::Connection &db, const std::string &uuid,
                                              const EditToken &token) {
    check_uuid(uuid);
    check_uuid(token.edit_session_id);
    if (available(db)) {
        auto row = db.prepare(
            "SELECT f.body_md,f.base_revision FROM drafts f JOIN documents d ON d.id=f.document_id "
            "WHERE d.uuid=? AND d.deleted_at IS NULL AND f.edit_session_id=? AND f.edit_seq=?");
        row.bind_text(1, uuid);
        row.bind_text(2, token.edit_session_id);
        row.bind_int64(3, token.edit_seq);
        if (row.step())
            return {row.column_text(0).value(), row.column_int64(1).value()};
    }
    throw LibraryError(Code::revision_conflict, "draft.conflict");
}

// 原文按值返回，不改变阅读时间、正式版本或索引。
std::string Document::preview_draft(std::string uuid, EditToken token) {
    return detail::transact(
        session_, false,
        // 只借用本次调用所属的只读连接。
        [&](db::Connection &db) { return detail::draft_body(db, uuid, token).first; });
}

// 关闭确认覆盖同一页已经持久化的较早序号；任何异源或更晚的草稿都会中止整组。
void Document::discard_drafts(std::vector<std::pair<std::string, EditToken>> items) {
    detail::SessionAccess::run(
        session_, true,
        // 与正文提交共用回执，避免放弃后迟到请求重新创建草稿。
        [&](db::Connection &db) {
            ensure_tables(db);
            for (const auto &[uuid, token] : items) {
                detail::check_uuid(uuid);
                detail::check_uuid(token.edit_session_id);
                if (token.edit_seq < 1)
                    throw LibraryError(Code::invalid_input, "draft.invalid");
                auto row = db.prepare(
                    "SELECT d.id,f.edit_session_id,f.edit_seq FROM documents d LEFT JOIN drafts f "
                    "ON f.document_id=d.id WHERE d.uuid=?");
                row.bind_text(1, uuid);
                if (!row.step() ||
                    row.column_text(1).value_or(token.edit_session_id) != token.edit_session_id ||
                    row.column_int64(2).value_or(0) > token.edit_seq)
                    throw LibraryError(Code::revision_conflict, "draft.conflict");
                retire(db, row.column_int64(0).value(), token, 0);
            }
        });
}
} // namespace markdownshelf
