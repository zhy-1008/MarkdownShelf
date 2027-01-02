# 阶段四数据管理验证进度

## 复现命令

Windows x64 登录桌面，MSVC v143 14.44，CPython 3.12.10，PySide6 6.12.1，Node 24.22.3。按 [README](../../README.md) 初始化开发环境。启用严格编译与本地依赖归档，单独安装各配置。计数均为单配置累计回归。

~~~powershell
node --test src/editor/tests/*.test.js
foreach ($config in "debug","release") {
    $preset = "win-x64-$config"
    cmake --preset $preset -DMARKDOWNSHELF_STRICT=ON "-DMARKDOWNSHELF_DEPS_DIR=$PWD/build/deps/archives" "-DPython_EXECUTABLE=$PWD/.venv/Scripts/python.exe"
    cmake --build --preset $preset -j 6
    cmake --install "build/$preset" --prefix ".stage/$config"
    ctest --preset $preset --output-on-failure
    $env:PYTHONPATH="$PWD\.stage\$config;$PWD\src\python"
    .venv/Scripts/python.exe -m pytest tests/python tests/gui -q -ra --tb=short "--basetemp=build/tmp/p4-$config-$(New-Guid)"
}
$files = git ls-files -- '*.cpp' '*.h'
.venv/Scripts/clang-format.exe --dry-run --Werror @files
git diff --cached --check
~~~

## 本机结果

| 功能 | 测试 | CTest | pytest | 讲解与证据 |
| --- | --- | ---: | ---: | --- |
| P4.1 导入扫描、标题可编辑预览和查重计划 | T07 | 56 | 261 | [讲解](../development/P4.1_import_plan.md) · [验证](../testing/P4.1_import_plan.md) |
| P4.2 导入提交、图片与内部链接转换及精确报告 | T07、T14、T17 | 57 | 269 | [讲解](../development/P4.2_import.md) · [验证](../testing/P4.2_import.md) |
| P4.3 标准 Markdown 导出 | T08 | 58 | 277 | [讲解](../development/P4.3_export.md) · [验证](../testing/P4.3_export.md) |
