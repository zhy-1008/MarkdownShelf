# MarkdownShelf 当前开发状态

## 正式规格

[MarkdownShelf_Project_Design_v4.0.md](../specification/MarkdownShelf_Project_Design_v4.0.md)，SHA-256 `1D9DF12402C2E9855F83C6154C2F072EEFF871ADBA3A306439BEE7A5AD4A004E`。

## 当前功能与阶段

阶段四已完成至 P4.3。[阶段四测试与教学进度](../testing/stage4.md)

阶段三已完成至 P3.23。[阶段三测试与教学进度](../testing/stage3.md)

阶段三所有界面遵循[天蓝书架设计稿](../uidesign/MarkdownShelf-UI-SkyBlue.pdf)，浅色第 1–45 页、深色第 46–90 页。以第 44–45、89–90 页统一颜色、文字、焦点及交互。业务边界与分期以 V4.0 为准。

阶段二已完成至 P2.11。本次免逐项批准与验收。[阶段二测试与教学进度](../testing/stage2.md)

阶段一 P1.1 至 P1.7 已结束。P1.5 至 P1.7 按用户指示逐项直接提交，无需另等交付验收。[阶段一测试与教学汇总](../testing/stage1.md)

## 需求与测试

P4.3 标准 Markdown 导出 · [讲解](../development/P4.3_export.md) · [验证](../testing/P4.3_export.md)

P4.2 导入提交、图片与内部链接转换及精确报告 · [讲解](../development/P4.2_import.md) · [验证](../testing/P4.2_import.md)

P4.1 导入扫描、标题可编辑预览和查重计划 · [讲解](../development/P4.1_import_plan.md) · [验证](../testing/P4.1_import_plan.md)

P3.23 设置页面与配置编辑 · [讲解](../development/P3.23_settings.md) · [验证](../testing/P3.23_settings.md)

P3.22 固定快捷键命令注册及编辑器路由 · [讲解](../development/P3.22_commands.md) · [验证](../testing/P3.22_commands.md)

P3.21 大文档加载与编辑保护 · [讲解](../development/P3.21_large.md) · [验证](../testing/P3.21_large.md)

P3.20 编辑状态栏 · [讲解](../development/P3.20_status.md) · [验证](../testing/P3.20_status.md)

P3.19 外链路由与离线网络边界 · [讲解](../development/P3.19_external.md) · [验证](../testing/P3.19_external.md)

P3.18 UUID 内部链接 · [讲解](../development/P3.18_links.md) · [验证](../testing/P3.18_links.md)

P3.17 本地图片与资源生命周期 · [讲解](../development/P3.17_assets.md) · [验证](../testing/P3.17_assets.md)

P3.16 文档内查找 · [讲解](../development/P3.16_find.md) · [验证](../testing/P3.16_find.md)

P3.15 文档大纲 · [讲解](../development/P3.15_outline.md) · [验证](../testing/P3.15_outline.md)

P3.14 增强代码块 · [讲解](../development/P3.14_code_blocks.md) · [验证](../testing/P3.14_code_blocks.md)

P3.13 Markdown 工具栏和基础格式命令 · [讲解](../development/P3.13_formatting.md) · [验证](../testing/P3.13_formatting.md)

P3.12 草稿持久化与崩溃恢复 · [讲解](../development/P3.12_drafts.md) · [验证](../testing/P3.12_drafts.md)

P3.11 正式保存、脏状态及关闭保护 · [讲解](../development/P3.11_saving.md) · [验证](../testing/P3.11_saving.md)

P3.10 编辑器标签页和工作区状态 · [讲解](../development/P3.10_workspace.md) · [验证](../testing/P3.10_workspace.md)

P3.9 Vditor IR 和纯源码双模式 · [讲解](../development/P3.9_modes.md) · [验证](../testing/P3.9_modes.md)

P3.8 全局搜索页面与后台请求路由 · [讲解](../development/P3.8_search.md) · [验证](../testing/P3.8_search.md)

P3.7 书架多选与批量管理命令 · [讲解](../development/P3.7_batch.md) · [验证](../testing/P3.7_batch.md)

P3.6 文档标签选择器及卡片、属性页标签导航 · [讲解](../development/P3.6_picker.md) · [验证](../testing/P3.6_picker.md)

P3.5 独立标签管理页 · [讲解](../development/P3.5_tags.md) · [验证](../testing/P3.5_tags.md)

P3.4 网格/列表书架与侧栏导航 · [讲解](../development/P3.4_shelf.md) · [验证](../testing/P3.4_shelf.md)

P3.3 欢迎页与多库窗口导航 · [讲解](../development/P3.3_welcome.md) · [验证](../testing/P3.3_welcome.md)

P3.2 Qt/Web 语言注册与简体中文资源 · [讲解](../development/P3.2_language.md) · [验证](../testing/P3.2_language.md)

P3.1 Design Tokens、ThemeManager 和基础组件 · [讲解](../development/P3.1_theme.md) · [验证](../testing/P3.1_theme.md)

[P2.11 索引全量构建、影子重建及并发追补](../development/P2.11_rebuild.md) · [测试与需求证据](../testing/P2.11_rebuild.md)

[P2.10 FTS5 多字段查询及事务内投影维护](../development/P2.10_search.md) · [测试与需求证据](../testing/P2.10_search.md)

[P2.9 最近阅读](../development/P2.9_recent.md) · [测试与需求证据](../testing/P2.9_recent.md)

[P2.8 收藏](../development/P2.8_favorites.md) · [测试与需求证据](../testing/P2.8_favorites.md)

[P2.7 标签合并](../development/P2.7_tag_merge.md) · [测试与需求证据](../testing/P2.7_tag_merge.md)

[P2.6 文档标签关联](../development/P2.6_document_tags.md) · [测试与需求证据](../testing/P2.6_document_tags.md)

[P2.5 标签定义管理](../development/P2.5_tags.md) · [测试与需求证据](../testing/P2.5_tags.md)

[P2.4 分类树、独立排序与安全删除](../development/P2.4_categories.md) · [测试与需求证据](../testing/P2.4_categories.md)

[P2.3 文档创建、读写、revision 与列表分页](../development/P2.3_documents.md) · [测试与需求证据](../testing/P2.3_documents.md)

[P2.2 单库独占、同库激活与异库并行](../development/P2.2_library_instance.md) · [测试与需求证据](../testing/P2.2_library_instance.md)

[P2.1 库登记、打开、迁移路径与最近库选择](../development/P2.1_library_registry.md) · [测试与需求证据](../testing/P2.1_library_registry.md)

