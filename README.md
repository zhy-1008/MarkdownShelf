# MarkdownShelf

面向技术笔记的 Windows 离线 Markdown 文档库。功能进度见[当前任务](docs/project/CURRENT_TASK.md)，正式需求见 [V4.0 设计规格](docs/specification/MarkdownShelf_Project_Design_v4.0.md)。

## 构建与测试

在 VS Code 的 Windows x64 Developer PowerShell 中运行。需要 MSVC v143、Windows SDK、CMake 3.25 或更高版本、Ninja，以及带开发头文件和导入库的 CPython 3.12 x64。可在 VS Code 的命令提示符终端中运行 Visual Studio 安装目录下的 `VC\Auxiliary\Build\vcvarsall.bat x64 -vcvars_ver=14.44`，再启动 PowerShell 继承该环境。将下列版本核对和创建虚拟环境所用的 `python` 指向已核对的 CPython 3.12 x64。逐条执行，遇到失败先检查错误输出。

```powershell
where.exe cl
$env:VCToolsVersion
$env:WindowsSDKVersion
cmake --version
ninja --version
python -c "import struct, sys; assert sys.implementation.name == 'cpython' and sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8; print(sys.version, sys.executable)"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --require-hashes --only-binary=:all: -r requirements-dev.lock

cmake --preset win-x64-debug "-DPython_EXECUTABLE=$((Get-Command python).Source)"
cmake --build --preset win-x64-debug
ctest --preset win-x64-debug
cmake --install build/win-x64-debug --config Debug --prefix .stage/debug
$env:PYTHONPATH = "$PWD\.stage\debug;$PWD\src\python"
python -c "from pathlib import Path; import _markdownshelf_core as m; p = Path(m.__file__).resolve(); assert p.suffix == '.pyd' and p.parent == Path('.stage/debug').resolve(); print(p)"
python -m pytest tests/python
```

Release 使用 `win-x64-release`、`--config Release` 和 `.stage/release`，并同步更新 `PYTHONPATH` 和导入断言中的目录。Debug 与 Release 各自从对应的暂存根加载。

仅验证 C++ 核心时，执行以下命令。

```powershell
cmake --preset win-x64-debug -B build/win-x64-core-only -DMARKDOWNSHELF_BUILD_BINDINGS=OFF -DCMAKE_DISABLE_FIND_PACKAGE_Python=ON
cmake --build build/win-x64-core-only
ctest --test-dir build/win-x64-core-only --no-tests=error --output-on-failure
```

CI 配置时加 `-DMARKDOWNSHELF_STRICT=ON` 对一方目标启用 `/WX /analyze`。格式检查使用锁文件中的 clang-format 20.1.8。

```powershell
$files = (Get-ChildItem src/core, src/bindings, tests/cpp -Recurse -File -Include *.h, *.cpp).FullName
clang-format --dry-run --Werror @files
```

## 启动桌面应用

使用上面的虚拟环境和绝对路径 `PYTHONPATH`，如果从旧版工作区更新，请重新执行锁文件安装并暂存扩展。

```powershell
python -m markdownshelf
python -m markdownshelf --smoke-test
python -m pytest tests/gui
```

第一条命令显示主窗口，手动关闭后执行下一条。第二条命令在 Qt 事件循环启动后自动关闭窗口。已在 Windows 11 x64 验证。[应用入口与调试](docs/development/P1.5_application_shell.md)

默认启动尝试重开最近库。可用 `python -m markdownshelf --library "E:\笔记库"` 指定已有库。同库请求激活已有窗口，异库分别启动进程。无路径的冒烟测试和编辑器样机不读取登记。[库登记](docs/development/P2.1_library_registry.md) · [跨实例协调](docs/development/P2.2_library_instance.md)

使用 `python -m markdownshelf --welcome` 直接进入欢迎页，可创建、选择或重开文档库。在书架上用左栏浏览分类、收藏和最近阅读，右键分类可新建子分类、改名或删除。点击卡片或属性中的标签逐个叠加筛选，点返回箭头恢复原位置。通过左栏「管理标签」创建、重命名、合并或删除标签。文档属性和批量工具栏共用标签选择器。书架支持 Ctrl 多选、Shift 连选、Ctrl+A 全选当前筛选范围、Esc 清除选择，以及移动分类和设置收藏。

