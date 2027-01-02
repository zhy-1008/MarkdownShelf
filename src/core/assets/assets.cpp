#include "markdownshelf/assets.h"
#include "../domain/content.h"
#include "../platform/library_files_win.h"
#include <algorithm>
#include <utility>

#include <md4c.h>

namespace markdownshelf {
namespace {
using Code = LibraryErrorCode;
namespace fs = std::filesystem;
using Id = std::int64_t;
constexpr std::size_t limit = 64 * 1024 * 1024;
constexpr std::string_view prefix = "shelf-asset://";

// 文件描述只含生成的单层文件名，数据库和暂存意图不提供任意路径。
struct Record {
    // 永不复用的规范资源标识。
    std::string uuid;
    // 原始文件字节摘要。
    std::string hash;
    // UUID 加白名单后缀。
    std::string path;
    // 实际解码格式。
    std::string mime;
    // 文件字节数。
    Id size;
};

// 仅处理已通过桌面解码的字节，按实际签名选择存储扩展名，拒绝伪装文件。
std::string extension(std::string_view data) {
    if (data.size() > limit || data.size() < 14)
        throw LibraryError(Code::invalid_input, "asset.size");
    if (data.substr(0, 8) == "\x89PNG\r\n\x1a\n" && data.substr(12, 4) == "IHDR")
        return ".png";
    if (data.substr(0, 3) == "\xff\xd8\xff" && data.find("\xff\xd9") != data.npos)
        return ".jpg";
    if ((data.substr(0, 6) == "GIF89a" || data.substr(0, 6) == "GIF87a") && data.back() == ';')
        return ".gif";
    if (data.substr(0, 4) == "RIFF" && data.substr(8, 6) == "WEBPVP")
        return ".webp";
    if (data.substr(0, 2) == "BM" && data.size() >= 54)
        return ".bmp";
    if (data.find("<svg") != data.npos && platform::valid_utf8(data) &&
        data.find("<!") == data.npos && data.find("<script") == data.npos &&
        data.find("href") == data.npos && data.find("url(") == data.npos &&
        data.find("onload") == data.npos && data.find("javascript:") == data.npos)
        return ".svg";
    throw LibraryError(Code::unsupported_format, "asset.format");
}

// 受控路径、响应类型和摘要必须一致，错配时拒绝读取和删除。
std::string media(const std::string &ext) {
    if (ext == ".jpg")
        return "image/jpeg";
    if (ext == ".svg")
        return "image/svg+xml";
    if (ext == ".gif" || ext == ".png" || ext == ".webp" || ext == ".bmp")
        return "image/" + ext.substr(1);
    throw LibraryError(Code::integrity_failed, "asset.path");
}

// 只接受内部查询的固定五列，终止可能把路径拼出资源目录的损坏记录。
Record decode(db::Statement &row) {
    Record r{row.column_text(0).value(), row.column_text(1).value(), row.column_text(2).value(),
             row.column_text(3).value(), row.column_int64(4).value()};
    detail::check_uuid(r.uuid);
    if (r.path.compare(0, r.uuid.size(), r.uuid) != 0 ||
        media(r.path.substr(r.uuid.size())) != r.mime || r.hash.size() != 64 || r.size <= 0 ||
        r.size > static_cast<Id>(limit))
        throw LibraryError(Code::integrity_failed, "asset.metadata");
    return r;
}

// 旧库未使用图片时不写入任何新表。
bool available(db::Connection &db) {
    auto row =
        db.prepare("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='asset_pending'");
    return row.step();
}

// 暂存目录与资产目录表分离，只有正文或草稿事务能提升候选。三类关系均受外键保护。
void ensure(db::Connection &db) {
    if (available(db))
        return;
    db.execute(R"sql(
CREATE TABLE assets(id INTEGER PRIMARY KEY,uuid TEXT NOT NULL UNIQUE,sha256 TEXT NOT NULL UNIQUE,
 path TEXT NOT NULL UNIQUE,mime TEXT NOT NULL,bytes INTEGER NOT NULL,created_at INTEGER NOT NULL) STRICT;
CREATE TABLE asset_pending(uuid TEXT PRIMARY KEY,sha256 TEXT NOT NULL UNIQUE,path TEXT NOT NULL UNIQUE,
 mime TEXT NOT NULL,bytes INTEGER NOT NULL) STRICT;
CREATE TABLE asset_leases(job_id TEXT NOT NULL,uuid TEXT NOT NULL,lease_id TEXT NOT NULL UNIQUE,
 PRIMARY KEY(job_id,uuid)) STRICT;
CREATE TABLE asset_gc(uuid TEXT PRIMARY KEY,sha256 TEXT NOT NULL,path TEXT NOT NULL UNIQUE,
 mime TEXT NOT NULL,bytes INTEGER NOT NULL,attempts INTEGER NOT NULL DEFAULT 0) STRICT;
CREATE TABLE document_assets(document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
 asset_id INTEGER NOT NULL REFERENCES assets(id),PRIMARY KEY(document_id,asset_id)) STRICT;
CREATE TABLE draft_assets(document_id INTEGER NOT NULL REFERENCES drafts(document_id) ON DELETE CASCADE,
 asset_id INTEGER NOT NULL REFERENCES assets(id),PRIMARY KEY(document_id,asset_id)) STRICT;
CREATE TABLE IF NOT EXISTS document_versions(id INTEGER PRIMARY KEY,
 document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,revision INTEGER NOT NULL,
 title TEXT NOT NULL,body_md TEXT NOT NULL,summary TEXT NOT NULL,reason TEXT NOT NULL,
 created_at INTEGER NOT NULL,pinned INTEGER NOT NULL DEFAULT 0) STRICT;
CREATE TABLE version_assets(version_id INTEGER NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
 asset_id INTEGER NOT NULL REFERENCES assets(id),PRIMARY KEY(version_id,asset_id)) STRICT;
)sql");
}

// 打开普通文件时拒绝重解析点、目录和硬链接，持有同一文件句柄至校验与删除完成。
std::string checked(const fs::path &path, const Record &r, bool remove = false,
                    bool intent = false) {
    auto raw = CreateFileW(path.c_str(), GENERIC_READ | (remove ? DELETE : 0), FILE_SHARE_READ,
                           nullptr, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (raw == INVALID_HANDLE_VALUE) {
        if (remove && GetLastError() == ERROR_FILE_NOT_FOUND)
            return {};
        throw LibraryError(Code::io_error, "asset.unavailable");
    }
    platform::Handle file(raw);
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(raw, &info) ||
        info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT) ||
        info.nNumberOfLinks != 1 || info.nFileSizeHigh ||
        info.nFileSizeLow != static_cast<DWORD>(r.size))
        throw LibraryError(Code::integrity_failed, "asset.changed");
    std::string bytes(static_cast<std::size_t>(r.size), '\0');
    DWORD count = 0;
    if (!ReadFile(raw, bytes.data(), info.nFileSizeLow, &count, nullptr) ||
        count != info.nFileSizeLow || detail::digest(bytes) != r.hash ||
        (!intent && r.uuid + extension(bytes) != r.path))
        throw LibraryError(Code::integrity_failed, "asset.changed");
    if (remove) {
        FILE_DISPOSITION_INFO disposition{TRUE};
        if (!SetFileInformationByHandle(raw, FileDispositionInfo, &disposition,
                                        sizeof(disposition)))
            throw LibraryError(Code::io_error, "asset.remove");
    }
    return bytes;
}

// 受管暂存目录必须是本库普通子目录，句柄禁止更名至发布结束。
platform::Handle staging(const fs::path &path) {
    if (!CreateDirectoryW(path.c_str(), nullptr) && GetLastError() != ERROR_ALREADY_EXISTS)
        throw LibraryError(Code::io_error, "asset.staging");
    auto raw = CreateFileW(path.c_str(), FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           nullptr, OPEN_EXISTING,
                           FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (raw == INVALID_HANDLE_VALUE)
        throw LibraryError(Code::io_error, "asset.staging");
    platform::Handle guard(raw);
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(raw, &info) ||
        !(info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) ||
        info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)
        throw LibraryError(Code::integrity_failed, "asset.staging");
    return guard;
}

// 暂存文件采用独占创建，部分写入尽力移除，完整写入须刷盘。
void persist(const fs::path &path, const std::string &bytes) {
    auto raw = CreateFileW(path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                           FILE_ATTRIBUTE_NORMAL, nullptr);
    if (raw == INVALID_HANDLE_VALUE)
        throw LibraryError(Code::io_error, "asset.create");
    platform::Handle file(raw);
    DWORD written = 0;
    if (!WriteFile(raw, bytes.data(), static_cast<DWORD>(bytes.size()), &written, nullptr) ||
        written != bytes.size() || !FlushFileBuffers(raw)) {
        file.reset();
        DeleteFileW(path.c_str());
        throw LibraryError(Code::io_error, "asset.write");
    }
}

// 清理已知 UUID 的暂存记录，先逐项校验内容。来源不明的文件不参与清理。
void finish_intent(const LibraryInfo &info, const Record &r) {
    const auto temp = info.root / "assets" / ".staging";
    if (GetFileAttributesW(temp.c_str()) == INVALID_FILE_ATTRIBUTES)
        return;
    const auto guard = staging(temp);
    const auto intent = temp / (r.path + ".intent");
    if (GetFileAttributesW(intent.c_str()) == INVALID_FILE_ATTRIBUTES)
        return;
    auto note = info.library_uuid + "\n" + r.path + "\n" + r.hash + "\n" + std::to_string(r.size);
    auto expected = r;
    expected.size = static_cast<Id>(note.size());
    expected.hash = detail::digest(note);
    checked(intent, expected, false, true);
    checked(temp / (r.path + ".part"), r, true);
    checked(intent, expected, true, true);
}

// 先写与库身份绑定的发布意图，再同卷无覆盖发布。重试只允许相同哈希修复缺失文件。
void publish(const LibraryInfo &info, const Record &r, const std::string &bytes) {
    const auto dir = info.root / "assets", target = dir / r.path, temp = dir / ".staging";
    if (GetFileAttributesW(target.c_str()) != INVALID_FILE_ATTRIBUTES) {
        checked(target, r);
        return;
    }
    finish_intent(info, r);
    const auto guard = staging(temp);
    const auto partial = temp / (r.path + ".part"), intent = temp / (r.path + ".intent");
    const auto note =
        info.library_uuid + "\n" + r.path + "\n" + r.hash + "\n" + std::to_string(r.size);
    persist(intent, note);
    try {
        persist(partial, bytes);
        if (!MoveFileExW(partial.c_str(), target.c_str(), MOVEFILE_WRITE_THROUGH))
            throw LibraryError(Code::io_error, "asset.publish");
        checked(target, r);
    } catch (...) {
        try {
            checked(partial, r, true);
        } catch (const LibraryError &) {
        }
        DeleteFileW(intent.c_str());
        throw;
    }
    DeleteFileW(intent.c_str());
}

// 绑定 UUID 参数的单次写入，表名只从内部常量取得。
void erase(db::Connection &db, std::string_view sql, const std::string &key) {
    auto row = db.prepare(sql);
    row.bind_text(1, key);
    row.step();
}

// 仅持有该作业保留凭据时允许解析未提交文件。已提交目录记录可供任意本库文档引用。
Record lookup(db::Connection &db, const std::string &uuid, const std::string &job,
              const std::vector<std::string> *leases = nullptr) {
    if (available(db)) {
        auto row = db.prepare(
            "SELECT uuid,sha256,path,mime,bytes,NULL FROM assets WHERE uuid=?1 "
            "UNION ALL SELECT p.*,l.lease_id FROM asset_pending p JOIN asset_leases l USING(uuid) "
            "WHERE p.uuid=?1 AND l.job_id=?2");
        row.bind_text(1, uuid);
        row.bind_text(2, job);
        if (row.step()) {
            auto lease = row.column_text(5);
            if (!lease || !leases ||
                std::find(leases->begin(), leases->end(), *lease) != leases->end())
                return decode(row);
        }
    }
    throw LibraryError(Code::not_found, "asset.not_found");
}

// 解析器只上报真实图片，忽略普通链接、围栏和行内代码。禁止异常跨越 C 栈。
int image_span(MD_SPANTYPE type, void *raw, void *context) noexcept {
    if (type != MD_SPAN_IMG)
        return 0;
    const auto &src = static_cast<MD_SPAN_IMG_DETAIL *>(raw)->src;
    if (!src.size)
        return 0;
    const std::string_view uri(src.text, src.size);
    if (uri.substr(0, prefix.size()) != prefix)
        return 0;
    try {
        std::string uuid(uri.substr(prefix.size()));
        detail::check_uuid(uuid);
        static_cast<std::set<std::string> *>(context)->insert(uuid);
        return 0;
    } catch (...) {
        return 1;
    }
}

// 在写锁内登记未被任意持久关系和作业保护的候选，提交后才能删除物理文件。
void enqueue(db::Connection &db) {
    db.execute(R"sql(
INSERT INTO asset_gc(uuid,sha256,path,mime,bytes)
SELECT uuid,sha256,path,mime,bytes FROM assets a
 WHERE NOT EXISTS(SELECT 1 FROM document_assets WHERE asset_id=a.id)
 AND NOT EXISTS(SELECT 1 FROM draft_assets WHERE asset_id=a.id)
 AND NOT EXISTS(SELECT 1 FROM version_assets WHERE asset_id=a.id)
 AND NOT EXISTS(SELECT 1 FROM asset_leases WHERE uuid=a.uuid)
UNION ALL SELECT * FROM asset_pending p WHERE NOT EXISTS(SELECT 1 FROM asset_leases WHERE uuid=p.uuid);
DELETE FROM assets WHERE uuid IN (SELECT uuid FROM asset_gc);
DELETE FROM asset_pending WHERE uuid IN (SELECT uuid FROM asset_gc);
)sql");
}
} // namespace