[P1.7 本地 WebEngine 编辑器载入和桥接技术验证](../requirements/ACCEPTANCE_CHECKLIST.md#p17-本地-webengine-编辑器载入和桥接技术验证) · [学习文档](../development/P1.7_editor_probe.md) · [测试记录](../testing/P1.7_editor_probe.md)

[P1.6 后台任务调度与进度协议](../requirements/ACCEPTANCE_CHECKLIST.md#p16-后台任务调度与进度协议) · [学习文档](../development/P1.6_job_dispatcher.md) · [测试记录](../testing/P1.6_job_dispatcher.md)

[P1.5 PySide6 应用壳](../requirements/ACCEPTANCE_CHECKLIST.md#p15-pyside6-应用壳) · [学习文档](../development/P1.5_application_shell.md) · [测试记录](../testing/P1.5_application_shell.md)

[P1.4 需求映射](../requirements/ACCEPTANCE_CHECKLIST.md#p14-本地日志与脱敏)列出 REQ-P1.4-01 至 REQ-P1.4-06，覆盖 T12 的日志和 T18 的跨语言诊断与隐私部分。

[P1.3 需求映射](../requirements/ACCEPTANCE_CHECKLIST.md#p13-文件夹库初始化与检查)列出 REQ-P1.3-01 至 REQ-P1.3-07，关联 T01 的文件夹库部分、T11 的未来 schema 拒绝写入和 T18 的 C++/Python 契约。另见 [P1.3 学习文档](../development/P1.3_library_foundation.md)和 [P1.3 验证记录](../testing/P1.3_library_foundation.md)。

[P1.2 需求映射](../requirements/ACCEPTANCE_CHECKLIST.md#p12-c-sqlite-基础)包含 REQ-P1.2-01 至 REQ-P1.2-06 和对应测试。另见 [P1.2 学习文档](../development/P1.2_sqlite_foundation.md)、[P1.2 验证记录](../testing/P1.2_sqlite_foundation.md)和[决策记录](DECISIONS.md)。前置功能见 [P1.1 需求映射](../requirements/ACCEPTANCE_CHECKLIST.md#p11-可重复构建与最小绑定)及 [P1.1 验证记录](../testing/P1.1_build_and_abi.md)。

## P4.1 至 P4.3 实施方案

2027-01-02 用户授权逐项实现并直接提交，免本轮逐项批准和验收。共用 §1.1–1.2、§2.1–2.4、§3.1–3.4、§4.1–4.4、§9.1–9.3、§10.1、§10.5、§12。复用 P1.6 后台队列、P2 文档与索引、P3 书架和资源服务。清单明细原至 P3.23，以下各补录 01–04。按 README 严格构建暂存，运行双配置 CTest、pytest 和 Node 回归，各项自审、讲解并提交。

| 功能与需求 | 章节、设计稿和文件 | 约束与验收 |
| --- | --- | --- |
| P4.1 · REQ-P4.1-01–04 | §7.1，第 18、63 页。core/transfer、bindings、app/commands、controllers、ui/pages、models | T07。只读计划，身份去重、解码、查重、重算保留各行标题，验证无写入、错误和取消。 |
| P4.2 · REQ-P4.2-01–04 | §5.3–5.4、§6.2、§7.1–7.2。core/transfer、domain、assets、bindings、jobs、controllers、ui/pages、tests/perf | T07、T14、T17。重验身份、标题、版本与资产，连通组共同提交，复查 H1、搜索、链接、缺图、回滚、取消及万篇负载。 |
| P4.3 · REQ-P4.3-01–04 | §5.4、§7.3，第 20、65 页。core/transfer、bindings、controllers、ui/pages | T08。实际走通单篇、多选、分类与整库预览，验证同名、可读性、相对链接及图、取消和发布失败。 |

共用天蓝书架第 44–45、89–90 页。P3.22 的 Ctrl+I 占位在 P4.1 启用。导入覆盖需要保留旧正文，本轮仅写入保护版本，历史浏览与恢复仍归 P4.4。规格未改。

## P3.21 至 P3.23 实施方案

2027-01-01 用户授权三项按既有习惯逐项直接提交。共用 §1.1–1.2、§2.1–2.4、§3.2–3.4、§9.1、§10.1、§10.4、§12，复用同库队列、P3.1–20 的主题、桌面及编辑会话。清单明细原至 P3.20，每项补录 01–04。按[阶段三复现命令](../testing/stage3.md#复现命令)分别测试、审查、讲解与提交，使用天蓝书架第 44–45、89–90 页双主题规范。

| 功能与需求 | 章节、设计稿与文件 | 约束和验收 |
| --- | --- | --- |
| P3.21 · REQ-P3.21-01–04 | §5.1–5.3、§6.3、§9.2–9.3，2、7、9、47、52、54 页。controllers/workspace、editor/bridge、editor/src、ui/pages、tests/perf | T14、T17。后台分段，分批跨桥，校验顺序与序号。实测 1 MB 双模式和 10 MB 保护、取消、查找、切页及保存字节。 |
| P3.22 · REQ-P3.22-01–04 | §4.1、§4.3–4.4、§5.2–5.3、§6.1、§6.3，1–3、9、45 及暗色对应页。controllers、ui/components、editor | T16。固定表按窗口、编辑控件、书架与查找分发，逐键复核输入法、焦点和单次处理。 |
| P3.23 · REQ-P3.23-01–04 | §4.1–4.3、§5.3、§11.1，30、75 页。app/config、ui/theme、ui/pages、controllers、ui/window | T12。普通五类和高级分开，按字段合并全局配置，按库写入默认排序。验证损坏、失败、并发与屏幕变化。 |

阶段边界按 §10.4–10.5。Ctrl+I 先注册并说明导入尚不可用，实际导入归 P4.1–2。历史、回收站和备份设置分别归 P4.4、P4.5、P4.7。样机的 1 MiB 消息约束须保留，不能把它当成文档上限。未修改设计规格。

## P3.16 至 P3.20 实施方案

2027-01-01 用户授权五项按既有习惯逐项直接提交。沿用 P3.9–15、P1.6 队列和 P2 核心，适用 §1.1–1.2、§2.1–2.4、§3.3–3.4、§4.1–4.3、§5.1–5.3、§9.1、§10.1、§10.4、§12。按[阶段三命令](../testing/stage3.md#复现命令)分别回归、审查、讲解并提交。清单原至 P3.15，每项补录 01–04。采用天蓝书架第 44–45、89–90 页的双主题与焦点规范。

| 功能与需求 | 章节、设计稿与文件 | 约束和验收 |
| --- | --- | --- |
| P3.16 · REQ-P3.16-01–04 | §6.3，第 9、54 页。editor/src/find、editor/bridge、ui/components、workspace | T03、T05。Qt 面板只查活动缓冲，验证跨节点、代码、全词、大小写、独有计数、定位、切模式和迟到拒收。 |
| P3.17 · REQ-P3.17-01–04 | §3.1、§5.4、§6.2、§8.1、§9.3，第 2、47 页。core/assets、domain、bindings、controllers、editor | T06。三种入口与格式校验，按库保护共享文件，正文和草稿事务维护引用。验证失败重试、取消、重启和 GC。 |
| P3.18 · REQ-P3.18-01–04 | §5.4，第 2、7、47、52 页。editor、controllers/workspace、ui/components | T03。按标题选 UUID，手输、失效、复用、最近跳转来源、关闭取消和回退。 |
| P3.19 · REQ-P3.19-01–04 | §2.4、§5.2、§5.4，第 2、7、47、52 页。editor、controllers、ui/components | T03、T18。外链插入及编辑，只由主动操作交给系统浏览器，拒绝其他协议与远程加载。 |
| P3.20 · REQ-P3.20-01–04 | §5.1、§5.3，第 2、7、14–15、47、52、59–60 页。workspace、saving、editor、ui/pages | T04。状态对应正式 ACK，核对未保存统计、模式、后台页、旧确认和重试。 |

P3.16 编码前实测 Vditor 4.0.1。未保存的「📚 [SQLite 官方文档](https://sqlite.org) 中文**样式**」及行内和 cpp 块中各一次 allocator，源码实选 UTF-16 区间 [4,15)、[17,35)、[37,39)、[41,43)、[48,57)、[64,67)、[68,80) 均回读正确。切回 IR 后序号仍为 1 且脏，Range 实测链接文字宽 114、中文与粗体分属两节点、行内和块代码宽 67、92 像素。语言标记宽 0，隐藏网址仍约 9 像素。原型无 find 方法。故用真实节点角色排除语法，按共同片段回投 IR Range 和源码镜像，网址与语言仅源码计数。

未发现产品范围冲突。资源保护覆盖已有三类表和作业，历史业务、快照固定及整包校验仍按 P4.4、P4.6 分期。规格原样保留。

## P3.11 至 P3.15 实施方案

2026-12-31 用户授权五项逐项直接提交。前置为 P3.9 双模式、P3.10 页签、P2.3 文档事务和 P1.6 写队列。共用 §1.1–1.2、§2.1–2.4、§3.3–3.4、§4.1–4.3、§5.1–5.3、§9.1、§10.1、§10.4、§12。沿用天蓝书架第 44–45、89–90 页的令牌和状态。清单明细原至 P3.10，每项补录 01–04。依次执行[阶段三复现命令](../testing/stage3.md#复现命令)及对应故障回归，C++ 改动按 README 严格构建和安装，自审、讲解并提交。

| 功能与需求 | 章节、设计稿页码与文件 | 验收和约束 |
| --- | --- | --- |
| P3.11 · REQ-P3.11-01–04 | §5.3、§6.2、§9.3，第 14–16、59–61 页。controllers/saving、workspace、editor/bridge、ui/pages/workspace | T04。刷新后同库后台写入，10 秒防抖、手动、切页合并、按序号确认、冲突保留、关闭三选项。 |
| P3.12 · REQ-P3.12-01–04 | §3.3–3.4、§5.3、§6.2，第 15–16、60–61 页。core/domain、bindings、controllers、ui/components | T04。约 3 秒保护，关闭自动保存切页优先草稿。验证真实杀进程、预览、恢复、放弃、冲突另存与原子回滚。 |
| P3.13 · REQ-P3.13-01–04 | §4.3、§5.1–5.2，第 2、7、47、52 页。editor/src、i18n、editor/resources | T03。两模式选区命令、标题、格式、列表、引用、表格、撤销重做与焦点。 |
| P3.14 · REQ-P3.14-01–04 | §2.4、§5.1–5.2，第 2、7、8、47、52、53 页。editor/src、editor/bridge、主题和本地资源 | T03。十种语言离线高亮，验证复制、编辑、行号、滚动、未知语言和特殊围栏原文。 |
| P3.15 · REQ-P3.15-01–04 | §4.1、§5.1–5.2，第 2、7–8、11–13、47、52–53、56–58 页。editor/src、editor/bridge、controllers/workspace、ui/components | T03。双模式共用源码标题，验证嵌套、去伪、跳转、随动、折叠恢复和空态。 |

未发现产品冲突。P3.10 的仅内存测试调整为关闭正式自动保存。草稿和属性沿用天蓝组件，文档内查找、图片与链接、完整状态栏、设置和历史副作用分别按 P3.16–20、P3.23 和 P4.4 分期。规格原样保留。

## P3.6 至 P3.10 实施方案

2026-12-31 用户授权五项依次直接提交。清单已有条目至 P3.5，每项同步补录。共用 §1.1–1.2、§2.1–2.4、§3.3–3.4、§4.1–4.3、§9.1、§10.1、§10.4、§12。沿用天蓝书架第 44–45、89–90 页及现有令牌。依赖 P3.1–5、P2 核心和 P1.7 桥，逐项执行 [双配置命令](../testing/stage3.md#复现命令)，核心变动按 README 严格构建、安装并检查格式。写入使用同库队列，Qt 主线程只处理交互与值结果。

| 功能与需求 | 章节、设计稿页码和文件 | 约束与验收 |
| --- | --- | --- |
| P3.6 · REQ-P3.6-01–04 | §4.4、§6.2，1、5–6、17、24–26 及暗色页。controllers/shelf、tags、models/shelf、ui/components、pages/shelf | T15。复用 change_tags 预览部分关系，验证计数、回滚、焦点隔离、UUID 合取及合并删除后按锚点返回。 |
| P3.7 · REQ-P3.7-01–04 | §4.4、§6.2，20、65。domain/documents、bindings、controllers、ui/components/documents | T02。当前结果跨页选择，以版本保护移动、标签和收藏。验证 Esc、失效、投影和整体回滚。 |
| P3.8 · REQ-P3.8-01–04 | §6.1–6.2、§9.2–9.3，3、27、48、72。controllers/search、jobs、ui/pages/search | T05。后台读快照，验证防抖、Enter、取消、来源与相关度、筛选、分页、迟到拒收、打开及清空定位。 |
| P3.9 · REQ-P3.9-01–04 | §5.1–5.3、§6.3，2、7、47、52。editor/view、bridge、src/editor/src | T03。复用本地 Vditor 与纯源码，验证新页与恢复模式、组合输入、往返保真及失败保留。 |
| P3.10 · REQ-P3.10-01–04 | §4.4、§5.1–5.3，2、7、10–15 及暗色页。controllers/workspace、ui/window、ui/pages、core/settings、bindings | T03、T04。UUID 唯一，验证切换、批量关闭、脏标记、工作区位置及跳过失效文档。 |

设计稿中的未来命令按 §10.4–10.5 分期，批量导出、回收站、正式自动保存、草稿、大纲和查找分别留给所属单元。本轮没有修改产品规格。

## P3.1 至 P3.5 实施方案

2026-12-31 用户授权依次直接提交。共用 §1.1–1.2、§2.1–2.4、§3.3–3.4、§9.1、§10.1、§10.4、§12。清单原至 P2.11，按下表补录。逐项用 Debug、Release 暂存扩展运行 CTest 和 pytest，Web 改动运行 Node 协议测试，C++ 改动按 README 严格构建与检查格式。自审后记录教学及需求证据。

| 功能与需求 | 章节、设计稿和模块 | 约束与验收 |
| --- | --- | --- |
| P3.1 · REQ-P3.1-01–04 | §3.2、§4.2、§5.2、§12，第 44、89 页。app、ui/theme、components、editor | T16。主线程发布不可变快照，跨窗口配置合并，Qt 与 Web 统一样式，验证焦点、降级、迟到回包及切换不改编辑。 |
| P3.2 · REQ-P3.2-01–03 | §2.4、§5.1–5.2，第 2、7、15 页。i18n、bootstrap、Web 资源 | T16、T18。窗口前安装语言，验证本地中文工具栏、状态、默认错误和无外发。 |
| P3.3 · REQ-P3.3-01–04 | §3.1–3.2、§11.1，第 29、74 页。app、controllers、ui/pages | T01。经登记与租约创建、打开、恢复最近库。验证同库激活、异库进程、取消和身份冲突。 |
| P3.4 · REQ-P3.4-01–06 | §4.1–4.3、§6.2、§9.2，第 1、4–5、17–19、21–23、28、42 及暗色对应页。core/settings、bindings、controllers、models、ui | T02。真实分页与分类 UUID 排序，验证双视图与自动封面、分类变更及回滚、左右栏独立恢复、收藏和阅读、旧请求失效。 |
| P3.5 · REQ-P3.5-01–04 | §4.4、§6.2，第 31、76 页。controllers、ui/pages、Taxonomy | T15。标签以 UUID 导航，验证计数、创建、改名、合并与删除双范围预览、取消和失败保留。 |

未发现业务冲突。稿中的样本数据和其他阶段操作仅作视觉参考，卡片标签、批量、搜索、正式编辑保存、设置、导入与回收站按 §10.4–10.5 分期。固定快捷键全量验收在 P3.22。

## P2.9 至 P2.11 实施方案

2026-12-29 用户授权三项依次直接提交。共用 §1.1–1.2、§2.1–2.4、§3.3–3.4、§9.1、§10.1、§10.3。按 README 严格构建 Debug 和 Release，逐项执行 CTest、安装暂存扩展、pytest、格式与差异检查、自审和讲解。清单明细原至 P2.8，随每项补录。

| 功能与需求 | 章节和模块 | 约束与验收 |
| --- | --- | --- |
| P2.9 · REQ-P2.9-01–04 | §4.1–4.2、§6.2，documents.h、domain/documents.cpp、bindings/documents.cpp | T02。明确打开或聚焦后调用 mark_read，列表及详情只读。验证最近阅读范围、排序、重开、游标失效及写入回滚。 |
| P2.10 · REQ-P2.10-01–06 | §4.1–4.2、§4.4、§5.3–5.4、§6.1–6.2、§9.3，core/search、db、domain/content.cpp、library.cpp、bindings/search.cpp | T05、T15。按连接注册离线分词，四列投影随业务事务更新。验证跨字段 AND、短语边界、过滤、相关度、来源、稳定分页、取消与回滚。 |
| P2.11 · REQ-P2.11-01–05 | §6.2、§9.2–9.3，core/search、domain/library.cpp、bindings/search.cpp、jobs、tests/perf | T05、T14、T17。首次和影子构建分批追补，验证并发、发布、失败取消与重开，Release 运行万篇基准并记录资源。 |

未发现产品需求冲突。复用 schema 2，分词规则随索引独立版本化。Qt 书架、搜索页及完整回收站分别归 P3.4、P3.8 和 P4.5，本轮验证核心及后台协议。

## P2.6 至 P2.8 实施方案

2026-12-28 用户授权这三项依次直接提交，免逐项批准和等待验收。沿用 §1.1–1.2、§2.1–2.4、§9.1、§10.1、§10.3。复用 schema 2 和会话写事务，值参数跨绑定后释放 GIL。每项按 README 严格构建 Debug、Release，暂存后运行 CTest、pytest、格式检查和差异检查，独立审查、讲解和提交。验收清单原有明细至 P2.5，本轮逐项补齐。

| 功能与需求 | 依据与模块 | 核心约束、验收与交付边界 |
| --- | --- | --- |
| P2.6 · REQ-P2.6-01–04 | §3.3–3.4、§4.1、§4.4、§6.1–6.2，documents.h、domain/document_tags.cpp、bindings/documents.cpp | T15。单篇与批量共用 change_tags，只改活跃文档的指定关系。验证去重、实际计数、AND 筛选、投影与回滚。回收站仅随定义操作维护。 |
| P2.7 · REQ-P2.7-01–04 | §3.3–3.4、§4.4、§6.2，taxonomy.h、domain/tags.cpp、bindings/taxonomy.cpp | T15。预览后在写事务重新验证，覆盖回收站，保留目标 UUID 与名称。区分实际变更数与两端投影并集，验证重叠、失效和回滚。 |
| P2.8 · REQ-P2.8-01–04 | §3.3–3.4、§4.1–4.2、§6.2，documents.h、domain/documents.cpp、bindings/documents.cpp | T02。收藏筛选与标签、分类组合，显式批量设置或取消。验证重开、失效选择、回滚和未更改清单。收藏不改变正文版本或分词内容。 |

本轮无产品需求冲突。已有 FTS 槽与追补用真实 SQLite 夹具验证，正式搜索、重建及 Qt 交互仍按 P2.10–11、P3.4–7 交付。

## P2.1 至 P2.5 实施方案

2026-12-28 用户授权本轮五项依次直接提交。每项独立测试、自审、讲解与提交，适用 §1.1–1.2、§2.1–2.4、§9.1、§10.1、§10.3。按 README 在 Debug、Release 暂存扩展运行对应 pytest 和 CTest，修改 C++ 时严格构建并检查格式。需求编号按功能各列 01 至 04，详见验收清单。

| 功能与需求 | 依据与模块 | 核心约束、验收与交付边界 |
| --- | --- | --- |
| P2.1 · REQ-P2.1-01–04 | §3.1–3.2、§4.2、§11.1，Python app/registry.py、P1.3 会话 | T01。原子合并、按最近成功打开排序、搬迁重定位、同 UUID 副本冲突、错误和失败不登记。欢迎页归 P3.3。 |
| P2.2 · REQ-P2.2-01–04 | §3.1–3.4，core/platform、domain/library.cpp、app/instance.py、bootstrap.py | T01。UUID 专线程互斥和路径锁，两进程激活、启动竞争、异库并行、异常释放。仅预留备份分发，实际快照归 P4。 |
| P2.3 · REQ-P2.3-01–04 | §3.3–3.4、§4.1、§5.3、§6.2、§8.3，migrations、domain、bindings | T02、T04。建立文档与所需关系表，事务校验 revision，验证 LF、摘要、排序分页与失效。旧库保护升级归 P4.9，禁止直接就地改写。 |
| P2.4 · REQ-P2.4-01–04 | §3.3–3.4、§4.1–4.2、§5.4、§6.2，domain/categories、bindings | T02。防环重排、删除提升、保文档和链接、按 UUID 存取排序及故障回滚。已有活动投影与 epoch 同事务，搜索及重建归 P2.10–11。 |
| P2.5 · REQ-P2.5-01–04 | §3.3–3.4、§4.4、§6.2，domain/tags、bindings | T15。NFC 与大小写折叠、管理分页、活跃和回收站引用、故障回滚。独立关联编辑和合并归 P2.6–7。 |

## P1.5 至 P1.7 实施方案 v1（已批准）

2026-12-27 用户已批准以下三项方案。用户已免除逐项交付验收。每项沿用独立实现、测试、自审、Deep 讲解、文档和本地提交。实际结果按功能记录。

| 功能与拟新增编号 | 范围、接口与前置 | 验证和边界 |
| --- | --- | --- |
| P1.5，REQ-P1.5-01 至 04 | §2.1–2.4、§9.1、§10.2、§12。锁定 PySide6 和 pytest-qt，复用现有扩展与日志，在 `src/python/markdownshelf/` 提供主线程持有的简体中文窗口和模块入口。 | T16、T18 的入口部分。`python -m markdownshelf` 和 `python -m pytest tests/gui` 检查启动、退出、日志异常和退出码。完整设计系统和欢迎页仍归 P3。 |
| P1.6，REQ-P1.6-01 至 05 | §3.3–3.4、§9.1–9.3、§10.2。在 `jobs/` 提供有界调度、任务票据、合并进度和取消。按库串行写，Qt 主线程呈现状态。 | T17、T18 的调度部分。用 pytest-qt 验证心跳、排队上限、取消时机、迟到结果、错误呈现和关闭清理。实际导入、备份与索引负载在所属功能复验。 |
| P1.7，REQ-P1.7-01 至 06 | §2.3–2.4、§5.1–5.2、§5.4、§6.3、§9.1、§10.2、§12。在 `src/editor/` 锁定本地 Vditor 资源和许可，接入受限的 Qt WebEngine 与 WebChannel。 | T03、T06、T18 的技术验证。JS 单测和实际 WebEngine 验证离线 IR、纯源码、中文与非 BMP 偏移、SVG/GIF、无效消息和外部请求拦截。此样机不提前实现业务持久化、正式编辑器与资产管理。 |

每项执行受影响的 CTest 和 pytest 回归，按功能更新需求清单、学习文档及验证记录。设计规格保持原样。

## P1.4 实施方案 v1

- 依据 V4.0 §2.1–2.4、§3.4、§4.2、§9.1、§10.1–10.2 和 §11.1。复用 P1.3 的库异常操作 ID 和真实绑定。核心返回结构化诊断值，Python 统一校验并写入本地 UTF-8 JSON 行，JS 入口只接收白名单诊断码和耗时。
- 在 `src/core/include/markdownshelf/library.h`、`src/core/domain/library.cpp` 和 `src/bindings/library.cpp` 提供诊断契约。在 `src/python/markdownshelf/app/` 实现日志接口、五级过滤和目录选择。安装版使用本地应用数据目录，便携版使用旁置 `profile/logs`。默认 INFO。
- 线程锁与 Windows 文件锁共同保护写入和轮转。上限按 10,000,000 字节计算，保留当前文件和五份历史。限制字段和取值，拒绝自由文本。失败返回可区分的诊断结果，不改变业务结果。
- 在 `tests/cpp/`、`tests/python/` 和 `tests/contracts/` 验证真实绑定、操作关联、隐私、容量、并发和故障恢复。执行两套严格构建、CTest、暂存导入、pytest、独立核心、格式与差异检查。交付自审、Deep 讲解、学习文档及验证记录。真实 WebChannel 和设置界面分别由 P1.7 和 P3.23 接入。§8.3 升级保护包位置的日志呈现留待 P4.9 方案核对。

## P1.3 已验收方案 v1

- **依据与前置。** V4.0 §2.1–2.4、§3.1–3.4、§6.2、§8.3、§9.1、§10.1 和 §10.2。沿用 P1.1 的 Windows x64、MSVC v143、C++17 和 pybind11，以及 P1.2 的 SQLite RAII、事务和迁移执行器。通过 §10.3 和 §10.5 核对与登记、独占协调及升级的交付边界。
- **创建与格式。** `Library.create(parent, name) -> LibraryInfo` 使用 C++ 初始化 `library.json`、`library.db` 和 `assets/`。清单为 UTF-8 JSON，固定魔数 `MarkdownShelfLibrary`，拟定 `format_version=1`、初始 schema `user_version=1` 与 `application_id=0x4D53484C`（MSHL）。清单与 DB 共用同一 UUID 和创建时刻，分别使用带毫秒及 `Z` 的 UTC 文本和 UTC epoch 毫秒。显示名存于 `library_meta`。`0001_initial.sql` 建立规格所列的单行元数据，`content_epoch` 和 `search_index_version` 初始为 0，活动 FTS 槽初始为空。业务表随所属功能增加迁移。清单拟用现有 SQLite 的 JSON 函数在隔离内存连接中解析和生成，校验 UTF-8、字段类型与重复必填键，复用已锁定的构建依赖。
- **路径与发布。** 在实际父目录下创建同卷唯一暂存目录，完成数据库迁移和结构复查，关闭文件和 SQLite 句柄后整体发布。校验 Windows 名称和权限，使用最终句柄路径和物理身份复核父目录、库根与受管条目，覆盖中文、空格、长路径及联接/符号链接的处理。目标非空则报错。已有目标经复核为空后按原身份暂移，再以禁止覆盖的重命名发布。遇到占用或竞争时还原原目录，若原路径已被占据则保留原目录并报告位置。仅递归清理归属可核实的本次暂存目录，原空目录成功后的回收仍使用仅空目录可删除的操作。
- **检查。** `Library.inspect(root) -> LibraryInspection` 只读核验根目录、清单、SQLite `application_id`、`user_version`、单行元数据、UUID、创建时刻和 `assets/`。数据库、清单和资源内容在检查期间保持原样。SQLite 在 WAL 模式下可能处理 `-wal`/`-shm` 辅助文件，验证记录单列其行为。将元信息检查与 `quick_check(1)` 在空库和可重建的合成库上分别计时，计划用前者做 `inspect`，用后者做 `open` 启用写入前的额外检查，并记录测量结果。较新 schema 返回 `SchemaTooNew`，格式不支持、损坏、占用和权限分别提供可定位的错误。
- **开库、锁与线程。** `Library.open(root, lock) -> LibrarySession` 接受由核心取得的真实 `LibraryLease`。拟提供 `LibraryLease.acquire(root)`，使用库父目录的稳定文件句柄取得最小同路径独占，绑定库 UUID 和物理目录身份。开库时消费租约并复核身份、格式、结构及可写性，之后启用 WAL 与 `synchronous=FULL`。会话持有连接和租约，`close()` 幂等，先释放连接再释放租约。阻塞的纯 C++ 调用释放 GIL，连接按线程归属使用且同一会话不并发访问。P2.1 负责登记和迁移路径，P2.2 负责完整的按 UUID 协调、稳定路径锁的应用层接入、IPC 与同库激活，P4.9 负责保护快照和自动升级。P1.3 的真实租约为后续复用的最小实现。
- **接口和文件。** 新增 `src/core/include/markdownshelf/library.h`、`src/core/domain/` 和 `src/core/platform/` 的库服务与 Windows 路径、发布和锁实现、`src/core/migrations/0001_initial.sql`。接入 `CMakeLists.txt` 和 `src/bindings/`，构建时将初始 SQL 嵌入核心，暂存扩展可独立运行。C++ 持有 I/O 权限，Python 路径使用 `pathlib.Path`。值类型返回规范化根路径、UUID、显示名、创建时刻及格式和 schema 版本等信息。结构化错误包含 `code`、消息键、可重试性和操作 ID。为 `tests/cpp/`、`tests/python/` 和 `tests/contracts/` 增加库集成用例及版本化样例。
- **验收与命令。** 按需求清单验证三项产物一致和重新打开、复制后身份保持、权限拒绝及格式错误、未来 schema 原样保留、非空及并发目标保护、发布失败回滚和租约释放。用 `MARKDOWNSHELF_STRICT=ON` 和现有本地依赖缓存构建 Debug、Release，分别运行 `cmake --preset win-x64-debug` 或 `win-x64-release`、相应的 `cmake --build --preset` 和 `ctest --preset`，再用 `cmake --install` 分别暂存，使用对应暂存路径导入真实 `.pyd` 并运行 `python -m pytest tests/python`。再以 `MARKDOWNSHELF_BUILD_BINDINGS=OFF` 复验独立核心并执行 `clang-format --dry-run --Werror`。记录命令、工具链、结果和需求证据到 `docs/testing/P1.3_library_foundation.md`，交付代码审查、Deep 源码讲解及 `docs/development/P1.3_library_foundation.md`。

## P1.2 已验收方案 v1

- 依赖与构建。拟采用 [SQLite 3.54.1 官方 amalgamation](https://www.sqlite.org/download.html)，核对上游 SHA3-256，并在 `CMakeLists.txt` 锁定归档 SHA-256。使用现有 C++ 依赖缓存路径，按 C 编译 `sqlite3.c`，显式启用 FTS5 并静态编入核心。
- 连接与事务。在 `src/core/db/` 和 `src/core/include/markdownshelf/` 提供 C++ 连接、预编译语句和事务。连接独占且由所属线程使用，语句和事务的寿命受连接约束，析构路径不抛异常。区分创建、读写和只读打开方式。启用外键与可配置的有界等待，超时默认拟定为 1,000 ms。受信任的可写文件库由调用入口在身份及版本检查后启用 WAL 和 `synchronous=FULL`。事务显式提交，未提交退出和提交失败时按 SQLite 事务状态回滚。
- 迁移。在 `src/core/migrations/` 提供版本化迁移执行入口，读取 `PRAGMA user_version` 并检查迁移序列。每一步的 SQL、数据变更和版本更新同事务提交。用测试用 schema 验证迁移，正式库初始化归 P1.3，保护快照和库目录发布归 P4.9。
- FTS5。提供逐连接注册入口，用具备版本名的测试 tokenizer 验证 CREATE、INSERT、绑定 MATCH 及重开后注册。正式中文和技术词规则以及业务索引归后续搜索功能。
- 验证与交付。在 `tests/cpp/` 添加 GoogleTest 用例，复用现有 CTest、严格编译及 Python ABI 测试。运行 Debug、Release、独立核心及本地缓存复验。更新 README，提交 `docs/development/P1.2_sqlite_foundation.md`、`docs/testing/P1.2_sqlite_foundation.md` 及需求证据，并在对话中交付自审和 Deep 源码讲解。

## 用户确认记录

| 确认事项 | 状态 | 用户回复定位 |
| --- | --- | --- |
| P3.21 至 P3.23 | 免逐项批准和等待验收 | 2027-01-01，用户要求沿用提交习惯直接提交，所有 UI 继续遵循天蓝书架设计稿。 |
| P3.16 至 P3.20 | 免逐项批准和等待验收 | 2027-01-01，用户要求沿用提交习惯直接提交，所有 UI 继续遵循天蓝书架设计稿。 |
| P3.11 至 P3.15 | 免逐项批准和等待验收 | 2026-12-31，用户要求继续按以往习惯直接提交，所有 UI 继续遵循天蓝书架设计稿。 |
| P3.6 至 P3.10 | 免逐项批准和等待验收 | 2026-12-31，用户要求本轮直接提交，所有 UI 继续遵循天蓝书架设计稿。 |
| P3.1 至 P3.5 | 免逐项批准和等待验收 | 2026-12-31，用户要求直接提交，第三阶段所有 UI 遵循天蓝版 PDF。 |
| P1.6 至 P1.7 本轮继续 | 用户重申直接提交 | 2026-12-27，用户回复「1.6到1.7完成，这次不需要我批准，直接提交即可」。 |
| P2.1 至 P2.5 本轮直接提交 | 免逐项批准和等待验收 | 2026-12-28，用户回复「2.1到2.5完成，这次不需要我批准，直接提交即可」。 |
| P2.6 至 P2.8 本轮直接提交 | 免逐项批准和等待验收 | 2026-12-28，用户回复「2.6到2.8完成，这次不需要我批准，直接提交即可」。 |
| P2.9 至 P2.11 本轮直接提交 | 免逐项批准和等待验收 | 2026-12-29，用户回复「2.9到2.11完成，这次不需要我批准，直接提交即可」。 |
| 管理文件初始化与 P1.1 方案 v1 | 已批准 | 2026-11-19，MarkdownShelf V1.0 启动会话，用户回复「管理文件初始化 和P1.1 实施」。 |
| P1.1 补充 clangd 工作区配置 | 用户已提出 | 2026-11-19，用户补充「同时也把clangd配置完成」。 |
| P1.1 交付验收 | 已验收 | 2026-11-19，用户回复「p1.1验收完成，接下来进行p1.2」。 |
| P1.2 方案 v1 | 已批准 | 2026-11-19，用户回复「批准 P1.2 方案 v1」。 |
| P1.2 交付验收 | 已验收 | 2026-11-19，用户回复「p1.2验收完成，接下来进行p1.3」。 |
| P1.3 实施方案 v1 | 已批准 | 2026-11-20，用户回复「批准 P1.3 方案 v1」。 |
| P1.3 交付验收 | 已验收 | 2026-12-27，用户回复「确认 P1.3 验收，继续按原流程逐项推进」。 |
| P1.4 实施方案 v1 | 已批准 | 2026-12-27，用户回复「批准 P1.4 方案 v1」。 |
| P1.5 至 P1.7 方案 v1 | 全部已批准 | 2026-12-27，用户回复「批准 P1.5 至 P1.7 全部方案，直接执行。」 |
| P1.4 交付与本轮范围 | 用户确认继续 | 2026-12-27，用户回复「继续，之后这几块内容不需要我验收，直接提交即可」。该例外仅适用于本轮至 P1.7。 |

## 已完成内容

P4.3 标准 Markdown 导出。已接通单篇、多选、分类含后代和整库。确认预览后按一致快照写出 UTF-8 正文与引用图，核验通过后才发布新目录。

P4.2 导入提交、图片与内部链接转换及精确报告。先确认一整批决策，按原路径建立依赖，按连通组原子提交。保留原文标题、缺图原引用和取消前已成功的组。

P4.1 导入扫描、标题可编辑预览和查重计划。Ctrl+I、工具栏与空书架共享后台扫描。按物理来源找回改题，按字节核对同批与库内重复。

P3.23 设置页面与配置编辑。普通五类设置与高级诊断分区。全局配置按字段合并，库排序通过写队列更新，工作区保留自己的视图。恢复窗口位置与尺寸，正式保存间隔独立于草稿保护。

P3.22 固定快捷键命令注册及编辑器路由。窗口按命令和焦点分发，输入框保留原生操作，Web 只接收三项编辑键。Ctrl+I 预留批量导入。

P3.21 大文档加载与编辑保护。大文档分段编辑，支持全文定位、按需大纲和本段预览。准备期间可取消，正式保存和草稿覆盖整篇。

P3.20 编辑状态栏。编辑器底栏显示正式保存状态、字数、字符数、行数和当前模式。点击右下角可以切换模式。统计以未保存的 Markdown 原文为准，汉字逐字计，其他连续字母和数字按词计，字符数包含空格和换行。

P3.19 外链路由与离线网络边界。使用外部链接按钮可插入网页地址，将光标移入链接再点此按钮可编辑。主动点击 HTTP 或 HTTPS 链接时由系统浏览器打开，应用内不加载网页预览。

P3.18 UUID 内部链接。点击工具栏的内部链接按钮，按标题选择目标。即时渲染中点击链接文字，源码中按住 Ctrl 点击链接。关闭目标页会优先返回最近一次跳转的来源。

P3.17 本地图片与资源生命周期。可通过工具栏选择本地图片，也可拖入或粘贴。支持 PNG、JPEG、GIF、WebP、静态安全 SVG 和 BMP。插图与草稿、正式正文共用库内资源。

P3.16 文档内查找。按 Ctrl+F 或点击放大镜在当前文档查找，Enter 和 Shift+Enter 前后跳转，Esc 关闭。隐藏的链接目标和围栏语言只在源码中计数。

P3.15 文档大纲。即时渲染和源码共用 H1–H6 标题锚点，支持跳转、滚动高亮、折叠、空态及阅读位置恢复。

P3.14 增强代码块。十种指定语言使用锁定本地资源着色，支持语言标识和双主题。

P3.13 Markdown 工具栏和基础格式命令。即时渲染和源码共用分组工具栏，支持 H1–H6、行内格式和分隔线。

P3.12 草稿持久化与崩溃恢复。脏编辑每约 3 秒保护，关闭正式自动保存后切页优先写草稿，不改正文。

P3.11 正式保存、脏状态及关闭保护。正式保存默认开启，最近一次输入后 10 秒提交，关闭后仍支持 Ctrl+S。

P3.10 编辑器标签页和工作区状态。同一 UUID 复用编辑缓冲，同名文档各有独立页签。

P3.9 Vditor IR 和纯源码双模式。首次默认 IR，可按指定初始模式恢复源码和合法选区。

P3.8 全局搜索页面与后台请求路由。300 ms 防抖、Enter 立即检索，撤销过期请求并拒绝迟到结果。

P3.7 书架多选与批量管理命令。Ctrl 多选、Shift 连选、Esc 清除选择和锚点。

P3.6 文档标签选择器及卡片、属性页标签导航。单篇和批量选择器预览实际关联增减，部分关系可以不动。

P3.5 独立标签管理页。独立标签管理页显示活跃篇数，名称和数量按 UUID 进入关联书架。

P3.4 网格/列表书架与侧栏导航。网格和列表共用分页模型，封面由 UUID、标题首字和分类生成。

P3.3 欢迎页与多库窗口导航。欢迎页支持创建与打开，最近项附带身份和成功时间。

P3.2 Qt/Web 语言注册与简体中文资源。启动时先注册简体中文，再创建 Qt 窗口和编辑器。

P3.1 Design Tokens、ThemeManager 和基础组件。Qt 和 Web 共享天蓝双主题，完整校验后发送只读快照。

P2.11 后台按批准备影子槽，按文档及变更版本追补，核验后原子切换。取消或发布失败保留原槽，启动任务重新检查中断作业。

P2.10 使用版本化离线分词和四列投影，一条 MATCH 跨字段合取。按最终得分分页，回传 UTF-8 字节区间及正文来源。

P2.9 只在实际打开或聚焦后显式记录阅读，最近阅读范围默认按阅读时间降序，时间变化只递增结果版本。

P2.8 单篇和批量收藏设置显式目标值，无效选择返回整批未改清单。收藏筛选可叠加分类和标签，状态变化只递增结果版本。

P2.7 合并保留目标 UUID 与显示名，按来源统计活跃和回收站文档，按两端并集刷新投影和追补。

P2.6 单篇和批量标签编辑只改变显式指定的关系，按实际增删统计，重复设置不递增结果版本。

P2.5 标签显示名独立保存，按固定 Unicode 规则去重，改名和删除同步更新活跃投影、追补记录与结果版本。

P2.4 分类按父 UUID 和零基位置组织，删除在单个事务内提升子节点、清理偏好并同步受影响文档。

P2.3 schema 2 按 0001、0002 顺序创建，文档使用条件写入和稳定游标，存储时计算 LF 正文哈希与纯文本摘要。

P2.2 每份租约用协调线程持有 UUID 互斥对象和稳定路径锁，Qt 本地端点只接收激活与备份请求。

P2.1 登记以 UUID 唯一，最后一次成功打开排首位，便携根内使用相对路径。

P1.1 和 P1.2 已验收。P1.2 已实现 SQLite 3.54.1 静态编入核心、连接与语句 RAII、事务提交与回滚、逐步版本迁移及 FTS5 tokenizer 注册入口。已完成源码自审、学习文档和测试证据关联。

P1.3 已实现文件夹库创建、检查、打开与关闭。复用 SQLite 迁移和连接，增加 Windows 路径身份校验、暂存发布与回滚、真实文件租约、Python 值类型和结构化错误。已完成代码自审与需求证据关联。

P1.4 已实现独立的核心诊断值、Python 统一日志、JS 白名单入口、等级与路径选择、共享轮转和故障恢复。[学习文档](../development/P1.4_local_logging.md)和[验证记录](../testing/P1.4_local_logging.md)已关联。

P1.5 模块入口在主线程持有 Qt 应用、翻译器与窗口。日志故障只影响提示，启动与退出共用一个操作 ID。

P1.6 已接入有界任务调度、按库串行写、进度合并、取消和提交边界、主线程错误呈现及关闭清理。

P1.7 已锁定本地 Vditor 4.0.1 分发资源与许可。通过 `python -m markdownshelf --editor-probe` 运行独立内存样机。验证 IR、纯源码、图片、主题、消息时序、字符偏移和资源隔离。默认入口保持原有应用壳，样机不持久化正文。

## 已执行测试

P4.3 Debug、Release 各通过 58 项 CTest、277 项 pytest，0 失败、0 跳过。Node 24 项通过。[验证记录](../testing/P4.3_export.md)

P4.2 Debug、Release 各通过 57 项 CTest、269 项 pytest，0 失败、0 跳过。Node 24 项通过。[验证记录](../testing/P4.2_import.md)

P4.1 Debug、Release 各通过 56 项 CTest、261 项 pytest，0 失败、0 跳过。Node 24 项通过。[验证记录](../testing/P4.1_import_plan.md)

P3.23 Debug、Release 各通过 55 项 CTest、258 项 pytest，0 失败、0 跳过。Node 24 项通过。[验证记录](../testing/P3.23_settings.md)

P3.23 后续修正托管工作流 #13 的窗口恢复断言。按屏幕可用区域校验重开矩形，小屏幕复现和本机窗口恢复回归通过。[小屏幕窗口恢复复测](../testing/P3.23_settings.md#小屏幕窗口恢复复测)

P3.22 Debug、Release 各通过 55 项 CTest、249 项 pytest，0 失败、0 跳过。Node 24 项通过。[验证记录](../testing/P3.22_commands.md)

P3.21 Debug、Release 各通过 55 项 CTest、245 项 pytest，0 失败、0 跳过。Node 24 项通过。[验证记录](../testing/P3.21_large.md)

P3.20 Debug、Release 各通过 55 项 CTest、240 项 pytest，0 失败、0 跳过。Node 23 项通过。[验证记录](../testing/P3.20_status.md)

P3.19 Debug、Release 各通过 55 项 CTest、235 项 pytest，0 失败、0 跳过。Node 21 项通过。[验证记录](../testing/P3.19_external.md)

P3.18 Debug、Release 各通过 55 项 CTest、231 项 pytest，0 失败、0 跳过。Node 20 项通过。[验证记录](../testing/P3.18_links.md)

P3.17 Debug、Release 各通过 55 项 CTest、226 项 pytest，0 失败、0 跳过。Node 19 项通过。[验证记录](../testing/P3.17_assets.md)

P3.16 Debug、Release 各通过 53 项 CTest、221 项 pytest，0 失败、0 跳过。Node 18 项通过。[验证记录](../testing/P3.16_find.md)

P3.15 Debug、Release 各通过 53 项 CTest、219 项 pytest，0 失败、0 跳过。Node 16 项通过。[验证记录](../testing/P3.15_outline.md)

P3.14 Debug、Release 各通过 53 项 CTest、213 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.14_code_blocks.md)

P3.13 Debug、Release 各通过 53 项 CTest、209 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.13_formatting.md)

P3.12 Debug、Release 各通过 53 项 CTest、202 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.12_drafts.md)

P3.11 Debug、Release 各通过 51 项 CTest、195 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.11_saving.md)

P3.10 Debug、Release 各通过 51 项 CTest、189 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.10_workspace.md)

P3.9 Debug、Release 各通过 50 项 CTest、185 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.9_modes.md)

P3.8 Debug、Release 各通过 50 项 CTest、181 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.8_search.md)

P3.7 Debug、Release 各通过 50 项 CTest、176 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.7_batch.md)

P3.6 Debug、Release 各通过 49 项 CTest、171 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.6_picker.md)

P3.5 Debug、Release 各通过 49 项 CTest、166 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.5_tags.md)

P3.4 Debug、Release 各通过 48 项 CTest、157 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.4_shelf.md)

P3.3 Debug、Release 各通过 48 项 CTest、152 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.3_welcome.md)

