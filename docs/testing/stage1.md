# 阶段一 · 项目基础设施

截至 2026-12-27。按 §10.2 的七项功能整理。[需求清单](../requirements/ACCEPTANCE_CHECKLIST.md)和[确认记录](../project/CURRENT_TASK.md#用户确认记录)保留对应编号和交付口径。

| 功能 | 教学 | 测试与审查 |
| --- | --- | --- |
| P1.1 可重复构建与 Python ABI | [构建与导入](../development/P1.1_build_and_abi.md) | [构建、缓存和工具链](P1.1_build_and_abi.md) |
| P1.2 C++ SQLite 基础 | [连接、事务与迁移](../development/P1.2_sqlite_foundation.md) | [事务回滚、迁移和 FTS5](P1.2_sqlite_foundation.md) |
| P1.3 文件夹库初始化和检查 | [创建、检查与独占](../development/P1.3_library_foundation.md) | [库结构、路径与发布失败](P1.3_library_foundation.md) |
| P1.4 本地日志与脱敏 | [日志契约](../development/P1.4_local_logging.md) | [隐私、轮转和故障恢复](P1.4_local_logging.md) |
| P1.5 PySide6 应用壳 | [窗口生命周期](../development/P1.5_application_shell.md) | [主进程和模块入口](P1.5_application_shell.md) |
| P1.6 后台任务调度与进度协议 | [调度和取消](../development/P1.6_job_dispatcher.md) | [队列、心跳与取消时序](P1.6_job_dispatcher.md) |
| P1.7 本地 WebEngine 编辑器载入和桥接技术验证 | [本地资源和桥接](../development/P1.7_editor_probe.md) | [真实 WebEngine 与双端协议](P1.7_editor_probe.md) |

## 当前实测矩阵

Windows 11 x64 源码运行，MSVC v143、CPython 3.12.10、SQLite 3.54.1、PySide6 6.12.1、Vditor 4.0.1。P1.7 最终回归 Debug、Release 各通过 26 项 CTest 和 88 项 pytest。JS 协议在 Node.js 24.22.3 通过 4 项。独立核心最近一次变更的测试见 P1.4。

实际业务负载、完整 T01–T18、干净环境离线使用、最低 Windows 版本及安装版与便携版发布矩阵仍需在后续阶段验证。托管 CI 结果单独追踪。