// 使用调用方的快照，避免导出途中另开连接看到更新的资产目录。
std::pair<std::string, std::string>
detail::export_asset(db::Connection &db, const LibraryInfo &info, const std::string &uuid) {
    check_uuid(uuid);
    auto r = lookup(db, uuid, {});
    return {r.path, checked(info.root / "assets" / r.path, r)};
}

// 导入覆盖前也需要建立版本表，即使旧正文没有任何图片。
void detail::ensure_assets(db::Connection &db) {
    ensure(db);
}

// 用 MD4C 解析代替扫描 URI 字符串，去重后在调用者事务内提升候选并替换关联。
void detail::link_assets(db::Connection &db, const LibraryInfo &info, Id id, bool draft,
                         const std::string &text, const EditToken &token,
                         const std::vector<std::string> &leases) {
    std::set<std::string> keys;
    if (text.find(prefix) != text.npos) {
        MD_PARSER parser{};
        parser.flags = MD_DIALECT_GITHUB;
        parser.enter_block = parser.leave_block = [](MD_BLOCKTYPE, void *, void *) { return 0; };
        parser.enter_span = image_span;
        parser.leave_span = [](MD_SPANTYPE, void *, void *) { return 0; };
        parser.text = [](MD_TEXTTYPE, const char *, MD_SIZE, void *) { return 0; };
        if (md_parse(text.data(), static_cast<MD_SIZE>(text.size()), &parser, &keys) != 0)
            throw LibraryError(Code::invalid_input, "asset.uri");
    }
    if (!available(db)) {
        if (!keys.empty())
            throw LibraryError(Code::not_found, "asset.not_found");
        return;
    }
    const std::string table = draft ? "draft_assets" : "document_assets";
    auto reset = db.prepare("DELETE FROM " + table + " WHERE document_id=?");
    reset.bind_int64(1, id);
    reset.step();
    for (const auto &uuid : keys) {
        auto r = lookup(db, uuid, token.edit_session_id, &leases);
        checked(info.root / "assets" / r.path, r);
        auto promote = db.prepare(
            "INSERT INTO assets(uuid,sha256,path,mime,bytes,created_at) "
            "SELECT *,CAST(unixepoch('subsec')*1000 AS INTEGER) FROM asset_pending WHERE uuid=?");
        promote.bind_text(1, uuid);
        promote.step();
        erase(db, "DELETE FROM asset_pending WHERE uuid=?", uuid);
        auto link = db.prepare("INSERT INTO " + table + " SELECT ?,id FROM assets WHERE uuid=?");
        link.bind_int64(1, id);
        link.bind_text(2, uuid);
        link.step();
    }
}

