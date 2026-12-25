"""Independent PDF quality workspace with background jobs and a metadata-only cache."""


from pathlib import Path
from PySide6.QtCore import Qt, Signal, QAbstractTableModel, QModelIndex, QObject, QSortFilterProxyModel
from ..pdf_audit.labels import protection_text, reason_text
from ..pdf_audit.special import hint_labels
from .kit import CHIPS_ROLE
from .pdf_audit_marks import AuditMarks, MARK_COLUMN, FILE_COLUMN, FOLDER_COLUMN, STATUS_COLUMN, OCR_PAGES_COLUMN, PROTECTION_COLUMN, TOTAL_PAGES_COLUMN, NO_TEXT_COLUMN, SPARSE_COLUMN, SCAN_COLUMN, SOURCE_COLUMN, NOTE_COLUMN, OCR_RESULT_COLUMN, OCR_OUTPUT_COLUMN


class AuditModelTexts(QObject):
    pass


def status_labels():
    """Displayed check results by status key, in the order of the result filter."""
    return {
        'text': AuditModelTexts.tr("Searchable"),
        'partial': AuditModelTexts.tr("Partly searchable"),
        'none': AuditModelTexts.tr("No extractable text"),
        'unreadable': AuditModelTexts.tr("Text not readable"),
        'mismatch': AuditModelTexts.tr("Text differs from the page image"),
        'uncheckable': AuditModelTexts.tr("Not checkable"),
    }


def unsupported_label(key):
    return {
        'xfa': AuditModelTexts.tr("Content not checkable (dynamic form)"),
        'collection': AuditModelTexts.tr("PDF portfolio: content in embedded files"),
    }.get(key, '')


def status_text(result):
    """Result column: unsupported content, or the status with the reason of an uncheckable file."""
    if label := unsupported_label(result.unsupported):
        return label
    if result.status == 'uncheckable':
        return AuditModelTexts.tr("Not checkable: %1").replace('%1', reason_text(result.reason))
    return status_labels()[result.status]


