# 离线编辑器依赖

[Vditor 4.0.1 官方 npm 归档](https://registry.npmjs.org/vditor/-/vditor-4.0.1.tgz)的完整 SHA-256 和实际随附的 11 个文件的 SHA-256 见 [vendor.lock.json](vendor.lock.json)。归档下载到本地构建缓存后，已按 npm 返回的 SHA-512 integrity 校验。上游文件保持原始字节，Git 不做换行转换。原始归档不参与应用启动。

| 来源 | 本地文件和许可 |
| --- | --- |
| [Vditor](https://github.com/Vanessa219/vditor) | `vendor/vditor/dist/` 下的入口 JS、CSS、简体中文、浅色和深色内容样式。[MIT](vendor/vditor/LICENSE) |
| [Lute](https://github.com/88250/lute) | Vditor 归档内的 `dist/js/lute/lute.min.js`，随附[木兰宽松许可证第 2 版](vendor/lute-LICENSE)，取自[上游许可](https://github.com/88250/lute/blob/master/LICENSE)。 |
| [diff-match-patch](https://github.com/google/diff-match-patch) | Copyright 2018 The diff-match-patch Authors. Vditor 的发行 JS 包含 1.0.5。随附 [Apache License 2.0](vendor/apache-2.0-LICENSE)，取自[许可原文](https://www.apache.org/licenses/LICENSE-2.0.txt)。 |
| Highlight.js 11.7.0 | 归档中 `dist/js/highlight.js/highlight.min.js`，原字节放入 `vendor/vditor/dist/js/highlight.min.js`，随附 [BSD 3-Clause](vendor/highlight-LICENSE)。只按显式语言着色。 |
| Qt WebChannel | 使用 [requirements-dev.lock](../../requirements-dev.lock) 中 PySide6 自带的 `:/qtwebchannel/qwebchannel.js`。随 Qt 运行库一起提供，未另行复制。 |

## 复核与更新

1. 下载对应版本归档并和 npm 元数据中的 integrity 比对。当前归档的 SHA-512 为 `sha512-CyajvPNE8fjCgEAzAaSxVEEWwQMJ5FTIVkNn3k+5IRaldqGwPRr8Dx2QLALHGCby8L/AJ6pQXjXiSPUGhHGmDw==`。
2. 从 `package/` 下按清单取出 LICENSE 和 7 个 dist 文件放入 `vendor/vditor/`。另核对上游依赖、许可及声明。清单记录原始归档及每个随附文件的摘要。运行时只会提供清单中 `vditor/dist/` 下的 Web 文件。
3. 运行 `python -m pytest tests/python/test_editor_protocol.py tests/gui/test_editor.py` 和 `node --test src/editor/tests/*.test.js`。检查 IR 序列化、sv 文本框、主题、实际请求列表和 CSP 后再更新锁定值。

编辑器未启用数学、图表、下载和额外插件。后续启用新资源时应一并固定对应文件与许可。两种发行物的完整第三方声明仍需在打包阶段复核。
