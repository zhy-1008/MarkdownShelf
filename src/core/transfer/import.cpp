#include "../domain/content.h"
#include "../platform/library_files_win.h"
#include "markdown.h"
#include "markdownshelf/assets.h"
#include "source.h"

#include <algorithm>
#include <numeric>

namespace markdownshelf {
namespace {
namespace fs = std::filesystem;
using Code = LibraryErrorCode;
using namespace transfer;
using Id = std::int64_t;
constexpr std::string_view prefix = "shelf://document/";

// 决策不完整或不属于本计划时禁止开始任何写事务。
[[noreturn]] void invalid() {
    throw LibraryError(Code::invalid_input, "import.resolution");
}

// 一条最终决策的工作状态，由当前导入线程持有并借用计划至调用返回。
struct Row {
    // 已核对候选 ID 的动作。
    const ImportResolution *choice = nullptr;
    // 本次确定的最终文档 UUID，未映射时为空。
    std::string uuid;
    // 未映射的跳过项不需要标题。
    std::string title;
    // 当前来源中字节区间到改写地址的映射。
    Replacements edits;
    // 已发布图片的临时保留凭据。
    std::vector<std::string> leases;
    // 可转换链接对应的目标行。
    std::map<std::size_t, std::size_t> links;
    // 仅新建和更新会写入。
    bool included() const {
        return choice->action != "skip";
    }
};

// 路径映射按原始来源计算，冲突路径不允许猜测。
using Paths = std::map<std::string, std::set<std::size_t>>;

// 先分配整批 UUID，再处理依赖，同名和循环链接都能稳定转换。
std::vector<Row> resolve(const ImportPlan &plan, const std::vector<ImportResolution> &choices,
                         TransferReport &report, Paths &paths) {
    std::map<std::string, const ImportResolution *> by_id;
    std::set<std::string> updates;
    if (plan.items.size() != choices.size())
        invalid();
    for (const auto &choice : choices)
        if (!by_id.emplace(choice.candidate_id, &choice).second)
            invalid();
    std::vector<Row> rows(plan.items.size());
    for (std::size_t i = 0; i < rows.size(); ++i) {
        const auto &item = plan.items[i];
        auto &row = rows[i];
        row.choice = by_id[item.candidate_id];
        if (!row.choice)
            invalid();
        const auto &c = *row.choice;
        if ((c.action != "skip" && c.action != "create" && c.action != "update") ||
            (item.error.size() && row.included()) ||
            c.target_uuid.has_value() != c.revision.has_value())
            invalid();
        const ImportMatch *match = nullptr;
        if (c.target_uuid) {
            for (const auto &m : item.matches)
                if (m.uuid == c.target_uuid && m.revision == c.revision)
                    match = &m;
            if (!match || c.action == "create")
                invalid();
            row.uuid = match->uuid;
        }
        if (c.action == "update" && (!match || !updates.insert(row.uuid).second))
            invalid();
        if (c.action == "create")
            row.uuid = detail::make_uuid();
        if (row.included())
            row.title = Import::title(item, c.title_override, match);
        if (!row.uuid.empty()) {
            paths[path_key(item.source_path)].insert(i);
            for (const auto &alias : item.aliases)
                paths[path_key(alias)].insert(i);
        }
        report.items.push_back({item.source_path,
                                {},
                                row.included()       ? "cancelled"
                                : item.error.empty() ? "skipped"
                                                     : "failed",
                                item.error});
    }
    return rows;
}

// 并查集压缩每条已经遍历的路径，避免长依赖链占满调用栈。
std::size_t root(std::vector<std::size_t> &parents, std::size_t i) {
    while (i != parents[i]) {
        parents[i] = parents[parents[i]];
        i = parents[i];
    }
    return i;
}

// 按无向连通性划分最小事务。显式映射的跳过项只作为已存在的目标。
std::vector<std::vector<std::size_t>> groups(const ImportPlan &plan, std::vector<Row> &rows,
                                             const Paths &paths) {
    std::vector<std::size_t> parents(rows.size());
    std::iota(parents.begin(), parents.end(), std::size_t{0});
    for (std::size_t i = 0; i < rows.size(); ++i) {
        if (!rows[i].included())
            continue;
        const auto &item = plan.items[i];
        for (const auto &ref : item.references) {
            if (ref.image || !internal(ref.url) || ref.url.find('?') != ref.url.npos)
                continue;
            const auto file = local_path(item.source_path, ref.url);
            if (!file || !supported(*file) || fs::u8path(ref.url).is_absolute())
                continue;
            auto it = paths.find(path_key(*file));
            if (it == paths.end() || it->second.size() != 1)
                continue;
            auto target = *it->second.begin();
            rows[i].links.emplace(ref.first, target);
            if (rows[target].included())
                parents[root(parents, target)] = root(parents, i);
        }
    }
    std::map<std::size_t, std::size_t> indices;
    std::vector<std::vector<std::size_t>> result;
    for (std::size_t i = 0; i < rows.size(); ++i) {
        if (!rows[i].included())
            continue;
        auto [it, added] = indices.emplace(root(parents, i), result.size());
        if (added)
            result.emplace_back();
        result[it->second].push_back(i);
    }
    return result;
}

// 对未转换的内部链接区分合法 UUID、目标缺失、格式不支持与路径歧义。
std::string classify(db::Connection &db, const ImportCandidate &item, const Reference &ref,
                     const Paths &paths) {
    const auto &url = ref.url;
    if (url.rfind("shelf:", 0) == 0) {
        if (url.rfind(prefix, 0) != 0)
            return "unsupported_format";
        auto key = url.substr(prefix.size(), url.find('#') - prefix.size());
        try {
            detail::check_uuid(key);
        } catch (const LibraryError &) {
            return "unsupported_format";
        }
        if (url.find('#') != url.npos && fragment(url).empty())
            return "unsupported_format";
        auto target = db.prepare("SELECT 1 FROM documents WHERE uuid=? AND deleted_at IS NULL");
        target.bind_text(1, key);
        return target.step() ? "already_valid" : "target_missing";
    }
    const auto file = local_path(item.source_path, url);
    if (!file || !file->has_extension() || url.find('?') != url.npos ||
        paths.count(path_key(*file)))
        return "unrecognized";
    return supported(*file) ? "target_missing" : "unsupported_format";
}

// 地址只允许读取本机普通文件，拒绝网络卷和经重解析点切换的实际目标。
std::string image_bytes(const fs::path &path) {
    if (GetDriveTypeW(path.root_path().c_str()) != DRIVE_FIXED)
        throw LibraryError(Code::invalid_input, "image.location");
    platform::Handle file(CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr,
                                      OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr));
    if (file.get() == INVALID_HANDLE_VALUE) {
        file.release();
        throw LibraryError(Code::not_found, "image.missing");
    }
    std::wstring physical(32768, L'\0');
    auto n = GetFinalPathNameByHandleW(file.get(), physical.data(),
                                       static_cast<DWORD>(physical.size()), FILE_NAME_NORMALIZED);
    if (!n || n >= physical.size())
        throw LibraryError(Code::invalid_input, "image.location");
    physical.resize(n);
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(file.get(), &info) ||
        (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) ||
        path_key(platform::display_path(physical)) != path_key(path))
        throw LibraryError(Code::invalid_input, "image.location");
    if (info.nFileSizeHigh || info.nFileSizeLow > 64U * 1024 * 1024)
        throw LibraryError(Code::invalid_input, "image.size");
    std::string data(info.nFileSizeLow, '\0');
    DWORD read = 0;
    if (!ReadFile(file.get(), data.data(), info.nFileSizeLow, &read, nullptr) ||
        read != info.nFileSizeLow)
        throw LibraryError(Code::io_error, "image.read");
    return data;
}

