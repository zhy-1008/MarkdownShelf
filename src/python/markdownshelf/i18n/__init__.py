import json
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, QTranslator


# 只从应用内固定注册表取文件名和语言 ID，不把系统环境或页面输入拼入路径。
_LANGUAGES = {"zh_CN": "zh_CN.json"}
# 首版只发布简体中文。
LOCALE = "zh_CN"
# Web 启动及编辑状态必填项，传给 JS 前逐项验证。
_WEB = {"ir", "source", "fallback", "composing", "rejected", "placeholder", "session",
        "loading", "loadFailed", "toolbar"}


# 读取本地资源；无效包拒绝用于页面，Qt 保留内建中文兜底。
@lru_cache
def _catalog(locale: str) -> dict:
    if locale not in _LANGUAGES:
        raise ValueError("language.unknown")
    data = json.loads(Path(__file__).with_name(_LANGUAGES[locale]).read_bytes())
    if (not isinstance(data, dict) or type(data.get("schema_version")) is not int
            or data["schema_version"] != 1 or data.get("locale") != locale
            or not isinstance(data.get("errors"), dict) or "default" not in data["errors"]
            or any(not isinstance(v, str) or not v.strip()
                   for v in [*(data.get(k) for k in _WEB), *data["errors"].values()])):
        raise ValueError("language.invalid")
    return data


# 只发布页面使用的语言字段，调用者不会获取注册表内部的字典。
def web_language(locale: str = LOCALE) -> dict:
    data = _catalog(locale)
    return {k: data[k] for k in sorted(_WEB | {"locale", "schema_version"})}


# 在首个窗口之前安装本地 Qt 译本，应用对象持有译本到事件循环退出。
def install_language(app: QCoreApplication) -> list[QTranslator]:
    QLocale.setDefault(QLocale(LOCALE))
    translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    installed = []
    for module in ("qtbase", "qtwebengine"):
        translator = QTranslator(app)
        if translator.load(f"{module}_{LOCALE}", translations):
            app.installTranslator(translator)
            installed.append(translator)
    return installed


# 仅使用稳定错误码，避免将系统路径、原始异常或正文拼入中文提示。
def error_text(code: str) -> str:
    try:
        messages = _catalog(LOCALE)["errors"]
        message = messages.get(code, messages["default"])
    except (ValueError, OSError):
        message = "操作失败，请检查设置后重试"
    return QCoreApplication.translate("Errors", message)