// 跨两个事务持有维护锁。先持久化候选与所有者，再发布；崩溃后可按数据库记录复核归属。
AssetRef Asset::stage(std::string data, std::string job_id) {
    detail::check_uuid(job_id);
    const auto ext = extension(data), hash = detail::digest(data);
    const std::lock_guard lock(session_.maintenance_);
    std::string lease;
    auto record = detail::transact(
        session_, true,
        // 同哈希共享一个文件，各作业的凭据互相独立。
        [&](db::Connection &db) {
            ensure(db);
            auto row = db.prepare("SELECT uuid,sha256,path,mime,bytes FROM assets WHERE sha256=?1 "
                                  "UNION ALL SELECT * FROM asset_pending WHERE sha256=?1");
            row.bind_text(1, hash);
            Record r{};
            if (row.step())
                r = decode(row);
            else {
                auto key = detail::make_uuid();
                r = {key, hash, key + ext, media(ext), static_cast<Id>(data.size())};
                auto add = db.prepare("INSERT INTO asset_pending VALUES(?,?,?,?,?)");
                add.bind_text(1, key);
                add.bind_text(2, r.hash);
                add.bind_text(3, r.path);
                add.bind_text(4, r.mime);
                add.bind_int64(5, r.size);
                add.step();
            }
            auto hold =
                db.prepare("INSERT INTO asset_leases VALUES(?,?,?) ON CONFLICT(job_id,uuid) "
                           "DO UPDATE SET job_id=excluded.job_id RETURNING lease_id");
            hold.bind_text(1, job_id);
            hold.bind_text(2, r.uuid);
            hold.bind_text(3, detail::make_uuid());
            if (!hold.step())
                throw LibraryError(Code::io_error, "asset.lease");
            lease = hold.column_text(0).value();
            hold.step();
            return r;
        });
    detail::SessionAccess::run(session_, true,
                               // 会话锁保护库根身份直到回读完成。
                               [&](db::Connection &) { publish(session_.info(), record, data); });
    return {record.uuid, std::string(prefix) + record.uuid, lease};
}

