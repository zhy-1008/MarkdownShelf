#pragma once

#include "markdownshelf/library.h"
#include <vector>

namespace markdownshelf {

// 按值传递的书架排序，服务只接受四个字段及两种方向。
struct SortSpec {
    // 排序字段，默认最近修改。
    std::string field = "modified_at";
    // 仅接受 asc 或 desc。
    std::string direction = "desc";
};

// 分页锚点随上页返回，绑定库、查询和结果版本。
struct PageCursor {
    // 规范化后的查询标识。
    std::string query;
    // 生成该页的库内容版本。
    std::int64_t content_epoch;
    // 最后一行的内部整数位置，仅供下一次查询使用。
    std::int64_t id;
};

// 调用期间只读的分页条件，字符串及筛选集合均为自有副本。
struct ListQuery {
    // 全部、实际分类子树、未分类、收藏或最近阅读。
    std::string scope = "all";
    // 仅实际分类范围要求提供。
    std::optional<std::string> category_uuid = std::nullopt;
    // 所有标签必须同时出现，重复 UUID 合并。
    std::vector<std::string> tag_uuids = std::vector<std::string>{};
    // 显式排序优先，缺省时最近阅读按阅读时间降序，其余范围沿用最近修改降序。
    std::optional<SortSpec> sort = std::nullopt;
    // 每页行数，允许 1 到 200。
    int page_size = 50;
    // 首页省略，翻页须使用同一查询。
    std::optional<PageCursor> cursor = std::nullopt;
    // 在所选范围和标签条件上叠加仅收藏筛选，收藏范围本身已包含此条件。
    bool favorite_only = false;
    // 从范围解析缺省值，显式指定最近修改降序时也原样保留。
    SortSpec effective_sort() const {
        return sort.value_or(scope == "recent" ? SortSpec{"last_read_at", "desc"} : SortSpec{});
    }
};

// 可脱离会话使用的分类或标签引用。
struct NamedItem {
    // 稳定实体标识。
    std::string uuid;
    // 保留显示大小写的名称。
    std::string name;
};

// 卡片和列表共用的自有快照，不携带完整正文。
struct DocumentSummary {
    // 文档 UUID。
    std::string uuid;
    // 独立于正文标题的元数据。
    std::string title;
    // 直接分类，未分类为空。
    std::optional<NamedItem> category;
    // 按名称键排列的标签。
    std::vector<NamedItem> tags;
    // 正文前 160 个纯文本码点以内的摘录。
    std::string summary;
    // 创建时刻，UTC 毫秒。
    std::int64_t created_at;
    // 最近提交时刻，UTC 毫秒。
    std::int64_t modified_at;
    // 最后阅读的 UTC 毫秒，未读为空。
    std::optional<std::int64_t> last_read_at;
    // 当前收藏状态。
    bool favorite;
};

// 读取或创建返回的文档完整快照，正文不借用语句缓冲。
struct DocumentDetail : DocumentSummary {
    // 已规范为 LF 的 UTF-8 Markdown。
    std::string body_md;
    // 正文 UTF-8 字节的 SHA-256 小写十六进制。
    std::string body_sha256;
    // 当前乐观写入版本，从 1 起。
    std::int64_t revision;
};

// 同一读事务产生的列表与下一页位置。
struct DocumentPage {
    // 按最终排序顺序返回的当前页。
    std::vector<DocumentSummary> items;
    // 仅在存在下一行时提供。
    std::optional<PageCursor> cursor;
    // 调用方拒收迟到结果的依据。
    std::int64_t content_epoch;
};

// 由编辑会话提供的保存关联值，无跨调用借用。
struct EditToken {
    // 编辑会话的规范 UUID。
    std::string edit_session_id;
    // 请求确认的非负编辑序号。
    std::int64_t edit_seq;
};

// 可跨线程传递的草稿元数据，正文按需预览，不借用连接。
struct DraftSummary {
    // 草稿对应活跃文档的规范 UUID。
    std::string uuid;
    // 当前元数据标题，允许重名。
    std::string title;
    // 用户开始本次编辑时所依据的正式版本。
    std::int64_t base_revision;
    // 恢复、预览、放弃时必须仍然匹配的会话和序号。
    EditToken edit_token;
    // 包含模式、选区和滚动的视口 JSON。
    std::string viewport;
    // 最近一次成功写入的 UTC 毫秒。
    std::int64_t updated_at;
};

// 实际打开或聚焦后提交的阅读记录，独立于编辑版本和会话生命周期。
struct ReadResult {
    // 本次激活的文档。
    std::string uuid;
    // 持久化的最近阅读时间，UTC 毫秒。
    std::int64_t last_read_at;
    // 提交后的库内容版本。
    std::int64_t content_epoch;
};

// 正文事务提交后的确认快照。
struct SaveResult {
    // 已提交文档的 UUID。
    std::string uuid;
    // 提交后的文档修订号。
    std::int64_t revision;
    // 仅确认此次提交的编辑会话和序号。
    EditToken edit_token;
    // 提交时间，UTC 毫秒。
    std::int64_t saved_at;
    // 本次是否创建历史快照。
    bool version_created;
    // 提交后的库内容版本。
    std::int64_t content_epoch;
};

// 文档关联和标签定义操作共用的值快照，不借用会话或查询结果。
struct TagMutationResult {
    // 关系实际变化的活跃文档数，每篇只计一次。
    std::int64_t active_documents;
    // 关系实际变化的回收站文档数。
    std::int64_t trashed_documents;
    // 新增关联条数，普通删除为零。
    std::int64_t added_links;
    // 移除的关联条数，预览时为预计数。
    std::int64_t removed_links;
    // 合并后保留的标签 UUID，普通删除及编辑关联时为空。
    std::optional<std::string> retained_uuid;
    // 移除的标签定义 UUID，仅编辑关联时为空。
    std::optional<std::string> removed_uuid;
    // 预览对应读快照，提交对应写入后的内容版本。
    std::int64_t content_epoch;
};

// 普通批量动作预检失败的诊断快照，独立于原异常和库会话。
struct BatchFailure {
    // 与库异常一致的稳定错误码名称。
    std::string code;
    // 用于本地化失败原因的消息键。
    std::string message_key;
    // 是否可直接重试原请求。
    bool retryable;
    // 关联本次失败诊断的操作 ID。
    std::string operation_id;
};

// 批量操作的自有结果，文档 UUID 去重后以字典序分别列出。
struct BatchResult {
    // 实际写入成功的文档，输入无效时为空。
    std::vector<std::string> changed_uuids;
    // 已是目标状态的文档，预检失败时包含整批选择。
    std::vector<std::string> unchanged_uuids;
    // 预检拒绝时给出原因，成功时为空。
    std::optional<BatchFailure> error;
    // 预检时或成功提交后的库内容版本。
    std::int64_t content_epoch;
};

// 同步文档服务借用一个会话，调用方须保持会话对象存活，关闭后拒绝操作。
class Document {
  public:
    // 绑定到指定库，不取得连接所有权。
    explicit Document(LibrarySession &session) : session_(session) {}
    // 创建同名可共存的空文档，指定的分类和标签必须全部存在。
    DocumentDetail create(std::string title, std::optional<std::string> category_uuid = {},
                          std::vector<std::string> tag_uuids = {});
    // 按 UUID 返回活跃文档，失效或已回收时抛出 NotFound。
    DocumentDetail get(std::string uuid);
    // 按标签顺序去重取活跃摘要，忽略已移除或已回收项，不读取正文。
    std::vector<DocumentSummary> summaries(std::vector<std::string> uuids);
    // 仅在实际打开或聚焦成功后调用，返回阅读时间与版本。已回收或失效抛出 NotFound。
    ReadResult mark_read(std::string uuid);
    // 按预期版本保存，冲突抛出 RevisionConflict。可选 title 仅更新元数据。
    SaveResult save(std::string uuid, std::int64_t expected_revision, std::string markdown,
                    std::string reason, EditToken edit_token, std::optional<std::string> title = {},
                    std::vector<std::string> asset_leases = {});
    // 仅接受同会话递增的草稿，已确认或旧序号返回假，其他会话冲突时抛错。
    bool put_draft(std::string uuid, std::int64_t base_revision, EditToken token,
                   std::string markdown, std::string viewport,
                   std::vector<std::string> asset_leases = {});
    // 只读列出待处理活跃草稿，按更新时间从新到旧。
    std::vector<DraftSummary> list_drafts();
    // 读取指定令牌的原文，预览过期时拒绝返回替代内容。
    std::string preview_draft(std::string uuid, EditToken token);
    // 对当前草稿执行 restore、apply、copy 或 discard，返回目标 UUID。覆盖必须提供所见版本。
    std::string resolve_draft(std::string uuid, EditToken token, std::string action,
                              std::int64_t expected_revision);
    // 关页显式放弃一组同源草稿，出现较新或异源内容时整批回滚。
    void discard_drafts(std::vector<std::pair<std::string, EditToken>> items);
    // 采用字段值与整数 ID 进行稳定翻页，过期或跨查询游标无效。
    DocumentPage list(ListQuery query = {});
    // 按互斥的增删集合编辑活跃文档，返回实际变化。失效选择或非法输入整批拒绝。
    TagMutationResult change_tags(std::vector<std::string> document_uuids,
                                  std::vector<std::string> add_tag_uuids = {},
                                  std::vector<std::string> remove_tag_uuids = {},
                                  std::optional<std::int64_t> expected_epoch = {});
    // favorite 传布尔值，move 传目标分类（空为未分类）。版本失效返回未改清单，写失败抛错。
    BatchResult mutate_batch(std::vector<std::string> uuids, std::string action,
                             std::optional<bool> value = {},
                             std::optional<std::int64_t> expected_epoch = {},
                             std::optional<std::string> category_uuid = {});

  private:
    // 借用所属会话，禁止绕过会话守护直接访问库文件。
    LibrarySession &session_;
};

} // namespace markdownshelf
