#pragma once

#include "markdownshelf/documents.h"
#include <atomic>
#include <map>

namespace markdownshelf {

// 任务独占一个令牌，任意线程可请求取消。调用返回前由调用方保持存活。
class CancelToken {
  public:
    // 发出不可撤销的取消请求，不阻塞等待工作线程。
    void cancel() noexcept {
        cancelled_.store(true);
    }
    // 在安全边界读取取消标志。
    bool cancelled() const noexcept {
        return cancelled_.load();
    }
    // 工作线程在可中断位置抛出结构化取消异常。
    void check() const;

  private:
    // 只保存这一次任务的中止意图。
    std::atomic<bool> cancelled_{false};
};

// 搜索条件均为自有值。查询不借用 Python 对象或界面状态。
struct SearchQuery {
    // 空白输入只执行关系过滤。
    std::string text;
    // all、category 或 uncategorized。
    std::string scope = "all";
    // 仅 category 范围提供子树根 UUID。
    std::optional<std::string> category_uuid = std::nullopt;
    // 要求全部具备，重复 UUID 自动去重。
    std::vector<std::string> tag_uuids{};
    // 省略时关键词用相关度，空查询用库默认。
    std::optional<SortSpec> sort = std::nullopt;
    // 每页最多 200 行。
    int page_size = 50;
    // 上次同条件查询的末行位置。
    std::optional<PageCursor> cursor = std::nullopt;
};

// 一次命中的原始字段半开区间，不持有文档资源。
struct MatchRange {
    // 原字段首字节的零基位置。
    int start;
    // 最后一个字符之后的字节位置。
    int end;
    // 仅正文区分 body_text、inline_code 和 code_block。
    std::optional<std::string> source;
    // 偏移量度量单位，与 JS 的 UTF-16 区分。
    std::string unit = "utf8_bytes";
};

// 搜索首屏所需的自有数据，正文区间相对于同快照原始 Markdown。
struct SearchHit : DocumentSummary {
    // 祖先至直接分类的完整显示路径。
    std::string category_path;
    // 按名称键拼接的标签显示文本。
    std::string tag_names;
    // 空查询为空，非空时保留完整双精度得分。
    std::optional<double> relevance_score;
    // 以四列名分组的原文高亮范围。
    std::map<std::string, std::vector<MatchRange>> matches;
};

// 可跨线程传递的查询快照，独立于库会话。
struct SearchPage {
    // 已排序的当前页。
    std::vector<SearchHit> items;
    // 末页为空。
    std::optional<PageCursor> cursor;
    // 读取活动槽时的内容版本。
    std::int64_t content_epoch;
};

// 借用会话，调用者须保证会话对象存活。每次查询在调用线程取得独立只读连接。
class Search {
  public:
    // 保存借用引用，不跨线程共享语句。
    explicit Search(LibrarySession &session) : session_(session) {}
    // 仅允许无活动索引且没有文档的空库建立初始槽，其他状态拒绝。
    void initialize_empty();
    // 查询同一快照。取消、失效筛选或游标、没有兼容索引均抛出库错误。
    SearchPage query(SearchQuery query, const CancelToken *cancel_token = nullptr);

  private:
    // 会话控制租约和串行写入，关闭后调用失败。
    LibrarySession &session_;
};

} // namespace markdownshelf
