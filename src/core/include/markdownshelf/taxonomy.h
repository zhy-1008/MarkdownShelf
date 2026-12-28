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

  private:
    // 由上层管理生命期，同库操作在核心内串行。
    LibrarySession &session_;
};

// 库级及分类级排序设置的同步服务，借用会话至最后一次调用结束。
class LibrarySettings {
  public:
    // 只绑定指定库，不共享其他库配置。
    explicit LibrarySettings(LibrarySession &session) : session_(session) {}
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
