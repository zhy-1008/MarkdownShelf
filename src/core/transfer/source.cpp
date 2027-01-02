#include "source.h"
#include "../domain/content.h"
#include "../platform/library_files_win.h"
#include "markdown.h"
#include <algorithm>
#include <climits>
#include <cstring>

namespace markdownshelf {
namespace fs = std::filesystem;
using Code = LibraryErrorCode;
namespace transfer {
namespace {
// 文件和目录都按卷及文件 ID 识别，句柄关闭前保持身份不变。
std::string identity(HANDLE handle) {
    FILE_ID_INFO id{};
    if (!GetFileInformationByHandleEx(handle, FileIdInfo, &id, sizeof(id)))
        throw LibraryError(Code::io_error, "import.identity");
    std::string bytes(reinterpret_cast<const char *>(&id.VolumeSerialNumber),
                      sizeof(id.VolumeSerialNumber));
    bytes.append(reinterpret_cast<const char *>(id.FileId.Identifier),
                 sizeof(id.FileId.Identifier));
    return detail::digest(bytes);
}

// Windows 严格转换失败时必须让用户重新选择编码，不能插入替代字符。
[[noreturn]] void bad_encoding() {
    throw LibraryError(Code::unsupported_format, "import.encoding");
}

// BOM 优先，其他字节根据整批选项交给固定代码页。
std::string decode(std::string bytes, const std::string &encoding) {
    std::wstring wide;
    if (bytes.compare(0, 3, "\xef\xbb\xbf") == 0)
        return bytes.substr(3);
    const bool big = bytes.compare(0, 2, "\xfe\xff") == 0;
    if (big || bytes.compare(0, 2, "\xff\xfe") == 0) {
        if (bytes.size() % 2)
            bad_encoding();
        wide.resize(bytes.size() / 2 - 1);
        for (std::size_t i = 0; i < wide.size(); ++i) {
            const auto a = static_cast<unsigned char>(bytes[i * 2 + 2]);
            const auto b = static_cast<unsigned char>(bytes[i * 2 + 3]);
            wide[i] = static_cast<wchar_t>(big ? a * 256 + b : b * 256 + a);
        }
    } else {
        if (encoding == "UTF-8" || bytes.empty())
            return bytes;
        const UINT page = encoding == "GB18030" ? 54936U : 950U;
        const int count = static_cast<int>(bytes.size());
        const int length =
            MultiByteToWideChar(page, MB_ERR_INVALID_CHARS, bytes.data(), count, nullptr, 0);
        if (!length)
            bad_encoding();
        wide.resize(static_cast<std::size_t>(length));
        if (!MultiByteToWideChar(page, MB_ERR_INVALID_CHARS, bytes.data(), count, wide.data(),
                                 length))
            bad_encoding();
    }
    if (wide.empty())
        return {};
    const int count = static_cast<int>(wide.size());
    const int size = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide.data(), count, nullptr,
                                         0, nullptr, nullptr);
    if (!size)
        bad_encoding();
    std::string result(static_cast<std::size_t>(size), '\0');
    if (!WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide.data(), count, result.data(), size,
                             nullptr, nullptr))
        bad_encoding();
    return result;
}

// 独占读取期间拒绝写入和替换，每一兆字节检查取消。
std::string load(ImportCandidate &item, const std::string &encoding, CancelToken *token) {
    platform::Handle file(CreateFileW(item.source_path.c_str(), GENERIC_READ, FILE_SHARE_READ,
                                      nullptr, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, nullptr));
    if (file.get() == INVALID_HANDLE_VALUE) {
        file.release();
        throw LibraryError(Code::io_error, "import.read");
    }
    const auto key = identity(file.get());
    if (!item.source_key.empty() && item.source_key != key)
        throw LibraryError(Code::revision_conflict, "import.changed");
    item.source_key = key;
    LARGE_INTEGER size{};
    if (GetFileType(file.get()) != FILE_TYPE_DISK || !GetFileSizeEx(file.get(), &size) ||
        size.QuadPart > INT_MAX)
        throw LibraryError(Code::io_error, "import.size");
    std::string bytes(static_cast<std::size_t>(size.QuadPart), '\0');
    for (std::size_t at = 0; at < bytes.size();) {
        if (token)
            token->check();
        DWORD read = 0;
        const auto chunk =
            static_cast<DWORD>(std::min<std::size_t>(bytes.size() - at, 1024 * 1024));
        if (!ReadFile(file.get(), bytes.data() + at, chunk, &read, nullptr) || !read)
            throw LibraryError(Code::io_error, "import.read");
        at += read;
    }
    auto text = decode(std::move(bytes), encoding);
    detail::normalize(text);
    const auto hash = detail::digest(text);
    if (!item.fingerprint.empty() && item.fingerprint != hash)
        throw LibraryError(Code::revision_conflict, "import.changed");
    item.fingerprint = hash;
    return text;
}

// 目录队列不递归调用自身。每个物理目录只展开一次，避免联接循环。
std::vector<ImportCandidate> enumerate(std::vector<fs::path> paths, CancelToken *token,
                                       const TransferProgress &progress) {
    std::set<std::string> seen;
    std::vector<ImportCandidate> result;
    while (!paths.empty()) {
        if (token)
            token->check();
        auto path = std::move(paths.back());
        paths.pop_back();
        std::error_code ec;
        auto absolute = fs::absolute(path, ec);
        if (!ec)
            path = absolute.lexically_normal();
        ImportCandidate item;
        item.source_path = path;
        item.candidate_id = detail::make_uuid();
        try {
            if (fs::is_directory(path, ec)) {
                auto dir = platform::resolve_directory(path);
                if (!seen.insert(identity(dir.handle.get())).second)
                    continue;
                // 目录别名的枚举顺序不应改变默认标题或相对链接的来源位置。
                path = platform::display_path(dir.path);
                for (fs::directory_iterator it(path, ec), end; !ec && it != end; it.increment(ec)) {
                    if (token)
                        token->check();
                    if (supported(it->path()) || it->is_directory(ec))
                        paths.push_back(it->path());
                    if (ec)
                        break;
                }
                if (!ec)
                    continue;
                item.error = "import.read";
            } else if (!supported(path)) {
                continue;
            } else
                item.default_title = path.stem().u8string();
        } catch (const LibraryError &error) {
            if (error.code() == Code::cancelled)
                throw;
            item.error = "import.read";
        }
        result.push_back(std::move(item));
        if (progress && result.size() % 128 == 0)
            progress(result.size(), 0);
    }
    std::sort(result.begin(), result.end(),
              // 固定顺序使同批首篇及默认动作可复现。
              [](const auto &a, const auto &b) { return a.source_path < b.source_path; });
    return result;
}

// 先走两个 SHA-256 索引，再核对原文。重写后只有仍然有效的指纹能使用原始字节。
void compare(db::Connection &db, ImportCandidate &item, const std::string &text, bool originals) {
    auto matches = db.prepare(
        "SELECT id,uuid,title,revision,body_md,import_fingerprint FROM documents "
        "WHERE deleted_at IS NULL AND (body_sha256=? OR import_fingerprint=?) ORDER BY id");
    matches.bind_text(1, item.fingerprint);
    matches.bind_text(2, item.fingerprint);
    while (matches.step()) {
        if (matches.column_text(4) != text) {
            if (!originals || matches.column_text(5) != item.fingerprint)
                continue;
            auto original = db.prepare("SELECT source_md FROM import_sources WHERE document_id=?");
            original.bind_int64(1, *matches.column_int64(0));
            if (!original.step() || original.column_text(0) != text)
                continue;
        }
        item.matches.push_back(
            {*matches.column_text(1), *matches.column_text(2), *matches.column_int64(3)});
    }
}
} // namespace

