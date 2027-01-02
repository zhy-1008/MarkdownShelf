#include "../domain/content.h"
#include "../platform/library_files_win.h"
#include "markdown.h"
#include "source.h"

#include <algorithm>

namespace markdownshelf {
namespace {
namespace fs = std::filesystem;
using Id = std::int64_t;
using Code = LibraryErrorCode;
using namespace transfer;
using Table = std::map<std::string, fs::path>;

// 结构化错误不包含实际的标题和物理路径。
[[noreturn]] void invalid() {
    throw LibraryError(Code::invalid_input, "export.scope");
}
// 暂存、写入、复核和发布失败使用相同的重试错误。
[[noreturn]] void failed() {
    throw LibraryError(Code::io_error, "export.io");
}

// 将目录身份按值带过预览，拒绝执行阶段的同名目录替换。
std::string identity(const platform::Directory &dir) {
    std::string id(reinterpret_cast<const char *>(&dir.identity), sizeof(dir.identity));
    return detail::digest(id);
}

// 目标不能进入库根、受管资源目录或其子目录。
void outside(const LibraryInfo &info, const platform::Directory &parent) {
    auto path = path_key(platform::display_path(parent.path)) + "/";
    auto library = path_key(platform::display_path(info.root)) + "/";
    if (path.rfind(library, 0) == 0)
        throw LibraryError(Code::invalid_input, "export.library");
}

// 从目标父目录下选择一个尚不存在的新名称，不占用或合并任何旧目录。
fs::path destination(const fs::path &parent) {
    for (std::size_t n = 1;; ++n) {
        auto name = n == 1 ? L"MarkdownShelf" : L"MarkdownShelf (" + std::to_wstring(n) + L")";
        auto path = parent / name;
        if (!fs::exists(path))
            return path;
    }
}

// 清理非法字符，按 UTF-16 单元截断且不拆分代理对，结尾不得为点和空格。
std::wstring truncate(std::wstring value, std::size_t count) {
    if (value.size() > count) {
        value.resize(count);
        if (!value.empty() && value.back() >= 0xd800 && value.back() <= 0xdbff)
            value.pop_back();
    }
    while (!value.empty() && (value.back() == L'.' || value.back() == L' '))
        value.pop_back();
    return value.empty() ? L"_" : value;
}

// 所有目录和文件共享父级名字空间。保留后缀预算后重新校验设备名。
fs::path allocate(std::set<std::string> &used, const std::string &title, std::size_t budget,
                  bool document) {
    auto stem = fs::u8path(title).wstring();
    for (auto &ch : stem)
        if (ch < 32 || std::wstring_view(L"<>:\"/\\|?*").find(ch) != std::wstring_view::npos)
            ch = L'_';
    for (std::size_t n = 1;; ++n) {
        std::wstring suffix = n == 1 ? L"" : L" (" + std::to_wstring(n) + L")";
        if (document)
            suffix += L".md";
        if (budget <= suffix.size() + 1)
            throw LibraryError(Code::invalid_input, "export.long_path");
        const auto room = budget - suffix.size();
        auto base = truncate(stem, room);
        try {
            platform::directory_name(fs::path(base).u8string());
        } catch (const LibraryError &) {
            base = L"_" + truncate(base, room - 1);
        }
        fs::path path(base + suffix);
        platform::directory_name(path.u8string());
        if (used.insert(path_key(path)).second)
            return path;
    }
}

// 只保留分类路径所需的名称与父键，事务结束后释放。
struct Category {
    // 顶层的父键为零。
    Id parent;
    // 用户可见名称，尚未做文件名清理。
    std::string name;
};

// 单一快照按内部整数 ID 排序，先分配所有用到的分类，再分配文件名。
void layout(db::Connection &db, const ExportScope &scope, ExportPlan &plan, CancelToken *token) {
    detail::check_epoch(db, scope.content_epoch);
    plan.content_epoch = detail::epoch(db);
    const bool explicit_ids = scope.kind == "single" || scope.kind == "selected";
    if ((scope.kind != "all" && scope.kind != "category" && !explicit_ids) ||
        explicit_ids != !scope.uuids.empty() ||
        (scope.kind == "single" && scope.uuids.size() != 1) ||
        (scope.kind == "category") != scope.category_uuid.has_value())
        invalid();
    std::set<std::string> requested(scope.uuids.begin(), scope.uuids.end());
    for (const auto &uuid : requested)
        detail::check_uuid(uuid);
    const auto branch = scope.category_uuid ? detail::entity_id(db, *scope.category_uuid, true) : 0;
    auto categories = db.prepare("SELECT id,parent_id,name FROM categories ORDER BY id");
    std::map<Id, Category> tree;
    while (categories.step())
        tree.emplace(*categories.column_int64(0),
                     Category{categories.column_int64(1).value_or(0), *categories.column_text(2)});
    auto docs = db.prepare("SELECT uuid,title,category_id,revision FROM documents WHERE deleted_at "
                           "IS NULL ORDER BY id");
    std::vector<std::pair<Id, std::string>> names;
    std::set<Id> needed;
    std::size_t depth = 1;
    while (docs.step()) {
        if (token)
            token->check();
        auto uuid = *docs.column_text(0);
        if (explicit_ids && !requested.erase(uuid))
            continue;
        auto category = docs.column_int64(2).value_or(0);
        std::set<Id> chain;
        for (auto id = category; id; id = tree.at(id).parent) {
            if (!tree.count(id) || !chain.insert(id).second)
                throw LibraryError(Code::integrity_failed, "export.category");
        }
        if (branch && !chain.count(branch))
            continue;
        depth = std::max(depth, chain.size());
        needed.insert(chain.begin(), chain.end());
        names.emplace_back(category, *docs.column_text(1));
        plan.entries.push_back({uuid, *docs.column_int64(3), {}});
    }
    if (!requested.empty())
        throw LibraryError(Code::not_found, "document.not_found");
    const auto root = plan.destination.native().size();
    // 常规目标尽量兼容传统阅读器，超长父目录仍走 Windows 扩展路径。
    const std::size_t limit = root + depth * 12 + 56 < 260 ? 259 : 32000;
    if (root + depth * 12 + 56 > limit)
        throw LibraryError(Code::invalid_input, "export.long_path");
    const auto budget = std::min<std::size_t>(96, (limit - root - 48) / depth - 1);
    std::map<Id, std::set<std::string>> used;
    used[0] = {"assets", "未分类"};
    std::map<Id, fs::path> directories;
    for (auto id : needed) {
        if (token)
            token->check();
        const auto &node = tree.at(id);
        directories[id] = allocate(used[node.parent], node.name, budget, false);
    }
    std::set<std::string> uncategorized;
    for (std::size_t i = 0; i < names.size(); ++i) {
        if (token)
            token->check();
        const auto &[category, title] = names[i];
        fs::path dir;
        if (!category)
            dir = L"未分类";
        for (auto id = category; id; id = tree.at(id).parent)
            dir = dir.empty() ? directories.at(id) : directories.at(id) / dir;
        auto room = std::min<std::size_t>(255, limit - root - dir.native().size() - 2);
        plan.entries[i].path =
            dir / allocate(category ? used[category] : uncategorized, title, room, true);
    }
}

// 记录创建时的文件身份和期望大小，核验与清理均使用这份记录。
struct Written {
    // 同名替换文件不属于本次导出。
    FILE_ID_INFO id;
    // 刷盘前记录的实际字节数。
    std::size_t size;
};

// 复用建库时的同卷暂存和句柄发布，失败时只移除属于本作业的条目。
class Stage {
  public:
    // 父目录由调用方持有到导出结束，随机暂存根始终由句柄守护。
    explicit Stage(const platform::Directory &parent) : stage_(parent, detail::make_uuid()) {}
    // 禁止复制资源所有权。
    Stage(const Stage &) = delete;
    // 禁止转移清理责任。
    Stage &operator=(const Stage &) = delete;
    // 按物理身份逐项清理，外来文件或清理异常都不能触发递归删除。
    ~Stage() {
        if (published_)
            return;
        for (const auto &[file, written] : files_)
            discard(file, written.id);
        for (auto it = dirs_.rbegin(); it != dirs_.rend(); ++it) {
            it->second.handle.reset();
            discard(it->first, it->second.identity);
        }
    }
    // 校验相对路径，始终独占创建，写入期间保持子目录身份稳定。
    void write(const fs::path &relative, const std::string &bytes) {
        if (relative.has_root_path() || relative.empty())
            invalid();
        auto current = stage_.root().path;
        for (const auto &part : relative.parent_path()) {
            platform::directory_name(part.u8string());
            current /= part;
            if (dirs_.count(current))
                continue;
            if (!CreateDirectoryW(current.c_str(), nullptr))
                failed();
            auto dir = platform::resolve_directory(current);
            if (dir.path != current ||
                (GetFileAttributesW(current.c_str()) & FILE_ATTRIBUTE_REPARSE_POINT))
                failed();
            dirs_.emplace(current, std::move(dir));
        }
        platform::directory_name(relative.filename().u8string());
        auto path = current / relative.filename();
        auto raw = CreateFileW(path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                               FILE_ATTRIBUTE_NORMAL, nullptr);
        if (raw == INVALID_HANDLE_VALUE)
            failed();
        platform::Handle file(raw);
        files_.emplace(path, Written{platform::identity_of(raw), bytes.size()});
        DWORD written = 0;
        if (!WriteFile(raw, bytes.data(), static_cast<DWORD>(bytes.size()), &written, nullptr) ||
            written != bytes.size() || !FlushFileBuffers(raw))
            failed();
    }
    // 遍历实际结果，拒绝意外文件、重解析点、截短和同名替换。
    void verify(std::size_t expected, CancelToken &token) const {
        std::size_t count = 0;
        for (const auto &entry : fs::recursive_directory_iterator(stage_.root().path)) {
            token.check();
            const auto &path = entry.path();
            if (GetFileAttributesW(path.c_str()) & FILE_ATTRIBUTE_REPARSE_POINT)
                failed();
            if (entry.is_directory()) {
                if (!dirs_.count(path))
                    failed();
                continue;
            }
            auto it = files_.find(path);
            if (it == files_.end() || !entry.is_regular_file() ||
                entry.file_size() != it->second.size)
                failed();
            auto raw = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr,
                                   OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
            if (raw == INVALID_HANDLE_VALUE)
                failed();
            platform::Handle file(raw);
            if (!platform::same_identity(platform::identity_of(raw), it->second.id))
                failed();
            ++count;
        }
        if (count != expected || count != files_.size())
            failed();
    }
    // 子目录先释放改名限制，根按持有的句柄无覆盖发布。
    void publish(const fs::path &destination) {
        for (auto &dir : dirs_)
            dir.second.handle.reset();
        try {
            stage_.publish(destination);
        } catch (const LibraryError &) {
            failed();
        }
        published_ = true;
    }