// 一次导入持有一组按内容复用的保留引用，正常和异常退出均释放。
struct Images {
    // 同库资源服务，借用会话至导入结束。
    Asset service;
    // 本次调用专属的作业 UUID。
    std::string job = detail::make_uuid();
    // 已验证并发布的内容摘要到作业凭据。
    std::map<std::string, AssetRef> cache;
    // 只有实际调用过发布才需要回收。
    bool staged = false;
    // 调用方可显式检查清理结果，失败留待开库重试。
    bool release() noexcept {
        if (staged) {
            try {
                service.release_job(job);
            } catch (...) {
                return false;
            }
            staged = false;
        }
        return true;
    }
    // 回调异常等提前退出时也要放弃未提交的保留引用。
    ~Images() {
        release();
    }
};

// 只访问真实图片节点，源文件不可用时不添加替换区间。
void stage_images(Images &images, const ImportCandidate &item, Row &row, const ImageCheck &check,
                  TransferReport &result, CancelToken *token) {
    for (const auto &ref : item.references) {
        if (!ref.image || ref.url.rfind("shelf-asset://", 0) == 0)
            continue;
        if (token)
            token->check();
        auto path = local_path(item.source_path, ref.url);
        try {
            if (!path)
                throw LibraryError(Code::invalid_input, "image.offline");
            auto bytes = image_bytes(*path);
            auto hash = detail::digest(bytes);
            if (!images.cache.count(hash)) {
                if (check && !check(bytes))
                    throw LibraryError(Code::unsupported_format, "image.invalid");
                images.staged = true;
                images.cache.emplace(hash, images.service.stage(std::move(bytes), images.job));
            }
            const auto &asset = images.cache.at(hash);
            row.edits[{ref.first, ref.last}] = asset.uri;
            row.leases.push_back(asset.lease_id);
            ++result.images;
        } catch (const LibraryError &error) {
            if (error.code() != Code::not_found && error.code() != Code::invalid_input &&
                error.code() != Code::unsupported_format && error.message_key() != "image.read")
                throw;
            result.image_issues.push_back({item.source_path, ref.line, ref.column, ref.raw,
                                           "retained_original", error.message_key()});
        }
    }
}

