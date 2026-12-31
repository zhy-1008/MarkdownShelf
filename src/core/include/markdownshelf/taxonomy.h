#pragma once

#include "markdownshelf/documents.h"

namespace markdownshelf {

// 分类节点的值快照，按父 UUID 和同级序号还原树。
struct CategorySummary {
    // 不随改名或移动变化的分类标识。
    std::string uuid;
    // 保留大小写的显示名。
    std::string name;
    // 根节点为空，其余指向直接父节点。
    std::optional<std::string> parent_uuid;
    // 从零开始的同级连续序号。
    std::int64_t position;
};

// 预览或删除结果，不依赖已删除分类的生命周期。
struct CategoryDeleteResult {
    // 目标分类 UUID。
    std::string uuid;
    // 将归入未分类的文档数，含回收站。
    std::int64_t direct_documents;
    // 提升一级的直接子节点数。
    std::int64_t promoted_children;
    // 路径或归属发生变化的整棵子树文档总数。
    std::int64_t affected_documents;
    // 提升后与目标层同名的直接子分类显示名。
    std::vector<std::string> conflicts;
    // 预览时或实际提交后的结果版本。
    std::int64_t content_epoch;
};

// 独立于数据库连接的标签管理行，包含空标签。
struct TagSummary {
    // 标签的稳定标识。
    std::string uuid;
    // 用户选择的显示大小写。
    std::string name;
    // 关联的活跃文档数，排除回收站。
    std::int64_t active_documents;
};

// 按规范名称键升序读取的分页参数。
struct TagListQuery {
    // 每页 1 到 200 项。
    int page_size = 50;
    // 首页省略，后续使用同一版本的游标。
    std::optional<PageCursor> cursor = std::nullopt;
};

// 同一事务读取的标签数据和翻页状态。
struct TagPage {
    // 当前页的标签及活跃计数。
    std::vector<TagSummary> items;
    // 末页为空，否则供下一页使用。
    std::optional<PageCursor> cursor;
    // 当前读快照版本。
    std::int64_t content_epoch;
};

// 分类与标签的同步服务，借用调用方保持存活的会话，关闭后不可再用。
class Taxonomy {
  public:
    // 构造只保存会话引用，不持有独立连接。
    explicit Taxonomy(LibrarySession &session) : session_(session) {}
    // 读取全部节点，父节点优先，同级按 position 返回。
    std::vector<CategorySummary> list_categories();
    // 在父节点末尾插入，省略父标识表示顶级，拒绝同级重名。
    CategorySummary create_category(std::string name, std::optional<std::string> parent_uuid = {});
    // 按 UUID 改名并刷新后代路径，目标须仍存在。
    CategorySummary rename_category(std::string uuid, std::string new_name);
    // 将节点移到目标层的最终零基位置，拒绝越界、环路及重名。
    void move_category(std::string uuid, std::optional<std::string> parent_uuid,
                       std::int64_t position);
    // 只读计算受影响数量与冲突名称，不预留写入权。
    CategoryDeleteResult preview_delete_category(std::string uuid);
    // 写事务内重新预检，只删除目标节点，冲突或任何写失败时整笔回滚。
    CategoryDeleteResult delete_category(std::string uuid);
    // 按唯一名称键分页读取所有标签，跨库和过期游标无效。
    TagPage list_tags(TagListQuery query = {});
    // 去除首尾空白后保留显示形式，规范键与现有标签冲突时拒绝创建。
    TagSummary create_tag(std::string name);
    // 更新同一 UUID 的显示名和规范键，其他标签已占用该键时失败。
    TagSummary rename_tag(std::string uuid, std::string new_name);
    // 只读预览待移除的关系数，不改变结果版本。
    TagMutationResult preview_delete_tag(std::string uuid);
    // 删除定义和全部关联，保留文档与其他标签。传入预览版本时拒绝已变化的范围。
    TagMutationResult delete_tag(std::string uuid, std::optional<std::int64_t> expected_epoch = {});
    // 只读预览不同现存标签的合并，返回来源文档数、预计增删条数及当前版本。
    TagMutationResult preview_merge_tags(std::string source_uuid, std::string target_uuid);
    // 将全部来源关联并入目标，保留目标身份。可校验预览版本，失效或写失败时整体回滚。
    TagMutationResult merge_tags(std::string source_uuid, std::string target_uuid,
                                 std::optional<std::int64_t> expected_epoch = {});

  private:
    // 由上层管理生命期，同库操作在核心内串行。
    LibrarySession &session_;
};

// 库级及分类级排序设置的同步服务，借用会话至最后一次调用结束。
class LibrarySettings {
  public:
    // 只绑定指定库，不共享其他库配置。
    explicit LibrarySettings(LibrarySession &session) : session_(session) {}
    // 读取本库上次书架的版本化 JSON，首次访问返回空对象。
    std::string get_shelf_state();
    // 仅更改书架视图偏好，拒绝未知版本及过大载荷，不失效文档游标。
    void set_shelf_state(std::string state);
    // 读取独立于书架偏好的工作区布局，首次打开返回空对象，拒绝未知版本。
    std::string get_workspace_state();
    // 以一个写事务发布工作区元数据，不改变正文、搜索版本和阅读时间。
    void set_workspace_state(std::string state);
    // 实际分类返回独立配置或继承值，省略 UUID 返回库默认。
    SortSpec get_shelf_sort(std::optional<std::string> category_uuid = {});
    // 只更改仍存在的分类，非法枚举失败，返回持久化后的排序。
    SortSpec set_category_sort(std::string category_uuid, SortSpec sort);
    // 设置库默认，不改动独立配置。
    SortSpec set_default_sort(SortSpec sort);

  private:
    // 借用已核实身份的库会话。
    LibrarySession &session_;
};

} // namespace markdownshelf