  private:
    // 跳过无法安全删除的对象，其余项仍继续清理。
    static void discard(const fs::path &path, const FILE_ID_INFO &id) noexcept {
        try {
            platform::delete_created_entry(path, id);
        } catch (...) {
            // 析构期间不能用清理错误覆盖原始失败。
        }
    }
    // 同卷暂存根由建库平台组件按句柄清理或发布。
    platform::StagedDirectory stage_;
    // 已创建目录的绝对路径与守护句柄，逆序清理子目录优先。
    std::map<fs::path, platform::Directory> dirs_;
    // 实际写入的绝对路径、身份与字节数。
    std::map<fs::path, Written> files_;
    // 发布成功后释放清理责任。
    bool published_ = false;
};

// 路径和锚点都按 UTF-8 逐字节编码，已存在的合法锚点转义仅保留一次。
std::string encoded(std::string_view text, bool anchor) {
    constexpr std::string_view hex = "0123456789ABCDEF", digits = "0123456789ABCDEFabcdef";
    std::string url;
    for (std::size_t i = 0; i < text.size(); ++i) {
        auto c = text[i];
        auto byte = static_cast<unsigned char>(c);
        if (anchor && c == '%' && i + 2 < text.size() && digits.find(text[i + 1]) != digits.npos &&
            digits.find(text[i + 2]) != digits.npos) {
            url += text.substr(i, 3);
            i += 2;
        } else if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
                   std::string_view("-._~/").find(c) != std::string_view::npos)
            url += c;
        else {
            url += '%';
            url += hex[byte >> 4];
            url += hex[byte & 15];
        }
    }
    return url;
}

// 从当前文档的父目录出发，分开编码路径和可解析的显式锚点。
std::string relative_url(const fs::path &target, const fs::path &source, const std::string &url) {
    auto path = target.lexically_relative(source.parent_path()).generic_u8string();
    auto anchor = fragment(url);
    return encoded(path, false) + (anchor.empty() ? "" : "#" + encoded(anchor.substr(1), true));
}

// 失效链接只留显示文字，单独的引用定义去除私有目标，保留嵌套图片的编辑区间。
void fallback(Replacements &edits, const Reference &ref) {
    edits[{ref.begin, ref.label_begin}] = "";
    edits[{ref.label_end, ref.end}] = "";
    if (ref.first < ref.begin || ref.last > ref.end)
        edits[{ref.first, ref.last}] = "#";
}

// 使用同一个数据库快照的资源元数据和实际字节，只导出被真实节点引用的图。
std::optional<fs::path> copy_image(db::Connection &db, const LibraryInfo &info, Stage &stage,
                                   const std::string &key, Table &assets) {
    auto found = assets.find(key);
    if (found != assets.end())
        return found->second;
    std::pair<std::string, std::string> image;
    try {
        image = detail::export_asset(db, info, key);
    } catch (const LibraryError &error) {
        if (error.code() == Code::invalid_input || error.code() == Code::not_found ||
            error.code() == Code::integrity_failed || error.message_key() == "asset.unavailable")
            return {};
        throw;
    }
    auto path = fs::path("assets") / image.first;
    stage.write(path, image.second);
    assets.emplace(key, path);
    return path;
}

// 不解析代码文字中的协议。链接移出范围和目标不存在分别报告。
void render(db::Connection &db, const LibraryInfo &info, const ExportEntry &entry,
            const Table &documents, Table &assets, Stage &stage, TransferReport &report) {
    auto row = db.prepare(
        "SELECT body_md FROM documents WHERE uuid=? AND revision=? AND deleted_at IS NULL");
    row.bind_text(1, entry.uuid);
    row.bind_int64(2, entry.revision);
    if (!row.step())
        throw LibraryError(Code::revision_conflict, "export.stale");
    auto text = *row.column_text(0);
    Replacements edits;
    constexpr std::string_view asset = "shelf-asset://", doc = "shelf://document/";
    for (const auto &ref : references(text)) {
        std::optional<fs::path> target;
        std::string reason;
        if (ref.image) {
            if (ref.url.rfind(asset, 0) == 0)
                target = copy_image(db, info, stage, ref.url.substr(asset.size()), assets);
            else if (!internal(ref.url))
                continue;
            if (!target)
                reason = "image.missing";
        } else {
            if (ref.url.rfind("shelf:", 0) != 0)
                continue;
            if (ref.url.rfind(doc, 0) == 0) {
                auto key = ref.url.substr(doc.size(), ref.url.find('#') - doc.size());
                auto found = documents.find(key);
                if (found != documents.end())
                    target = found->second;
                else {
                    auto exists =
                        db.prepare("SELECT 1 FROM documents WHERE uuid=? AND deleted_at IS NULL");
                    exists.bind_text(1, key);
                    reason = exists.step() ? "link.outside" : "link.target_missing";
                }
            } else
                reason = "link.unsupported_format";
        }
        if (target) {
            edits[{ref.first, ref.last}] = relative_url(*target, entry.path, ref.url);
        } else {
            fallback(edits, ref);
            auto &issues = ref.image ? report.image_issues : report.link_issues;
            issues.push_back({entry.path, ref.line, ref.column, ref.raw, "omitted", reason});
        }
    }
    stage.write(entry.path, rewrite(std::move(text), edits));
    report.items.push_back({entry.path, entry.uuid, "committed", {}});
}
} // namespace