// 指纹只对原正文有效，真正改正文时同步清除额外的来源字节。普通保存和草稿恢复共用此规则。
void ensure_sources(db::Connection &db) {
    db.execute(R"sql(
CREATE TABLE IF NOT EXISTS import_sources(
 document_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,source_md TEXT NOT NULL) STRICT;
CREATE TRIGGER IF NOT EXISTS invalidate_import AFTER UPDATE OF body_md ON documents
 WHEN OLD.import_fingerprint IS NOT NULL AND OLD.body_md<>NEW.body_md
 BEGIN
   DELETE FROM import_sources WHERE document_id=NEW.id;
   UPDATE documents SET import_fingerprint=NULL WHERE id=NEW.id;
 END;
)sql");
}

// 覆盖前核对活跃身份并复制旧内容和图片引用，后续失败时保护记录同时回滚。
void protect(db::Connection &db, const Row &row) {
    detail::ensure_assets(db);
    auto save = db.prepare(
        "INSERT INTO "
        "document_versions(document_id,revision,title,body_md,summary,reason,created_at) "
        "SELECT id,revision,title,body_md,summary,'import',CAST(unixepoch('subsec')*1000 AS "
        "INTEGER) "
        "FROM documents WHERE uuid=? AND revision=? AND deleted_at IS NULL RETURNING "
        "id,document_id");
    save.bind_text(1, row.uuid);
    save.bind_int64(2, *row.choice->revision);
    if (!save.step())
        throw LibraryError(Code::revision_conflict, "document.revision_conflict");
    auto assets = db.prepare(
        "INSERT INTO version_assets SELECT ?,asset_id FROM document_assets WHERE document_id=?");
    assets.bind_int64(1, *save.column_int64(0));
    assets.bind_int64(2, *save.column_int64(1));
    save.step();
    assets.step();
}

// 同一事务写入正式标题、索引键、规范化正文和来源指纹，更新不重置分类与收藏。
Id persist(db::Connection &db, const LibraryInfo &info, const Row &row, const ImportCandidate &item,
           const std::string &source, std::optional<Id> category, const std::set<Id> &tags,
           const std::string &job) {
    const bool update = row.choice->action == "update";
    if (update)
        protect(db, row);
    auto body = rewrite(source, row.edits);
    auto write = db.prepare(
        update ? "UPDATE documents SET "
                 "title=?2,title_sort_key=?3,body_md=?4,body_sha256=?5,summary=?6,"
                 "modified_at=CAST(unixepoch('subsec')*1000 AS INTEGER),revision=revision+1 "
                 "WHERE uuid=?1 AND revision=?7 AND deleted_at IS NULL RETURNING id"
               : "INSERT INTO "
                 "documents(uuid,title,title_sort_key,body_md,body_sha256,summary,category_id,"
                 "revision,created_at,modified_at) "
                 "VALUES(?1,?2,?3,?4,?5,?6,?7,1,CAST(unixepoch('subsec')*1000 AS "
                 "INTEGER),CAST(unixepoch('subsec')*1000 AS INTEGER)) RETURNING id");
    write.bind_text(1, row.uuid);
    write.bind_text(2, row.title);
    write.bind_text(3, detail::name_key(row.title));
    write.bind_text(4, body);
    write.bind_text(5, detail::digest(body));
    write.bind_text(6, detail::excerpt(body));
    if (update)
        write.bind_int64(7, *row.choice->revision);
    else if (category)
        write.bind_int64(7, *category);
    else
        write.bind_null(7);
    if (!write.step())
        throw LibraryError(Code::revision_conflict, "document.revision_conflict");
    const auto id = *write.column_int64(0);
    write.step();
    auto stamp = db.prepare("UPDATE documents SET import_fingerprint=? WHERE id=?");
    stamp.bind_text(1, item.fingerprint);
    stamp.bind_int64(2, id);
    stamp.step();
    if (update) {
        auto remove = db.prepare("DELETE FROM import_sources WHERE document_id=?");
        remove.bind_int64(1, id);
        remove.step();
    }
    if (body != source) {
        auto original = db.prepare("INSERT INTO import_sources VALUES(?,?)");
        original.bind_int64(1, id);
        original.bind_text(2, source);
        original.step();
    }
    for (auto tag : tags) {
        auto link = db.prepare("INSERT INTO document_tags VALUES(?,?) ON CONFLICT DO NOTHING");
        link.bind_int64(1, id);
        link.bind_int64(2, tag);
        link.step();
    }
    detail::link_assets(db, info, id, false, body, {job, 1}, row.leases);
    return id;
}

