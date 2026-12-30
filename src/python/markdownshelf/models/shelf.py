from dataclasses import dataclass

from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt

from _markdownshelf_core import DocumentSummary, PageCursor


# 范围和实体标识组成不可变的查询键，防止异步回包读取新的导航状态。
@dataclass(frozen=True)
class Scope:
    # all、favorites、recent、uncategorized、category 或 tag。
    kind: str = "all"
    # 只有分类和标签具有实体 UUID。
    uuid: str | None = None


# 书架双视图共享的主线程摘要模型，仅保留加载过的页面及下一游标。
class ShelfModel(QAbstractListModel):
    # 只读摘要 DTO 不借用数据库句柄。
    items: list[DocumentSummary]
    # 同一查询版本的下一页锚点，空值代表末页。
    cursor: PageCursor | None
    # 当前已发布页对应的库版本。
    epoch: int

    # 初始没有任何已交付页。
    def __init__(self, parent):
        super().__init__(parent)
        self.items, self.cursor, self.epoch = [], None, -1

    # 平面模型只有根索引具有子行。
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    # 绘制与可访问名称使用同一个摘要，正文不参与列表传输。
    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.items):
            return None
        item = self.items[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return item
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return item.title
        if role == Qt.ItemDataRole.ToolTipRole:
            return "\n".join([item.title, item.summary, " · ".join(t.name for t in item.tags)])

    # 只在首屏或游标匹配时提交数据；追加前再次检查版本，避免混页。
    def publish(self, page, cursor=None) -> bool:
        rows = page.items
        if cursor is None:
            self.beginResetModel()
            self.items, self.cursor, self.epoch = rows, page.cursor, page.content_epoch
            self.endResetModel()
        elif cursor is not self.cursor or page.content_epoch != self.epoch or not rows:
            return False
        else:
            start = len(self.items)
            self.beginInsertRows(QModelIndex(), start, start + len(rows) - 1)
            self.items.extend(rows)
            self.cursor = page.cursor
            self.endInsertRows()
        return True
