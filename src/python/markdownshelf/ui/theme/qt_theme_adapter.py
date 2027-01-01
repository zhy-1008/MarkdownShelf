from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from .tokens import Snapshot


# Qt 应用级适配器。只在主线程改调色板、字体和统一样式表，不读取任何文档状态。
class QtThemeAdapter:
    # 先设置原生控件色槽，再应用控件状态和焦点边框；替换样式不需要重建控件。
    @staticmethod
    def apply(theme: Snapshot) -> None:
        t = theme.tokens
        palette = QPalette()
        for role, key in {
            "Window": "background", "Base": "background", "AlternateBase": "surface",
            "WindowText": "text", "Text": "text", "ButtonText": "text", "Button": "background",
            "Highlight": "selected", "HighlightedText": "text", "Link": "link",
            "PlaceholderText": "muted", "ToolTipBase": "surface", "ToolTipText": "text",
        }.items():
            palette.setColor(getattr(QPalette.ColorRole, role), QColor(t[key]))
        font = QFont([t["font"], t["chinese"]])
        font.setPixelSize(t["nav"])
        app = QApplication.instance()
        app.setFont(font)
        app.setPalette(palette)
        app.setStyleSheet("""
            QWidget {{ color:{text}; selection-background-color:{selected}; selection-color:{text}; }}
            QMainWindow, QDialog, QMenu, QAbstractItemView, QStatusBar {{ background:{background}; }}
            QFrame[panel="side"], QWidget[panel="side"] {{ background:{surface}; }}
            QTabBar::tab {{
                background:{surface}; color:{muted}; border-right:1px solid {line};
                padding:{sm}px {gap}px; min-height:{lineHeight}px; max-width:{leftWidth}px;
            }}
            QTabBar::tab:hover {{ background:{hover}; }}
            QTabBar::tab:selected {{ background:{background}; color:{link}; font-weight:{weight}; border-top:{ring}px solid {focus}; }}
            QTabBar:focus {{ border:1px solid {focus}; }}
            QFrame[panel="selection"] {{ background:{selected}; border-radius:{radius}px; }}
            QFrame[panel="tagRow"] {{ background:{background}; border:0; border-bottom:1px solid {line}; }}
            QPushButton[align="left"] {{ text-align:left; }}
            QFrame[panel="group"], QFrame#editorStatus {{ border-top:1px solid {line}; }}
            QFrame[panel="find"] {{ background:{background}; border:1px solid {line}; border-radius:{radius}px; }}
            QPushButton#editorMode {{ color:{muted}; font-size:{small}px; border-left:1px solid {line}; border-radius:0; }}
            QPushButton#editorMode:focus {{ border:{ring}px solid {focus}; }}
            QWidget[panel="page"] {{ background:{background}; }}
            QLabel[role="hero"] {{ font-size:{hero}px; font-weight:{weight}; }}
            QLabel[role="title"] {{ font-size:{title}px; font-weight:{weight}; }}
            QLabel[role="brand"] {{ font-size:{brand}px; font-weight:{weight}; }}
            QLabel[role="heading"] {{ font-size:{heading}px; font-weight:{weight}; }}
            QLabel[role="subtitle"] {{ font-size:{body}px; font-weight:{weight}; }}
            QLabel[role="muted"], QStatusBar {{ font-size:{small}px; color:{muted}; }}
            QLabel[role="error"], QPushButton[kind="danger"] {{ color:{error}; }}
            QFrame[panel="failure"], QPushButton[kind="discard"] {{ background:{errorSurface}; color:{error}; }}
            QPushButton[kind="discard"] {{ border-color:{errorSurface}; }}
            QToolTip {{ background:{surface}; border:1px solid {line}; padding:{xs}px; }}
            QPushButton, QLineEdit, QComboBox, QToolButton, QPlainTextEdit, QSpinBox {{
                background:{background}; border:{border}px solid {line}; border-radius:{radius}px;
                padding:{xs}px {sm}px;
            }}
            QComboBox[kind="choice"]::drop-down {{ border:0; width:{section}px; }}
            QSpinBox {{ background:transparent; border-color:transparent; }}
            QSpinBox:hover {{ background:{hover}; border-color:{line}; }}
            QSpinBox:disabled {{ color:{disabled}; }}
            QPushButton[kind="recent"] {{ background:transparent; border:0; border-top:1px solid {line}; border-radius:0; }}
            QPushButton[kind="primary"] {{ background:{accent}; border-color:{accent}; color:{onAccent}; }}
            QPushButton[kind="flat"], QPushButton[kind="nav"], QPushButton[kind="link"],
            QPushButton[kind="danger"] {{ background:transparent; border-color:transparent; }}
            QPushButton[kind="nav"] {{ text-align:left; padding-left:{gap}px; }}
            QPushButton[kind="link"] {{ color:{link}; }}
            QPushButton[kind="chip"] {{ background:{chip}; color:{muted}; font-size:{small}px; padding:0 {xs}px; }}
            QPushButton:hover, QToolButton:hover, QComboBox:hover {{ background:{hover}; color:{text}; }}
            QPushButton:checked, QPushButton[kind="nav"]:checked, QPushButton[kind="chip"]:checked {{
                background:{selected}; color:{link}; font-weight:{weight};
            }}
            QPushButton:pressed, QToolButton:pressed {{ background:{pressed}; color:{text}; }}
            QPushButton:disabled, QLineEdit:disabled, QComboBox:disabled, QToolButton:disabled {{
                background:{chip}; border-color:transparent; color:{disabled};
            }}
            QPushButton[kind="nav"]:disabled, QPushButton[kind="flat"]:disabled {{
                background:transparent; color:{disabled};
            }}
            QPushButton:focus, QToolButton:focus, QLineEdit:focus, QComboBox:focus, QTreeWidget:focus, QPlainTextEdit:focus, QSpinBox:focus {{
                border:{ring}px solid {focus};
            }}
            QMenu {{ padding:{xs}px; border:1px solid {line}; }}
            QMenu::item {{ padding:{sm}px {pad}px; }}
            QMenu::item:selected, QTreeWidget::item:selected {{ background:{selected}; color:{link}; }}
            QTreeWidget::item:hover {{ background:{hover}; }}
            QTreeWidget::item {{ height:{control}px; border-radius:{radius}px; }}
            QScrollArea, QTreeWidget, QListView, QTableView {{ border:0; background:transparent; }}
            QScrollBar:vertical {{ width:{sm}px; background:transparent; }}
            QScrollBar::handle:vertical {{ background:{line}; border-radius:{xs}px; min-height:{section}px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
            QStatusBar {{ border-top:1px solid {line}; }}
            QStatusBar::item {{ border:none; }}
            QSplitter::handle {{ background:{line}; width:1px; }}
        """.format_map(t))
