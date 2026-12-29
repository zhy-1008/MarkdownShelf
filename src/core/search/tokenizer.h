#pragma once
#include "index.h"

namespace markdownshelf::search {
// 当前词在源 UTF-8 字段中的位置，扫描器只在本线程复用此值。
struct Token {
    // 经大小写折叠的检索键。
    std::string key;
    // 源字段内起点，单位为字节。
    int start = 0;
    // 源字段内排他终点，单位为字节。
    int end = 0;
    // 空行或投影边界划分的段号。
    int paragraph = 0;
    // 普通词可以展开前缀，技术标识符保留完整边界。
    bool prefix = false;
};

// 从 token.end 继续扫描，逐词返回，输入结束为假。无效 UTF-8 抛出异常。
bool next_token(std::string_view text, Token &token);

// 查询的一项，词序与 FTS5 短语编号一一对应。
struct Phrase {
    // 完整词或最后一个前缀的规范键。
    std::vector<std::string> words;
    // 只有单个未加引号的普通词允许前缀。
    bool prefix = false;
};

// 一个读任务持有的 MATCH 参数与增益依据，不跨连接共享。
struct Expression {
    // 只由分词结果拼接的绑定参数。
    std::string match;
    // 每项在全文任一列命中即可。
    std::vector<Phrase> phrases;
    // 区分纯空白与有输入但没有检索词。
    bool blank = true;
};

// 安全解析引号、Unicode 空白和技术词，非法输入直接拒绝。
Expression parse(std::string_view text);
// 给本次查询注册 FTS 辅助函数，表达式及输出槽须存活到最后一条 MATCH 语句结束。
void register_matches(db::Connection &db, const Expression &expression, SearchHit &output,
                      const CancelToken *cancel);
} // namespace markdownshelf::search