按 Ctrl+Shift+F 搜索，Enter 立即执行。可按分类和多个标签过滤，清空搜索返回来源书架。双击文档或选中后按 Enter 打开编辑页，Ctrl+Tab 和 Ctrl+Shift+Tab 循环切换，Ctrl+Shift+E 返回书架，Ctrl+W 关闭当前编辑页。右键页签可关闭其他页或右侧页。

**当前实现至 P3.20。** 默认在停止输入 10 秒后自动保存，切换文档时提前保存，也可按 Ctrl+S 立即保存。页签上的圆点表示仍有未确认的修改。关闭自动保存后仍会每约 3 秒保护草稿，切页时优先写入草稿。关闭未保存文档时可保存、放弃或取消。放弃会清除对应草稿。

编辑器底栏显示正式保存状态、字数、字符数、行数和当前模式。点击右下角可以切换模式。统计以未保存的 Markdown 原文为准，汉字逐字计，其他连续字母和数字按词计，字符数包含空格和换行。

使用外部链接按钮可插入网页地址，将光标移入链接再点此按钮可编辑。主动点击 HTTP 或 HTTPS 链接时由系统浏览器打开，应用内不加载网页预览。

点击工具栏的内部链接按钮，按标题选择目标。即时渲染中点击链接文字，源码中按住 Ctrl 点击链接。关闭目标页会优先返回最近一次跳转的来源。

可通过工具栏选择本地图片，也可拖入或粘贴。支持 PNG、JPEG、GIF、WebP、静态安全 SVG 和 BMP。插图与草稿、正式正文共用库内资源。

按 Ctrl+F 或点击放大镜在当前文档查找，Enter 和 Shift+Enter 前后跳转，Esc 关闭。隐藏的链接目标和围栏语言只在源码中计数。

异常退出后，重新打开库可预览、恢复或放弃草稿。如果正式正文已经变化，可对照后另存为新文档或明确应用到原文档。正常退出会记住打开的页签、模式、阅读位置、大纲折叠状态和侧栏布局。

即时渲染和 Markdown 源码共用格式工具栏，支持表格调整、多级引用、撤销与重做。代码块可离线高亮、复制和切换行号。点击右侧大纲可跳转到对应章节，滚动时高亮跟随阅读位置。点击大纲右上角的「…」打开文档属性。当前编辑器正文上限为 1 MiB。

[阶段三测试与教学进度](docs/testing/stage3.md) · [阶段三天蓝界面设计稿](docs/uidesign/MarkdownShelf-UI-SkyBlue.pdf)

窗口内后台任务由 `JobDispatcher` 统一调度。用 `python -m pytest tests/gui/test_jobs.py -q -s` 检查心跳、取消与提交顺序。[调度协议](docs/development/P1.6_job_dispatcher.md) · [验证记录](docs/testing/P1.6_job_dispatcher.md)

## 本地编辑器样机

使用已暂存扩展和上面的 `PYTHONPATH`。编辑器资源已随仓库提供，运行无需 npm。JS 单测使用 Node.js 24。

```powershell
python -m markdownshelf --editor-probe
python -m markdownshelf --editor-probe --smoke-test
python -m pytest tests/python/test_editor_protocol.py tests/gui/test_editor.py
node --test src/editor/tests/*.test.js
```

首条命令打开本地 Vditor，可在即时渲染和 Markdown 源码之间切换。**样机仅供试用，关闭后不保存。** 第二条命令会在 WebChannel 收到首次主题确认后自动关闭。GUI 测试需要能运行 Qt WebEngine 子进程的 Windows 会话。

[资源版本与许可](src/editor/THIRD_PARTY.md) · [编辑器桥接讲解](docs/development/P1.7_editor_probe.md) · [阶段一测试汇总](docs/testing/stage1.md)

## 文档核心

新库使用 schema 2。阶段一的 schema 1 库在保护升级功能交付前会拒绝打开，请保留原目录。不要手工改版本号。通过 `core.Document(session)` 访问正文，见[文档读写和分页](docs/development/P2.3_documents.md)。

用 `core.Taxonomy(session)` 维护分类，`core.LibrarySettings(session)` 读取库默认与分类独立排序。分类删除前可用 `preview_delete_category` 获取影响数量和冲突名称。[分类树与安全删除](docs/development/P2.4_categories.md)

同一个 `Taxonomy` 服务提供标签的创建、分页、改名、删除预览与删除。新文档可以用 `tag_uuids` 指定初始标签。[标签定义与引用](docs/development/P2.5_tags.md)