// 在受保护的读事务中解析，只有实际内容、格式与目录完全一致才交给上层。
std::pair<std::string, std::string> Asset::read(std::string uuid, std::string job_id) {
    detail::check_uuid(uuid);
    if (!job_id.empty())
        detail::check_uuid(job_id);
    return detail::transact(session_, false,
                            // 返回值拥有图片字节，不把文件句柄传出会话。
                            [&](db::Connection &db) {
                                auto r = lookup(db, uuid, job_id);
                                return std::make_pair(
                                    r.mime, checked(session_.info().root / "assets" / r.path, r));
                            });
}

// 先释放本作业的全部持有，再与其他发布和回收操作协调。
void Asset::release_job(std::string job_id) {
    detail::check_uuid(job_id);
    {
        const std::lock_guard lock(session_.maintenance_);
        detail::SessionAccess::run(session_, true,
                                   // 同一作业重复收尾不会移除其他持有者。
                                   [&](db::Connection &db) {
                                       if (available(db))
                                           erase(db, "DELETE FROM asset_leases WHERE job_id=?",
                                                 job_id);
                                   });
    }
    collect();
}

// 只在独占重开后回收上一进程的临时凭据。未知文件没有候选行，保留原样。
void Asset::recover() {
    if (!detail::transact(session_, false, available))
        return;
    detail::SessionAccess::run(
        session_, true,
        // 先前的会话已结束，持久关系继续独立保护文件。
        [&](db::Connection &db) {
            db.execute("DELETE FROM asset_leases");
            auto query = db.prepare("SELECT uuid,sha256,path,mime,bytes FROM assets");
            while (query.step()) {
                try {
                    finish_intent(session_.info(), decode(query));
                } catch (const LibraryError &) {
                    // 不确定归属的意图保持原样，不能因此破坏已经提交的文件。
                    OutputDebugStringW(L"MarkdownShelf: asset.intent_unverified");
                }
            }
        });
    collect();
}

