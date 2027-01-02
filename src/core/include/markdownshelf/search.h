#pragma once

#include "markdownshelf/documents.h"
#include <atomic>
#include <functional>
#include <map>

namespace markdownshelf {

// 任务独占一个令牌，任意线程可请求取消。调用返回前由调用方保持存活。
class CancelToken {
  public:
    // 发出不可撤销的取消请求，不阻塞等待工作线程。
    bool cancel() noexcept {
        auto expected = State::running;
        return state_.compare_exchange_strong(expected, State::cancelled);
    }
    // 在安全边界读取取消标志。
    bool cancelled() const noexcept {
        return state_.load() == State::cancelled;
    }
    // 发布已接管令牌后不再接受取消，调度器应显示安全收尾。
    bool publishing() const noexcept {
        return state_.load() == State::publishing;
    }
    // 工作线程在可中断位置抛出结构化取消异常。
    void check() const;

  private:
    // 索引切换和目录发布都在最后一次校验后接管令牌。
    friend class Search;
    friend class Export;
    // 单次任务的互斥终态，避免发布与取消同时获准。
    enum class State {
        // 可以取消。
        running,
        // 停止后续批次。
        cancelled,
        // 不可撤回的发布边界。
        publishing
    };
    // 调度器与工作线程在同一原子变量上竞争。
    std::atomic<State> state_{State::running};
};

// 后台重建向调度器报告的阶段，回调均在事务外执行。
enum class IndexPhase {
    // 初始文档分页。
    scan,
    // 正在追补并发变更。
    catch_up,
    // 准备核验完整性与切换。
    verify
};

// 单次回调的自有快照，由调用线程同步交付。
struct IndexProgress {
    // 进度所属阶段。
    IndexPhase phase;
    // 当前阶段累计提交至影子槽的行数。
    std::int64_t done;
    // 首次扫描的起始行数，追补总量动态变化时为空。
    std::optional<std::int64_t> total;
};

// 仅在正式发布后返回，数值均可脱离会话使用。
struct IndexRebuildReport {
    // 发布成功的 a 或 b。
    std::string active_slot;
    // 新索引使用的分词版本。
    int index_version;
    // 切换时有效的活跃文档数。
    std::int64_t documents;
    // 重算的变更记录总数，同篇可反复出现。
    std::int64_t replayed;
    // 切换事务提交的版本。
    std::int64_t content_epoch;
    // 最后一次取得写入位置至提交完成的耗时，毫秒。
    double publish_ms;
    // 旧槽回收失败时保留，下一次重建重新清理。
    bool cleanup_pending;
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
    // 每个正文来源的首个命中窗口，值为原文字节起点与同快照 UTF-8 片段。
    std::map<std::string, std::pair<int, std::string>> excerpts;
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
    // 在后台检查活动槽、版本及未完成的重建标记。没有兼容索引时返回真。
    bool needs_rebuild();
    // 只写非活动槽，按安全批次响应取消。进度回调在工作线程执行，异常触发清理。
    IndexRebuildReport rebuild(CancelToken *cancel_token = nullptr,
                               const std::function<void(IndexProgress)> &progress_sink = {});
    // 查询同一快照。取消、失效筛选或游标、没有兼容索引均抛出库错误。
    SearchPage query(SearchQuery query, const CancelToken *cancel_token = nullptr);

  private:
    // 会话控制租约和串行写入，关闭后调用失败。
    LibrarySession &session_;
};

} // namespace markdownshelf
