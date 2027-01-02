#pragma once
#include "markdownshelf/transfer.h"

namespace markdownshelf::transfer {
// 解析 Markdown 并返回真实引用及其原始区间，排除代码示例。
std::vector<Reference> references(const std::string &text);
// 排除网页、邮件、纯锚与其他外部协议。
bool internal(const std::string &url);
// 从原文档位置解析本地相对地址，拒绝远程和非法输入。
std::optional<std::filesystem::path> local_path(const std::filesystem::path &source,
                                                const std::string &url);
// 按原始区间去重并从后向前应用替换。
using Replacements = std::map<std::pair<std::size_t, std::size_t>, std::string>;
// 拒绝越界或重叠，调用方仍持有原始文本。
std::string rewrite(std::string text, const Replacements &edits);
// 返回可解析的内部链接片段，未指定时为空。
std::string fragment(const std::string &url);
} // namespace markdownshelf::transfer