已有文档用 `Document.change_tags([uuid], add_tag_uuids=[tag_uuid])` 加标签，用 `remove_tag_uuids` 移除。[文档标签关联](docs/development/P2.6_document_tags.md)

合并前可用 `Taxonomy.preview_merge_tags(source_uuid, target_uuid)` 检查影响，`merge_tags` 可带上预览版本。[标签合并](docs/development/P2.7_tag_merge.md)

用 `Document.mutate_batch(uuids, "favorite", True)` 收藏，传 `False` 取消。`ListQuery(scope="favorites")` 查询收藏，`favorite_only=True` 可与分类及标签组合。[收藏](docs/development/P2.8_favorites.md)

在文档实际打开或聚焦后调用 `Document.mark_read(uuid)`，用 `ListQuery(scope="recent")` 查看已读文档。[最近阅读](docs/development/P2.9_recent.md)

空库可先用 `Search(session).initialize_empty()` 建立初始槽，`Search(session).query(SearchQuery("C++ allocator"))` 返回同一读快照的命中。[FTS5 多字段查询及事务内投影维护](docs/development/P2.10_search.md)

应用打开文档库后自动检查索引。已有库也可在工作线程调用 `Search(session).rebuild(cancel_token, progress_sink)`。在 Release 暂存环境运行 `python tests/perf/search_baseline.py` 可复测万篇基准。[索引全量构建、影子重建及并发追补](docs/development/P2.11_rebuild.md)

## 本地日志

Python 服务从 `src/python` 加载，使用当前配置新暂存的扩展。按以上步骤构建后，运行 `python -m pytest tests/python/test_diagnostics.py` 可验证五级过滤、跨语言诊断、隐私和多进程轮转。Windows 权限、目录联接及硬链接测试需要允许相应操作的本地文件系统。

[文件夹库与租约](docs/development/P1.3_library_foundation.md) · [日志接口与调试](docs/development/P1.4_local_logging.md) · [日志验证记录](docs/testing/P1.4_local_logging.md)

## VS Code 与 clangd

用 VS Code 打开仓库根目录，启用 clangd 扩展。上面的 `cmake --preset win-x64-debug` 在配置时生成 `build/win-x64-debug/compile_commands.json`，clangd 随后即可使用真实编译参数。Release 预设也生成自己的数据库，工作区默认使用 Debug。

首次配置或更换 MSVC、Windows SDK、Python 路径后，在工具链环境已初始化的 Developer PowerShell 中重新运行 Debug 配置。如果 clangd 输出仍显示 `--compile-commands-dir=…/build` 或 `clangd fallback`，在 VS Code 命令面板执行 `clangd: Restart language server`，然后核对输出中的 `Loaded compilation database` 是否指向 `build/win-x64-debug/compile_commands.json`。

## 使用依赖缓存

联网时，使用 CPython 3.12 x64 执行 `python -m pip download --require-hashes --only-binary=:all: -r requirements-dev.lock --dest build/deps/wheels` 准备 wheel。按构建配置中的 URL 和 SHA-256 准备 `sqlite-amalgamation-3540100.zip`、`utf8proc-2.10.0.tar.gz`、`md4c-0.5.2.tar.gz`、`pybind11-3.0.1.tar.gz` 和 `googletest-1.16.0.tar.gz`，存入 `build/deps/archives`。SQLite 以 C 源码编入 C++ 静态核心，启用 FTS5。utf8proc 和 MD4C 静态编入核心，许可随安装放在 licenses 目录。[CMakeLists.txt](CMakeLists.txt)

无网时，用 `python -m pip install --no-index --find-links build/deps/wheels --require-hashes --only-binary=:all: -r requirements-dev.lock` 安装 Python 依赖。首次配置时加 `"-DMARKDOWNSHELF_DEPS_DIR=$((Resolve-Path build/deps/archives).Path)"`，CMake 会从本地归档提取并核对哈希。复验时可用 `-B` 选择新的构建目录，再用 `cmake --build <目录>` 和 `ctest --test-dir <目录>` 指向该目录。使用新的暂存前缀，并同步更新 `PYTHONPATH` 和导入断言。

参见 [P1.1 构建与 ABI 学习文档](docs/development/P1.1_build_and_abi.md)、[P1.1 验证记录](docs/testing/P1.1_build_and_abi.md)、[P1.2 SQLite 学习文档](docs/development/P1.2_sqlite_foundation.md)和 [P1.2 验证记录](docs/testing/P1.2_sqlite_foundation.md)。