P3.2 Debug、Release 各通过 48 项 CTest、148 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.2_language.md)

P3.1 Debug、Release 各通过 48 项 CTest、146 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P3.1_theme.md)

P2.11 Debug、Release 各通过 48 项 CTest、142 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P2.11_rebuild.md)

P2.10 Debug、Release 各通过 45 项 CTest、134 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P2.10_search.md)

P2.9 Debug、Release 各通过 41 项 CTest、127 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P2.9_recent.md)

P2.8 Debug、Release 各通过 39 项 CTest、125 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P2.8_favorites.md)

P2.7 Debug、Release 各通过 37 项 CTest、122 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P2.7_tag_merge.md)

P2.6 Debug、Release 各通过 35 项 CTest、120 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P2.6_document_tags.md)

P2.5 Debug、Release 各通过 33 项 CTest、118 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P2.5_tags.md)

P2.4 Debug、Release 各通过 31 项 CTest、115 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P2.4_categories.md)

P2.3 Debug、Release 各通过 29 项 CTest、109 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P2.3_documents.md)

P2.2 Debug、Release 各通过 27 项 CTest、97 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P2.2_library_instance.md)

P2.1 Debug、Release 各通过 26 项 CTest、74 项 pytest，0 失败、0 跳过。 [验证记录](../testing/P2.1_library_registry.md)