// 规范分隔符与大小写后比较，不把用户修改的标题当成路径。
std::string path_key(const fs::path &path) {
    return detail::name_key(path.lexically_normal().generic_u8string());
}

// 目录扫描和链接分类共用扩展名集合。
bool supported(const fs::path &path) {
    const auto ext = detail::name_key(path.extension().u8string());
    return ext == ".md" || ext == ".markdown" || ext == ".txt";
}

// 重读时只复制必要的身份和摘要，避免复制长匹配表。
std::string read_source(const ImportCandidate &item, const std::string &encoding,
                        CancelToken *token) {
    ImportCandidate check;
    check.source_path = item.source_path;
    check.source_key = item.source_key;
    check.fingerprint = item.fingerprint;
    return load(check, encoding, token);
}
} // namespace transfer

// 更新默认保留旧题，显式空标题必须经过同一校验并失败。
std::string Import::title(const ImportCandidate &item,
                          const std::optional<std::string> &override_title,
                          const ImportMatch *target) {
    return detail::display_name(
        override_title.value_or(target ? target->title : item.default_title));
}

// 预览只保留匹配对象和首篇下标，重复哈希按需重读首篇，避免整库正文常驻。
ImportPlan Import::plan(const std::vector<fs::path> &sources, const ImportOptions &options,
                        CancelToken *token, const TransferProgress &progress) {
    if (sources.empty() || (options.encoding != "UTF-8" && options.encoding != "GB18030" &&
                            options.encoding != "Big5"))
        throw LibraryError(Code::invalid_input, "import.options");
    ImportPlan plan{detail::make_uuid(), session_.info().library_uuid, options.encoding, {}, 0, {}};
    std::set<fs::path> images;
    auto rows = transfer::enumerate(sources, token, progress);
    std::map<std::string, std::size_t> identities;
    std::map<std::string, std::vector<std::size_t>> hashes;
    detail::SessionAccess::run(
        session_, false,
        // 查重读取同一库快照，不需要创建任何业务表。
        [&](db::Connection &db) {
            const bool originals =
                db.prepare(
                      "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='import_sources'")
                    .step();
            std::size_t done = 0;
            for (auto &item : rows) {
                if (token)
                    token->check();
                if (progress)
                    progress(done++, rows.size());
                if (item.error.empty()) {
                    try {
                        auto text = transfer::load(item, options.encoding, token);
                        auto [it, unique] = identities.emplace(item.source_key, plan.items.size());
                        if (!unique) {
                            plan.items[it->second].aliases.push_back(item.source_path);
                            continue;
                        }
                        auto &prior = hashes[item.fingerprint];
                        for (auto index : prior) {
                            const auto &first = plan.items[index];
                            if (transfer::read_source(first, options.encoding, token) == text) {
                                item.duplicate_of = first.source_path;
                                break;
                            }
                        }
                        if (!item.duplicate_of)
                            prior.push_back(plan.items.size());
                        transfer::compare(db, item, text, originals);
                        item.references = transfer::references(text);
                        for (const auto &ref : item.references) {
                            if (ref.image) {
                                if (auto file = transfer::local_path(item.source_path, ref.url))
                                    images.insert(*file);
                            } else if (transfer::internal(ref.url))
                                ++plan.links;
                        }
                    } catch (const LibraryError &error) {
                        if (error.code() == Code::cancelled)
                            throw;
                        if (!item.source_key.empty()) {
                            const auto [prior, unique] =
                                identities.emplace(item.source_key, plan.items.size());
                            if (!unique && prior->second != plan.items.size())
                                continue;
                        }
                        item.error = error.message_key();
                    }
                }
                auto title = options.title_overrides_by_source_key.find(item.source_key);
                if (title != options.title_overrides_by_source_key.end())
                    item.title_override = title->second;
                plan.items.push_back(std::move(item));
            }
        });
    if (progress)
        progress(rows.size(), rows.size());
    if (token)
        token->check();
    plan.images.assign(images.begin(), images.end());
    return plan;
}
} // namespace markdownshelf
