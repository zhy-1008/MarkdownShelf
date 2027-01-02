#include "markdown.h"
#include "../platform/library_files_win.h"
#include <algorithm>
#include <charconv>
#include <md4c.h>

namespace markdownshelf::transfer {
namespace fs = std::filesystem;
namespace {
// 回调在解析线程借用原文和行首表，不允许异常穿越 C 栈。
struct Reader {
    // 未经过任何改写的 UTF-8 正文。
    const std::string &text;
    // 各行的起始字节。
    std::vector<std::size_t> starts{0};
    // 按解析顺序记录的引用。
    std::vector<Reference> result;
};

// 普通块不会产生待改写节点。
int block(MD_BLOCKTYPE, void *, void *) {
    return 0;
}
// 行内节点离开时不重复记数。
int leave(MD_SPANTYPE, void *, void *) {
    return 0;
}
// 不从可见文字查找 URI，避免将示例代码当作链接。
int content(MD_TEXTTYPE, const char *, MD_SIZE, void *) {
    return 0;
}
// 直接取 MD4C 的原始目标区间与解转义后的地址，引用定义可以被多次引用。
int enter(MD_SPANTYPE type, void *detail, void *data) noexcept try {
    if (type != MD_SPAN_A && type != MD_SPAN_IMG)
        return 0;
    auto &r = *static_cast<Reader *>(data);
    const auto &a = type == MD_SPAN_IMG ? static_cast<MD_SPAN_IMG_DETAIL *>(detail)->src
                                        : static_cast<MD_SPAN_A_DETAIL *>(detail)->href;
    if (!a.size)
        return 0;
    if (a.dest_end > r.text.size() || a.dest_begin > a.dest_end || a.end > r.text.size() ||
        a.begin > a.label_begin || a.label_begin > a.label_end || a.label_end > a.end)
        return 1;
    auto line = std::upper_bound(r.starts.begin(), r.starts.end(), a.dest_begin);
    std::size_t column = 1;
    for (std::size_t pos = *(line - 1); pos < a.dest_begin; ++pos)
        if ((r.text[pos] & 0xc0) != 0x80)
            ++column;
    r.result.push_back(
        {type == MD_SPAN_IMG, a.begin, a.end, a.label_begin, a.label_end, a.dest_begin, a.dest_end,
         r.text.substr(a.dest_begin, a.dest_end - a.dest_begin), std::string(a.text, a.size),
         static_cast<std::size_t>(line - r.starts.begin()), column});
    return 0;
} catch (...) {
    return 1;
}
} // namespace

// 行号二分定位，按 Unicode 码点计算列，报告不会把中文按三个字符计算。
std::vector<Reference> references(const std::string &text) {
    Reader reader{text, {0}, {}};
    for (std::size_t i = 0; i < text.size(); ++i)
        if (text[i] == '\n')
            reader.starts.push_back(i + 1);
    MD_PARSER parser{};
    parser.flags = MD_DIALECT_GITHUB;
    parser.enter_block = parser.leave_block = block;
    parser.enter_span = enter;
    parser.leave_span = leave;
    parser.text = content;
    if (md_parse(text.data(), static_cast<MD_SIZE>(text.size()), &parser, &reader))
        throw LibraryError(LibraryErrorCode::invalid_input, "document.parse_failed");
    return std::move(reader.result);
}

// 本地链接和应用协议独立统计，不将远程 URL 算成缺失文档。
bool internal(const std::string &url) {
    return !url.empty() && url.front() != '#' && url.rfind("//", 0) != 0 &&
           (url.find(':') == url.npos || url.rfind("shelf:", 0) == 0 || url.rfind("file:", 0) == 0);
}

// 将 URL 字节解码成路径，禁止 UNC、设备命名空间与备用数据流。
std::optional<fs::path> local_path(const fs::path &source, const std::string &url) {
    std::string decoded;
    auto raw = url.substr(0, url.find_first_of("#?"));
    for (std::size_t i = 0; i < raw.size(); ++i) {
        if (raw[i] != '%')
            decoded += raw[i];
        else {
            if (i + 2 >= raw.size())
                return {};
            unsigned int byte = 0;
            const auto *start = raw.data() + i + 1;
            auto parsed = std::from_chars(start, start + 2, byte, 16);
            if (parsed.ec != std::errc{} || parsed.ptr != start + 2)
                return {};
            decoded += static_cast<char>(byte);
            i += 2;
        }
    }
    if (!platform::valid_utf8(decoded))
        return {};
    if (decoded.rfind("file:///", 0) == 0)
        decoded.erase(0, 8);
    if (decoded.empty() || decoded[0] == '/' || decoded[0] == '\\')
        return {};
    auto path = fs::u8path(decoded);
    if (path.has_root_name() && !path.is_absolute())
        return {};
    if (path.relative_path().native().find(L':') != std::wstring::npos)
        return {};
    return (source.parent_path() / path).lexically_normal();
}

// 只保留单个非空且没有控制符的片段。
std::string fragment(const std::string &url) {
    auto pos = url.find('#');
    if (pos == url.npos || pos + 1 == url.size() ||
        url.find_first_of("#\r\n\t ", pos + 1) != url.npos)
        return {};
    return url.substr(pos);
}

// 后写靠前的区间，先前的原始字节下标不受后方变长影响。
std::string rewrite(std::string text, const Replacements &edits) {
    auto limit = text.size();
    for (auto i = edits.rbegin(); i != edits.rend(); ++i) {
        auto [first, last] = i->first;
        if (last > limit || first > last)
            throw LibraryError(LibraryErrorCode::integrity_failed, "transfer.range");
        text.replace(first, last - first, i->second);
        limit = first;
    }
    return text;
}
} // namespace markdownshelf::transfer
