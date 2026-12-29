#pragma once
#include "markdownshelf/search.h"
#include "markdownshelf/sqlite.h"

namespace markdownshelf::search {
// 分词器、词典、分隔符和投影规则共用的持久版本。
constexpr int version = 1;
// 注册固定版本分词器，每条库连接只调用一次。
void register_tokenizer(db::Connection &db);
// 验证固定槽名后返回可拼接的完整表名。
std::string table_name(const std::string &slot);
// 创建指定空槽，已存在时失败。
void create_slot(db::Connection &db, const std::string &slot);
// 供增量维护、全量构建和无关键词浏览共用，要求外层文档别名为 d。
std::string metadata_sql(bool boundaries);
// 按文档 ID 清除旧行并用当前活跃文档的四列值重写。
void project(db::Connection &db, const std::string &slot, const std::vector<std::int64_t> &ids,
             bool boundaries);
} // namespace markdownshelf::search