MSVC v143 下，Debug 和 Release 的默认构建与本地缓存干净构建各通过 16 项 CTest、8 项 pytest 和暂存导入，关闭绑定的独立核心通过 16 项 CTest。严格编译、格式检查、错误归档拒绝、静态链接和 clangd 前台 LSP 验证均有记录。[P1.2 验证记录](../testing/P1.2_sqlite_foundation.md)

P1.3 在 Debug 和 Release 各通过 25 项 CTest、39 项 pytest 和真实暂存扩展导入。关闭绑定的独立核心通过 25 项 CTest。三组均通过严格编译，格式检查通过。实测 DACL 权限、长路径与目录联接，验证两个进程的租约竞争、WAL 辅助文件行为和发布失败回滚。[P1.3 验证记录](../testing/P1.3_library_foundation.md)

2026-11-25 修正托管工作流 #3 暴露的两个 C++ 路径断言。Debug、Release 和独立核心在正常路径与大小写别名下均各通过 25 项 CTest。Debug 和 Release 的暂存扩展导入及各 39 项 pytest 均通过。[路径断言复测](../testing/P1.3_library_foundation.md#windows-路径断言复测)

P1.4 在 Debug 和 Release 各通过 26 项 CTest、62 项 pytest 及暂存扩展导入。独立核心通过 26 项 CTest。严格编译、格式和依赖检查通过。[P1.4 验证记录](../testing/P1.4_local_logging.md)

P1.5 Debug 和 Release 各通过 26 项 CTest、65 项 pytest，0 失败、0 跳过。含 3 项 GUI 测试，另在离屏平台复测 3 项通过。 [验证记录](../testing/P1.5_application_shell.md)

P1.6 Debug 和 Release 各通过 26 项 CTest、74 项 pytest，0 失败、0 跳过。Release 可中断等待任务 30 次取消反馈 p95 1.236 ms，清理完成 p95 12.629 ms。[验证记录](../testing/P1.6_job_dispatcher.md)

P1.7 Debug 和 Release 各通过 26 项 CTest、88 项 pytest，含 8 项真实 WebEngine 相关测试。Node.js 4 项测试通过，全部 0 失败、0 跳过。[验证记录](../testing/P1.7_editor_probe.md)

## 当前待处理事项与下一步

本轮 P4.1 至 P4.3 按用户授权直接提交，已完成。下一项为 P4.4 单篇历史版本，尚未开始，不在本轮授权范围内。
