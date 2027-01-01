from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from ...editor.links import browser_url
from .base import Button, Dialog, bar, field, label
from ..theme.tokens import METRICS as M


# 窗口独占的短期选择器，按标题过滤快照，同名项展示分类和 UUID 前缀以便区分。
class DocumentPicker(Dialog):
    # 活跃文档的只读显示快照，不持有编辑器和数据库对象。
    items: list
    # 标题子串，按 Unicode 大小写折叠过滤。
    query: object
    # 第一列保存目标的完整标识。
    results: QTreeWidget
    # 结果总量和空态提示。
    count: object
    # 在大量同名结果中按页浏览，保持 UUID 可选。
    previous: Button
    # 下一页只在过滤结果仍有余项时可用。
    following: Button
    # 当前页首行在过滤结果中的下标。
    offset = 0

    # 首次显示和更新查询使用同一选择规则，取消不发起插入。
    def __init__(self, parent, items):
        super().__init__(parent, parent.tr("插入内部链接"), parent.tr("插入"))
        self.items = items
        self.setMinimumWidth(M["cardWidth"] + M["leftWidth"])
        self.query = field(self.tr("按标题查找文档"))
        self.results = QTreeWidget()
        self.results.setAccessibleName(self.tr("可链接的文档"))
        self.results.setRootIsDecorated(False)
        self.results.setHeaderLabels([self.tr("文档标题"), self.tr("分类"), self.tr("文档标识")])
        self.results.setColumnWidth(0, M["leftWidth"])
        self.results.setColumnWidth(1, M["gutter"] * 3)
        self.count = label("", "muted")
        self.body.addWidget(self.query)
        self.body.addWidget(self.results)
        footer = bar(self.tr("浏览匹配项"))
        self.previous = Button(self.tr("上一页"), "flat", "back", compact=True)
        self.following = Button(self.tr("下一页"), "flat", "forward", compact=True)
        footer.layout().addWidget(self.count)
        footer.layout().addStretch()
        footer.layout().addWidget(self.previous)
        footer.layout().addWidget(self.following)
        self.previous.clicked.connect(lambda: self.filter(self.query.text(), self.offset - 100))
        self.following.clicked.connect(lambda: self.filter(self.query.text(), self.offset + 100))
        self.body.addWidget(footer)
        self.query.textChanged.connect(self.filter)
        self.results.itemActivated.connect(lambda *_: self.accept())
        self.filter("")
        self.query.setFocus()

    # 限制每轮创建的控件行数，完整快照始终参与过滤。
    def filter(self, text, offset=0):
        self.results.clear()
        term = text.strip().casefold()
        matches = [row for row in self.items if term in row[1].casefold()]
        self.offset = offset
        self.previous.setEnabled(offset > 0)
        self.following.setEnabled(offset + 100 < len(matches))
        for key, title, category in matches[offset:offset + 100]:
            item = QTreeWidgetItem([title, category or self.tr("未分类"), key[:8]])
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            item.setToolTip(2, key)
            self.results.addTopLevelItem(item)
        self.confirm.setEnabled(bool(matches))
        self.results.setCurrentItem(self.results.topLevelItem(0))
        self.count.setText(self.tr("没有匹配的文档") if not matches else
                           self.tr("第 {}–{} 篇，共 {} 篇").format(offset + 1, min(offset + 100, len(matches)), len(matches)))

    # 选择返回 UUID 和当时的显示文字，重命名不改变地址。
    def selected(self):
        item = self.results.currentItem()
        return (item.data(0, Qt.ItemDataRole.UserRole), item.text(0)) if item else None


# 一次编辑一个外链，表单只校验文字和地址，不读取网络内容。
class ExternalLink(Dialog):
    # 显示在 Markdown 方括号内的纯文字。
    caption: object
    # 主机非空的 HTTP 或 HTTPS 绝对地址。
    address: object
    # 地址无效时保留原输入并提示修改。
    hint: object

    # 外链插入可用所选文字初始化，修改已有链接时回填两项。
    def __init__(self, parent, title, uri):
        super().__init__(parent, parent.tr("编辑外部链接") if uri else parent.tr("插入外部链接"),
                         parent.tr("应用") if uri else parent.tr("插入"))
        self.setMinimumWidth(M["cardWidth"] + M["gutter"] * 4)
        self.caption = field(self.tr("显示文字"), title)
        self.address = field(self.tr("网页地址"), uri)
        self.address.setPlaceholderText("https://")
        self.caption.setMaxLength(4096)
        self.address.setMaxLength(2048)
        for widget in (self.caption, self.address):
            self.body.addWidget(label(widget.accessibleName()))
            self.body.addWidget(widget)
            widget.textChanged.connect(self.validate)
        self.hint = label("", "muted")
        self.body.addWidget(self.hint)
        self.validate()
        (self.address if title else self.caption).setFocus()

    # 禁用无效提交，用户必须明确选择目标。
    def validate(self):
        value = self.address.text().strip()
        valid = browser_url(value) is not None
        self.hint.setText(self.tr("仅在点击链接时由系统浏览器打开。") if valid or not value
                          else self.tr("请输入完整的 HTTP 或 HTTPS 网页地址。"))
        self.confirm.setEnabled(valid and bool(self.caption.text().strip()))