class AuditModel(AuditMarks,QAbstractTableModel):
    marks_changed=Signal()

    @property
    def headers(self):
        return [
            AuditModelTexts.tr("Mark"), AuditModelTexts.tr("File"), AuditModelTexts.tr("Folder"),
            AuditModelTexts.tr("Result"), AuditModelTexts.tr("Pages for OCR"), AuditModelTexts.tr("Protection"),
            AuditModelTexts.tr("Pages"), AuditModelTexts.tr("Without text"), AuditModelTexts.tr("Little text"),
            AuditModelTexts.tr("Scan hint"), AuditModelTexts.tr("Check source"), AuditModelTexts.tr("Hints"),
            AuditModelTexts.tr("OCR result"), AuditModelTexts.tr("OCR output"),
        ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []
        self.roots=()
        self.init_marks()
        self.ocr_results = {}
        self.account_colors = {}
        self.saved_snapshot = False

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role==Qt.ItemDataRole.ToolTipRole and orientation==Qt.Orientation.Horizontal:return self.headers[section]
        if role == Qt.ItemDataRole.DisplayRole:
            return (
                self.headers[section]
                if orientation == Qt.Orientation.Horizontal
                else None
            )

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        result = self.rows[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return result
        if role == Qt.ItemDataRole.DecorationRole and index.column() == FILE_COLUMN:
            if color := self.account_colors.get(result.path):
                from .kit import icons
                return icons.account_dot(color, self.parent())
        if role==Qt.ItemDataRole.CheckStateRole and index.column()==MARK_COLUMN:
            if result.unsupported:
                return None
            return Qt.CheckState.Checked if result.path in self.marks else Qt.CheckState.Unchecked
        if index.column() == NOTE_COLUMN and role == CHIPS_ROLE:
            return hint_labels(result)
        if index.column() == NOTE_COLUMN and role == Qt.ItemDataRole.AccessibleTextRole:
            return ' · '.join(hint_labels(result))
        if role == Qt.ItemDataRole.ToolTipRole:
            if index.column() == NOTE_COLUMN:
                return '\n'.join(hint_labels(result, full=True))
            return self.path_tooltip(result)
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        return self.display_values(result)[index.column()]

    @staticmethod
    def path_tooltip(result):
        parts=[result.path]
        if result.reason:parts.append(reason_text(result.reason))
        if result.no_text:parts.append(AuditModelTexts.tr("%Ln page(s) without text", "", len(result.no_text)))
        if result.sparse:parts.append(AuditModelTexts.tr("%Ln page(s) with little text", "", len(result.sparse)))
        if result.unreadable:parts.append(AuditModelTexts.tr("Text not readable (%Ln page(s))", "", len(result.unreadable)))
        return '\n'.join(parts)

    def display_values(self, result):
        """Shown value of every column."""
        output=self.ocr_results.get(result.path)
        label=status_text(result)
        from .pdf_audit_run_results import result_label
        return {
            MARK_COLUMN:'',FILE_COLUMN:Path(result.path).name,FOLDER_COLUMN:self.folder_text(result.path),
            STATUS_COLUMN:label,OCR_PAGES_COLUMN:(AuditModelTexts.tr("%1 of %2 · adjusted") if self.marks.get(result.path) is not None
                                                  else AuditModelTexts.tr("%1 of %2")).replace('%2', str(result.pages)).replace('%1', str(len(self.pages_for(result)))),
            PROTECTION_COLUMN:protection_label(result),TOTAL_PAGES_COLUMN:result.pages,
            NO_TEXT_COLUMN:len(result.no_text),SPARSE_COLUMN:len(result.sparse),
            SCAN_COLUMN:AuditModelTexts.tr("Probably a scan without OCR") if result.suspected_scan else AuditModelTexts.tr("No confirmed scan hint"),
            SOURCE_COLUMN:(AuditModelTexts.tr("Saved check") if self.saved_snapshot
                           else AuditModelTexts.tr("Cache") if result.cached else AuditModelTexts.tr("Checked")),
            NOTE_COLUMN:'',OCR_RESULT_COLUMN:result_label(output) if output else '',
            OCR_OUTPUT_COLUMN:output.output if output else '',
        }

    def flags(self,index):
        flags=super().flags(index)&~Qt.ItemFlag.ItemIsEditable
        return (flags | Qt.ItemFlag.ItemIsUserCheckable if index.isValid() and index.column() == MARK_COLUMN
                and not self.rows[index.row()].unsupported else flags)

    def setData(self,index,value,role=Qt.ItemDataRole.EditRole):
        if index.isValid() and role==Qt.ItemDataRole.CheckStateRole and index.column()==MARK_COLUMN:
            self.change_marks([self.rows[index.row()].path],value in (Qt.CheckState.Checked,Qt.CheckState.Checked.value))
            return True
        return False

    def record_ocr(self, result):
        self.ocr_results[result.source] = result
        if result.status in {"created","replaced"}:self.change_marks([result.source],False)
        for row, item in enumerate(self.rows):
            if item.path == result.source:
                self.dataChanged.emit(self.index(row, STATUS_COLUMN), self.index(row, OCR_OUTPUT_COLUMN))

    def add(self, result):
        index = len(self.rows)
        self.beginInsertRows(QModelIndex(), index, index)
        self.rows.append(result)
        self.endInsertRows()

    def folder_text(self,path):
        folder=Path(path).parent
        matching=[Path(root) for root in self.roots if folder.is_relative_to(Path(root))]
        if matching:
            root=max(matching,key=lambda root:len(root.parts));relative=folder.relative_to(root)
            return str(relative) if str(relative)!='.' else root.name
        return folder.name or str(folder)

    def clear(self):
        self.beginResetModel()
        self.rows.clear()
        self.ocr_results.clear()
        self.account_colors.clear()
        self.saved_snapshot = False
        self.endResetModel()


class AuditProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.status = "needs_text"
        self.text="";self.marked="all";self.folder="";self.protection="all";self.hints="all"

    def filterAcceptsRow(self, row, parent):
        result = self.sourceModel().rows[row]
        if self.text.casefold() not in result.path.casefold():return False
        if self.folder and str(Path(result.path).parent)!=self.folder:return False
        if self.marked!='all' and (result.path in self.sourceModel().marks)!=(self.marked=='marked'):return False
        protected=result.encrypted or result.signed or result.restricted or not result.writable
        if self.protection!='all' and protected!=(self.protection=='protected'):return False
        if self.hints != 'all' and bool(hint_labels(result)) != (self.hints == 'with'):
            return False
        return self.accepts_status(result)

    def accepts_status(self, result):
        if self.status == "all" or result.status == self.status:
            return True
        pages_to_check = bool(result.sparse or result.scant_scan or result.form_pages)
        if self.status == "needs_text":
            return result.status in {"none", "partial", "unreadable", "mismatch"} or pages_to_check
        if self.status == "attention":
            return result.status != "text" or pages_to_check
        if self.status == "error":
            return getattr(self.sourceModel().ocr_results.get(result.path), "status", "") == "error"
        return False

    def choose(self, value):
        self.beginFilterChange()
        self.status = value
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)


def protection_label(result):
    labels = [protection_text(result.protection)]
    if result.restricted and result.protection != "permissions":
        labels.append(protection_text("permissions"))
    if result.encrypted and result.protection not in {"encrypted", "password", "certificate"}:
        labels.append(AuditModelTexts.tr("Encrypted"))
    if not result.writable:
        labels.append(AuditModelTexts.tr("Read-only"))
    return " · ".join(labels)
