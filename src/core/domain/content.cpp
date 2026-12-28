#include "content.h"

#include "../platform/library_files_win.h"
#include "library_manifest.h"

#include <cstdlib>
#include <memory>
#include <utf8proc.h>

namespace markdownshelf::detail {
namespace {
using Code = LibraryErrorCode;

// 用固定的目录祖先顺序和标签名称键生成四列，回收站行只移除。
void project(db::Connection &db, const std::string &slot, const std::vector<std::int64_t> &ids) {
    if (slot != "a" && slot != "b") {
        throw LibraryError(Code::integrity_failed, "search.invalid_slot");
    }
    const auto table = "search_fts_" + slot;
    auto remove = db.prepare("DELETE FROM " + table + " WHERE rowid=?");
    auto insert =
        db.prepare("INSERT INTO " + table + R"sql((rowid,title,body,category_path,tag_names)
        WITH RECURSIVE path(id,parent_id,name,depth) AS (
            SELECT c.id,c.parent_id,c.name,0 FROM categories c
            JOIN documents d ON d.category_id=c.id WHERE d.id=?1
            UNION ALL SELECT c.id,c.parent_id,c.name,p.depth+1
            FROM categories c JOIN path p ON p.parent_id=c.id
            LIMIT (SELECT count(*) FROM categories)
        )
        SELECT d.id,d.title,d.body_md,
            coalesce((SELECT group_concat(name,' / ' ORDER BY depth DESC) FROM path),'未分类'),
            coalesce((SELECT group_concat(t.name,' ' ORDER BY t.name_key)
                FROM tags t JOIN document_tags dt ON dt.tag_id=t.id WHERE dt.document_id=d.id),'')
        FROM documents d WHERE d.id=?1 AND d.deleted_at IS NULL)sql");
    for (auto id : ids) {
        remove.bind_int64(1, id);
        remove.step();
        remove.reset();
        insert.bind_int64(1, id);
        insert.step();
        insert.reset();
    }
}

} // namespace

// 保持外部 UUID 只有一种字符串表示。
void check_uuid(const std::string &uuid) {
    if (uuid.empty() || canonical_uuid(uuid) != uuid) {
        throw LibraryError(Code::invalid_input, "content.invalid_uuid");
    }
}

// 在写入前验证系统已分配稳定标识。
std::string make_uuid() {
    auto result = platform::new_uuid();
    if (result.empty()) {
        throw LibraryError(Code::io_error, "content.create_identity");
    }
    return result;
}

// 按 Unicode 空白集合扫描码点，同时保留非空白之间的原始字节。
std::string display_name(std::string_view input) {
    if (!platform::valid_utf8(input)) {
        throw LibraryError(Code::invalid_input, "content.invalid_name");
    }
    std::size_t first = input.npos;
    std::size_t last = 0;
    for (std::size_t i = 0; i < input.size();) {
        utf8proc_int32_t cp = 0;
        auto length = utf8proc_iterate(reinterpret_cast<const utf8proc_uint8_t *>(input.data() + i),
                                       static_cast<utf8proc_ssize_t>(input.size() - i), &cp);
        if (length <= 0) {
            throw LibraryError(Code::invalid_input, "content.invalid_name");
        }
        auto next = i + static_cast<std::size_t>(length);
        const auto category = utf8proc_category(cp);
        if (!(cp >= 9 && cp <= 13) && cp != 0x85 && category != UTF8PROC_CATEGORY_ZS &&
            category != UTF8PROC_CATEGORY_ZL && category != UTF8PROC_CATEGORY_ZP) {
            if (first == input.npos) {
                first = i;
            }
            last = next;
        }
        i = next;
    }
    if (first == input.npos) {
        throw LibraryError(Code::invalid_input, "content.empty_name");
    }
    return std::string(input.substr(first, last - first));
}

// 先合成等价序列，再折叠并重新合成，不启用会改变全角等字符的兼容分解。
std::string name_key(const std::string &name) {
    using Buffer = std::unique_ptr<utf8proc_uint8_t, decltype(&std::free)>;
    Buffer normalized(utf8proc_NFC(reinterpret_cast<const utf8proc_uint8_t *>(name.c_str())),
                      &std::free);
    utf8proc_uint8_t *raw = nullptr;
    const auto options = static_cast<utf8proc_option_t>(UTF8PROC_NULLTERM | UTF8PROC_STABLE |
                                                        UTF8PROC_CASEFOLD | UTF8PROC_COMPOSE);
    if (!normalized || utf8proc_map(normalized.get(), 0, &raw, options) < 0) {
        throw LibraryError(Code::invalid_input, "content.invalid_name");
    }
    Buffer folded(raw, &std::free);
    return reinterpret_cast<const char *>(folded.get());
}

// 仅白名单内的字段能进入排序 SQL，方向也须单独检查。
std::string sort_column(const SortSpec &sort) {
    if (sort.direction == "asc" || sort.direction == "desc") {
        if (sort.field == "title") {
            return "title_sort_key";
        }
        if (sort.field == "modified_at" || sort.field == "created_at" ||
            sort.field == "last_read_at") {
            return sort.field;
        }
    }
    throw LibraryError(Code::invalid_input, "content.invalid_sort");
}

// 在调用方事务中取版本，缺少元数据时终止操作。
std::int64_t epoch(db::Connection &db) {
    auto read = db.prepare("SELECT content_epoch FROM library_meta");
    if (!read.step()) {
        throw LibraryError(Code::integrity_failed, "library.invalid_metadata");
    }
    return read.column_int64(0).value();
}

// 预期版本可省略，显式传入时必须匹配当前库的结果版本。
void check_epoch(db::Connection &db, std::optional<std::int64_t> expected) {
    if (expected && *expected != epoch(db)) {
        throw LibraryError(Code::invalid_input, "content.stale_selection");
    }
}

// 先解析整批，再由调用方写入，确保回收站和未知 UUID 不会被静默跳过。
std::vector<ActiveDocument> active_documents(db::Connection &db,
                                             const std::set<std::string> &uuids) {
    if (uuids.empty()) {
        throw LibraryError(Code::invalid_input, "document.empty_selection");
    }
    auto row = db.prepare("SELECT id,favorite FROM documents WHERE uuid=? AND deleted_at IS NULL");
    std::vector<ActiveDocument> documents;
    documents.reserve(uuids.size());
    for (const auto &uuid : uuids) {
        check_uuid(uuid);
        row.bind_text(1, uuid);
        if (!row.step()) {
            throw LibraryError(Code::not_found, "document.not_found");
        }
        documents.push_back({row.column_int64(0).value(), uuid, row.column_int64(1).value() != 0});
        row.reset();
    }
    return documents;
}

// 先验证标识再查表，避免失效筛选被当成全部范围。
std::int64_t entity_id(db::Connection &db, const std::string &uuid, bool category) {
    check_uuid(uuid);
    auto row = db.prepare(category ? "SELECT id FROM categories WHERE uuid=?"
                                   : "SELECT id FROM tags WHERE uuid=?");
    row.bind_text(1, uuid);
    if (!row.step()) {
        throw LibraryError(Code::not_found, category ? "category.not_found" : "tag.not_found");
    }
    return row.column_int64(0).value();
}

// 空影响集仍使列表失效；存在重建任务时即使没有活动槽也必须登记追补。
std::int64_t changed(db::Connection &db, const std::vector<std::int64_t> &ids) {
    {
        auto state = db.prepare(
            "SELECT active_fts_slot,(SELECT rebuild_id FROM search_rebuild) FROM library_meta");
        if (!state.step()) {
            throw LibraryError(Code::integrity_failed, "library.invalid_metadata");
        }
        if (auto slot = state.column_text(0); slot && !ids.empty()) {
            project(db, *slot, ids);
        }
        if (auto rebuild = state.column_text(1); rebuild && !ids.empty()) {
            auto mark = db.prepare("INSERT INTO search_rebuild_changes VALUES(?,?,(SELECT "
                                   "content_epoch+1 FROM library_meta)) "
                                   "ON CONFLICT(rebuild_id,document_id) DO UPDATE SET "
                                   "change_epoch=excluded.change_epoch");
            for (auto id : ids) {
                mark.bind_text(1, *rebuild);
                mark.bind_int64(2, id);
                mark.step();
                mark.reset();
            }
        }
    }
    db.execute("UPDATE library_meta SET content_epoch=content_epoch+1");
    return epoch(db);
}

} // namespace markdownshelf::detail
