from PySide6.QtCore import QAbstractTableModel, Qt

from _markdownshelf_core import Import, LibraryError


# 主线程预览模型按候选身份维护编辑，表格只为可见行请求显示数据。
class Candidates(QAbstractTableModel):
    # 含错误在内的本次扫描值。
    rows: list
    # 候选 ID 到显式标题，空字符串不能回退。
    edits: dict
    # 候选 ID 到最终动作，未指定时重复项跳过。
    actions: dict
    # 显式选择的旧文档，可供跳过项映射。
    targets: dict

    # 建立空模型，重算时整批替换。
    def __init__(self, parent):
        super().__init__(parent)
        self.reset_rows([])

    # 以新候选身份重建行，不沿用失效的旧目标版本。
    def reset_rows(self, items):
        self.beginResetModel()
        self.rows, self.actions, self.targets = items, {}, {}
        self.edits = {i.candidate_id: i.title_override for i in items if i.title_override is not None}
        self.endResetModel()

    # 再扫描前导出物理身份到用户输入的映射。
    def overrides(self):
        return {i.source_key: self.edits[i.candidate_id] for i in self.rows if i.candidate_id in self.edits}

    # 表格没有子行。
    def rowCount(self, parent=None):
        return len(self.rows)

    # 标题编辑、决策、目标和实际结果分列。
    def columnCount(self, parent=None):
        return 6

    # 中文表头与一基行号。
    def headerData(self, section, orientation, role):
        if role == Qt.ItemDataRole.DisplayRole:
            if orientation == Qt.Orientation.Vertical:
                return section + 1
            return (self.tr("来源文件"), self.tr("标题（双击编辑）"), self.tr("查重结果"),
                    self.tr("处理方式"), self.tr("原有标题"), self.tr("最终标题"))[section]

    # 只有成功解码的来源可编辑标题。
    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and index.column() == 1 and not self.rows[index.row()].error:
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    # 暂存无效标题并立即显示错误，允许用户继续修正。
    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role != Qt.ItemDataRole.EditRole or not self.flags(index) & Qt.ItemFlag.ItemIsEditable:
            return False
        self.edits[self.rows[index.row()].candidate_id] = value
        self.changed(index.row())
        return True

    # 一行发生编辑时同步更新最终标题。
    def changed(self, row):
        self.dataChanged.emit(self.index(row, 0), self.index(row, 5))

    # 重复默认跳过，避免静默覆盖库内文档。
    def action(self, item):
        return self.actions.get(item.candidate_id, "skip" if item.error or item.matches or item.duplicate_of else "create")

    # 同标题匹配按 UUID 区分，更新时未明确选择多个目标之一就拒绝。
    def decide(self, row, action, target=None):
        item = self.rows[row]
        if item.error:
            return
        if action == "update" and not target and len(item.matches) == 1:
            target = item.matches[0]
        self.targets[item.candidate_id] = target if action != "create" else None
        self.actions[item.candidate_id] = action
        self.changed(row)

    # 与提交共用原生标题校验，返回最终标题和有效标志。
    def final(self, item):
        action = self.action(item)
        if action == "skip":
            return "—", True
        target = self.targets.get(item.candidate_id) if action == "update" else None
        if action == "update" and not target:
            return self.tr("请选择已有文档"), False
        try:
            return Import.title(item, self.edits.get(item.candidate_id), target), True
        except LibraryError:
            return self.tr("标题不能为空"), False

    # 文件列悬停显示完整路径，错误原因与同批来源分别呈现。
    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole,
                                                Qt.ItemDataRole.ToolTipRole):
            return None
        item = self.rows[index.row()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return str(item.source_path) if index.column() == 0 else self.data(index)
        target = self.targets.get(item.candidate_id)
        match index.column():
            case 0:
                return item.source_path.name
            case 1:
                return self.edits.get(item.candidate_id, item.default_title)
            case 2:
                if item.error:
                    if item.error in ("import.encoding", "document.invalid_body"):
                        return self.tr("无法解码，请切换编码")
                    return self.tr("无法读取文件或目录")
                matches = [m.title for m in item.matches]
                if item.duplicate_of:
                    matches.append(self.tr("同批重复 · {}").format(item.duplicate_of))
                return "、".join(matches) or self.tr("无重复")
            case 3:
                return {"create": self.tr("新建"), "skip": self.tr("跳过"),
                        "update": self.tr("更新现有")}[self.action(item)]
            case 4:
                return target.title if target else "—"
            case 5:
                return self.final(item)[0]