// 预览不创建目录，最终目录和所有相对路径在一次读事务内固定。
ExportPlan Export::plan(const ExportScope &scope, const fs::path &parent, CancelToken *token) try {
    if (token)
        token->check();
    auto dir = platform::resolve_directory(parent);
    outside(session_.info(), dir);
    ExportPlan result{detail::make_uuid(),
                      session_.info().library_uuid,
                      0,
                      platform::display_path(destination(dir.path)),
                      identity(dir),
                      {}};
    detail::SessionAccess::run(session_, false,
                               // 数据库连接只由本线程借用。
                               [&](db::Connection &db) { layout(db, scope, result, token); });
    return result;
} catch (const fs::filesystem_error &) {
    failed();
}

// 版本漂移要求重新预览。读快照结束后校验暂存，再竞争不可取消的最终发布权。
TransferReport Export::run(const ExportPlan &plan, CancelToken *cancel,
                           const TransferProgress &progress) try {
    CancelToken local;
    auto &token = cancel ? *cancel : local;
    token.check();
    if (plan.entries.empty() || plan.library_uuid != session_.info().library_uuid)
        invalid();
    detail::check_uuid(plan.plan_id);
    auto parent = platform::resolve_directory(plan.destination.parent_path());
    outside(session_.info(), parent);
    if (identity(parent) != plan.parent_key)
        throw LibraryError(Code::revision_conflict, "export.stale");
    auto output = parent.path / plan.destination.filename();
    if (fs::exists(output))
        failed();
    Stage stage(parent);
    Table documents, assets;
    for (const auto &entry : plan.entries)
        documents.emplace(entry.uuid, entry.path);
    TransferReport report;
    detail::SessionAccess::run(session_, false,
                               // 同一个读快照提供正文、目标状态与图片映射，逐篇释放正文。
                               [&](db::Connection &db) {
                                   detail::check_epoch(db, plan.content_epoch);
                                   for (const auto &entry : plan.entries) {
                                       token.check();
                                       render(db, session_.info(), entry, documents, assets, stage,
                                              report);
                                       if (progress)
                                           progress(report.items.size(), plan.entries.size());
                                   }
                               });
    stage.verify(plan.entries.size() + assets.size(), token);
    auto expected = CancelToken::State::running;
    if (!token.state_.compare_exchange_strong(expected, CancelToken::State::publishing)) {
        token.check();
        invalid();
    }
    stage.publish(output);
    report.committed = plan.entries.size();
    report.images = assets.size();
    return report;
} catch (const fs::filesystem_error &) {
    failed();
}
} // namespace markdownshelf
