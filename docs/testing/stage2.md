# 阶段二核心业务验证进度

2026-12-29 已完成 P2.1 至 P2.11。表中为每个功能提交时单套配置的通过数，Debug 和 Release 各执行一遍，最终均无失败和跳过。P2.1 的 pytest 范围为 tests/python，之后包含 tests/gui。各行是当时的累计回归，不能相加作为独立用例数。

| 功能 | 产品验收范围 | CTest | pytest | 教学与证据 |
| --- | --- | ---: | ---: | --- |
| P2.1 库登记、打开、迁移路径与最近库选择 | T01 | 26 | 74 | [讲解](../development/P2.1_library_registry.md) · [验证](P2.1_library_registry.md) |
| P2.2 单库独占、同库激活与异库并行 | T01 | 27 | 97 | [讲解](../development/P2.2_library_instance.md) · [验证](P2.2_library_instance.md) |
| P2.3 文档创建、读写、revision 与列表分页 | T02、T04 | 29 | 109 | [讲解](../development/P2.3_documents.md) · [验证](P2.3_documents.md) |
| P2.4 分类树、独立排序与安全删除 | T02 | 31 | 115 | [讲解](../development/P2.4_categories.md) · [验证](P2.4_categories.md) |
| P2.5 标签定义管理 | T15 | 33 | 118 | [讲解](../development/P2.5_tags.md) · [验证](P2.5_tags.md) |
| P2.6 文档标签关联 | T15 | 35 | 120 | [讲解](../development/P2.6_document_tags.md) · [验证](P2.6_document_tags.md) |
| P2.7 标签合并 | T15 | 37 | 122 | [讲解](../development/P2.7_tag_merge.md) · [验证](P2.7_tag_merge.md) |
| P2.8 收藏 | T02 | 39 | 125 | [讲解](../development/P2.8_favorites.md) · [验证](P2.8_favorites.md) |
| P2.9 最近阅读 | T02 | 41 | 127 | [讲解](../development/P2.9_recent.md) · [验证](P2.9_recent.md) |
| P2.10 FTS5 多字段查询及事务内投影维护 | T05、T15 | 45 | 134 | [讲解](../development/P2.10_search.md) · [验证](P2.10_search.md) |
| P2.11 索引全量构建、影子重建及并发追补 | T05、T14、T17 | 48 | 142 | [讲解](../development/P2.11_rebuild.md) · [验证](P2.11_rebuild.md) |

## 本轮交付边界

- 本机 Windows 完成了跨进程竞争、真实窗口激活、物理副本冲突和搬迁测试。跨机迁移、恢复与安装环境留待对应交付单元复验。
- 新建库使用 schema 2。第一版测试库在实现保护快照和受保护升级前保留原样。旧库检测、未来版本拒绝和错误库不登记均有本机测试。
- 核心搜索、索引及万篇基线已验证。Qt 书架、搜索页的输入至实际首屏绘制归 P3。回收恢复通过事务夹具模拟，完整回收站、导入与备份归 P4，发行物复测归 P5。

完整需求映射见[验收清单](../requirements/ACCEPTANCE_CHECKLIST.md)，下一项见[当前任务](../project/CURRENT_TASK.md)。