// 只将明确映射的跳过目标用于链接，不能靠标题相同猜测。
void convert(db::Connection &db, const ImportCandidate &item, Row &row,
             const std::vector<Row> &rows, const Paths &paths, TransferReport &result) {
    for (const auto &ref : item.references) {
        if (ref.image || !internal(ref.url))
            continue;
        auto link = row.links.find(ref.first);
        if (link != row.links.end()) {
            const auto &target = rows[link->second];
            if (!target.included()) {
                auto verify = db.prepare(
                    "SELECT 1 FROM documents WHERE uuid=? AND revision=? AND deleted_at IS NULL");
                verify.bind_text(1, target.uuid);
                verify.bind_int64(2, *target.choice->revision);
                if (!verify.step())
                    throw LibraryError(Code::revision_conflict, "document.revision_conflict");
            }
            row.edits[{ref.first, ref.last}] =
                std::string(prefix) + target.uuid + fragment(ref.url);
            ++result.link_summary["converted"];
        } else {
            auto status = classify(db, item, ref, paths);
            ++result.link_summary[status];
            ++result.link_summary["retained_original"];
            result.link_issues.push_back(
                {item.source_path, ref.line, ref.column, ref.raw, status, "link." + status});
        }
    }
}
} // namespace

// 每个连通组独立暂存计数，事务成功返回之后才合并到最终报告。
TransferReport Import::commit(const ImportPlan &plan, const std::vector<ImportResolution> &choices,
                              std::optional<std::string> category,
                              const std::vector<std::string> &tags, CancelToken *token,
                              const TransferProgress &progress, const ImageCheck &check) {
    if (plan.library_uuid != session_.info().library_uuid)
        invalid();
    detail::check_uuid(plan.plan_id);
    TransferReport report;
    Paths paths;
    auto rows = resolve(plan, choices, report, paths);
    auto batches = groups(plan, rows, paths);
    Images images{Asset(session_), detail::make_uuid(), {}, false};
    std::size_t done = 0;
    for (const auto &group : batches) {
        if (token && token->cancelled())
            break;
        TransferReport part;
        bool writing = false;
        try {
            for (auto index : group) {
                if (token)
                    token->check();
                stage_images(images, plan.items[index], rows[index], check, part, token);
            }
            detail::SessionAccess::run(
                session_, true,
                // 所有项重新核验身份及内容，任一失败即回滚本组，包括版本、资源关系和 FTS。
                [&](db::Connection &db) {
                    writing = true;
                    ensure_sources(db);
                    std::optional<Id> category_id;
                    if (category)
                        category_id = detail::entity_id(db, *category, true);
                    std::set<Id> tag_ids;
                    for (const auto &tag : tags)
                        tag_ids.insert(detail::entity_id(db, tag, false));
                    std::vector<Id> ids;
                    for (auto index : group) {
                        if (token)
                            token->check();
                        const auto &item = plan.items[index];
                        auto source = transfer::read_source(item, plan.encoding, token);
                        convert(db, item, rows[index], rows, paths, part);
                        ids.push_back(persist(db, session_.info(), rows[index], item, source,
                                              category_id, tag_ids, images.job));
                        if (ids.size() == 64) {
                            detail::changed(db, ids);
                            ids.clear();
                        }
                    }
                    if (!ids.empty())
                        detail::changed(db, ids);
                    if (token)
                        token->check();
                });
            for (auto index : group) {
                auto &item = report.items[index];
                item.status = "committed";
                item.uuid = rows[index].uuid;
            }
            for (auto &[status, count] : part.link_summary)
                report.link_summary[status] += count;
            report.images += part.images;
            report.committed += group.size();
            report.image_issues.insert(report.image_issues.end(), part.image_issues.begin(),
                                       part.image_issues.end());
            report.link_issues.insert(report.link_issues.end(), part.link_issues.begin(),
                                      part.link_issues.end());
        } catch (const LibraryError &error) {
            for (auto index : group) {
                auto &item = report.items[index];
                item.status = error.code() == Code::cancelled ? "cancelled" : "failed";
                item.reason = error.message_key();
                item.rolled_back = writing;
            }
        }
        done += group.size();
        if (progress && !(token && token->cancelled()))
            progress(done, rows.size());
    }
    report.cancelled = token && token->cancelled();
    report.cleanup_pending = !images.release();
    return report;
}
} // namespace markdownshelf
