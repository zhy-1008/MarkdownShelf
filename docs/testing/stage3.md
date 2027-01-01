# 阶段三桌面交互验证进度

## 复现命令

2026-12-31，Windows x64、CPython 3.12.10、仓库锁定的 PySide6、Node 24.22.3。在真实登录桌面运行，沙箱内 WebEngine 创建 profile 时出现 Windows 0x80000003。使用 [README](../../README.md) 严格构建并安装到对应暂存目录，纯 Qt 改动复用同一版扩展。所有计数为单套配置当次累计回归。

~~~powershell
node --test src/editor/tests/*.test.js
foreach ($config in "debug","release") {
    ctest --preset "win-x64-$config" --output-on-failure
    $env:PYTHONPATH="$PWD\.stage\$config;$PWD\src\python"
    .venv/Scripts/python.exe -c "import _markdownshelf_core as c; print(c.__file__)"
    .venv/Scripts/python.exe -m pytest tests/python tests/gui -q -ra --tb=short -o junit_family=xunit1 "--basetemp=build/tmp/p3-$config-$(New-Guid)" "--junitxml=build/sky/p3-$config.xml"
}
git diff --cached --check
~~~

## 本机结果

| 功能 | 验收范围 | CTest | pytest | 教学与证据 |
| --- | --- | ---: | ---: | --- |
| P3.1 Design Tokens、ThemeManager 和基础组件 | T16 | 48 | 146 | [讲解](../development/P3.1_theme.md) · [验证](../testing/P3.1_theme.md) |
| P3.2 Qt/Web 语言注册与简体中文资源 | T16、T18 | 48 | 148 | [讲解](../development/P3.2_language.md) · [验证](../testing/P3.2_language.md) |
| P3.3 欢迎页与多库窗口导航 | T01 | 48 | 152 | [讲解](../development/P3.3_welcome.md) · [验证](../testing/P3.3_welcome.md) |
| P3.4 网格/列表书架与侧栏导航 | T02 | 48 | 157 | [讲解](../development/P3.4_shelf.md) · [验证](../testing/P3.4_shelf.md) |
| P3.5 独立标签管理页 | T15 | 49 | 166 | [讲解](../development/P3.5_tags.md) · [验证](../testing/P3.5_tags.md) |
| P3.6 文档标签选择器及卡片、属性页标签导航 | T15 | 49 | 171 | [讲解](../development/P3.6_picker.md) · [验证](../testing/P3.6_picker.md) |
| P3.7 书架多选与批量管理命令 | T02 | 50 | 176 | [讲解](../development/P3.7_batch.md) · [验证](../testing/P3.7_batch.md) |
| P3.8 全局搜索页面与后台请求路由 | T05 | 50 | 181 | [讲解](../development/P3.8_search.md) · [验证](../testing/P3.8_search.md) |
| P3.9 Vditor IR 和纯源码双模式 | T03 | 50 | 185 | [讲解](../development/P3.9_modes.md) · [验证](../testing/P3.9_modes.md) |
| P3.10 编辑器标签页和工作区状态 | T03、T04 | 51 | 189 | [讲解](../development/P3.10_workspace.md) · [验证](../testing/P3.10_workspace.md) |
| P3.11 正式保存、脏状态及关闭保护 | T04 | 51 | 195 | [讲解](../development/P3.11_saving.md) · [验证](../testing/P3.11_saving.md) |
| P3.12 草稿持久化与崩溃恢复 | T04 | 53 | 202 | [讲解](../development/P3.12_drafts.md) · [验证](../testing/P3.12_drafts.md) |
| P3.13 Markdown 工具栏和基础格式命令 | T03 | 53 | 209 | [讲解](../development/P3.13_formatting.md) · [验证](../testing/P3.13_formatting.md) |
| P3.14 增强代码块 | T03 | 53 | 213 | [讲解](../development/P3.14_code_blocks.md) · [验证](../testing/P3.14_code_blocks.md) |
| P3.15 文档大纲 | T03 | 53 | 219 | [讲解](../development/P3.15_outline.md) · [验证](../testing/P3.15_outline.md) |
| P3.16 文档内查找 | T03、T05 | 53 | 221 | [讲解](../development/P3.16_find.md) · [验证](../testing/P3.16_find.md) |
| P3.17 本地图片与资源生命周期 | T06 | 55 | 226 | [讲解](../development/P3.17_assets.md) · [验证](../testing/P3.17_assets.md) |
| P3.18 UUID 内部链接 | T03 | 55 | 231 | [讲解](../development/P3.18_links.md) · [验证](../testing/P3.18_links.md) |
| P3.19 外链路由与离线网络边界 | T03、T18 | 55 | 235 | [讲解](../development/P3.19_external.md) · [验证](../testing/P3.19_external.md) |
| P3.20 编辑状态栏 | T03、T04 | 55 | 240 | [讲解](../development/P3.20_status.md) · [验证](../testing/P3.20_status.md) |
| P3.21 大文档加载与编辑保护 | T14、T17 | 55 | 245 | [讲解](../development/P3.21_large.md) · [验证](../testing/P3.21_large.md) |
| P3.22 固定快捷键命令注册及编辑器路由 | T16 | 55 | 249 | [讲解](../development/P3.22_commands.md) · [验证](../testing/P3.22_commands.md) |
| P3.23 设置页面与配置编辑 | T12 | 55 | 258 | [讲解](../development/P3.23_settings.md) · [验证](../testing/P3.23_settings.md) |
