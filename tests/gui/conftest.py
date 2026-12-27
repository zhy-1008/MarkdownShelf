from markdownshelf.editor.resources import register_schemes


# pytest-qt 在收集测试后创建应用，协议须先于它注册。
register_schemes()
