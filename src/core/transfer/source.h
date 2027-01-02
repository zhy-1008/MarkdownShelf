#pragma once
#include "markdownshelf/transfer.h"

namespace markdownshelf::transfer {
// 按预览身份重开并严格解码，文件替换或指纹变化抛出冲突。
std::string read_source(const ImportCandidate &item, const std::string &encoding,
                        CancelToken *token);
// 只接受约定的三类文档扩展名，忽略大小写。
bool supported(const std::filesystem::path &path);
// 生成按 Windows 规则比较的路径键，不要求目标仍存在。
std::string path_key(const std::filesystem::path &path);
} // namespace markdownshelf::transfer