// 从提交后的墓碑恢复，缺失按已删除处理。内容不符或被占用时保留可重试记录。
Id Asset::collect() {
    const std::lock_guard lock(session_.maintenance_);
    detail::SessionAccess::run(
        session_, true,
        // 一级事务将无引用的资产移出目录，防止在删除途中接受新的旧 UUID 引用。
        [](db::Connection &db) {
            if (available(db))
                enqueue(db);
        });
    return detail::transact(
        session_, true,
        // 二级事务再次核对持有者、路径和哈希。提交前异常不会丢失墓碑。
        [&](db::Connection &db) -> Id {
            if (!available(db))
                return 0;
            std::vector<Record> rows;
            auto query = db.prepare(
                "SELECT * FROM asset_gc g WHERE "
                "NOT EXISTS(SELECT 1 FROM assets WHERE uuid=g.uuid OR path=g.path) AND "
                "NOT EXISTS(SELECT 1 FROM asset_pending WHERE uuid=g.uuid OR path=g.path) AND "
                "NOT EXISTS(SELECT 1 FROM asset_leases WHERE uuid=g.uuid)");
            while (query.step())
                rows.push_back(decode(query));
            const auto dir = session_.info().root / "assets";
            for (const auto &r : rows) {
                try {
                    finish_intent(session_.info(), r);
                    checked(dir / r.path, r, true);
                    erase(db, "DELETE FROM asset_gc WHERE uuid=?", r.uuid);
                } catch (const LibraryError &) {
                    erase(db, "UPDATE asset_gc SET attempts=attempts+1 WHERE uuid=?", r.uuid);
                }
            }
            auto count = db.prepare("SELECT count(*) FROM asset_gc");
            count.step();
            return count.column_int64(0).value();
        });
}
} // namespace markdownshelf
