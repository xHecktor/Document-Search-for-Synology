"""Persistent OCR marks are independent of table focus and selection."""
from .shortcut_catalog import matches
from PySide6.QtCore import Qt,Slot,QEvent,QObject,QSize
from PySide6.QtWidgets import QHeaderView,QStyleOptionButton,QStyle
from .kit import tokens
from .kit.table import KitHeader
from .theme import SPACE, color

MARK_COLUMN=0
FILE_COLUMN=1
FOLDER_COLUMN=2
STATUS_COLUMN=3
OCR_PAGES_COLUMN=4
PROTECTION_COLUMN=5
TOTAL_PAGES_COLUMN=6
NO_TEXT_COLUMN=7
SPARSE_COLUMN=8
SCAN_COLUMN=9
SOURCE_COLUMN=10
NOTE_COLUMN=11
OCR_RESULT_COLUMN=12
OCR_OUTPUT_COLUMN=13


def default_pages(result,mode):
    if mode=='redo':return tuple(range(1,result.pages+1))
    return tuple(sorted((set(result.no_text) & set(result.image_pages)) | set(result.unreadable)
                        | set(result.scant_scan) | set(result.form_pages) | set(result.mismatch)))


class AuditMarks:
    def init_marks(self):
        self.marks={};self.page_mode='auto'

    def pages_for(self,result):
        pages=self.marks.get(result.path)
        return tuple(pages) if pages is not None else default_pages(result,self.page_mode)

    def change_marks(self,paths,marked):
        changed=False
        unsupported = {result.path for result in self.rows if getattr(result, 'unsupported', '')}
        for path in paths:
            if marked and path in unsupported:continue
            if marked and path not in self.marks:self.marks[path]=None;changed=True
            elif not marked and path in self.marks:del self.marks[path];changed=True
        if changed:self.marks_updated()

    def set_pages(self,result,pages):
        values=tuple(sorted(set(pages)))
        if any(type(page) is not int or not 1<=page<=result.pages for page in values):raise ValueError('Invalid OCR pages')
        if values:self.marks[result.path]=values
        else:self.marks.pop(result.path,None)
        self.marks_updated()

    def marks_updated(self):
        if self.rows:self.dataChanged.emit(self.index(0,MARK_COLUMN),self.index(len(self.rows)-1,OCR_PAGES_COLUMN))
        self.marks_changed.emit()

    def marked_results(self):return tuple(row for row in self.rows if row.path in self.marks)


class MarkHeader(KitHeader):
    def __init__(self,table,*,caption=''):
        super().__init__(table)
        self.table=table
        self.caption=caption
        self.setAccessibleName(table.model().headerData(MARK_COLUMN, Qt.Orientation.Horizontal))

    def initStyleOptionForIndex(self, option, logical):
        super().initStyleOptionForIndex(option, logical)
        if logical == MARK_COLUMN:
            # The model keeps the name for the tooltip and Qt's accessible header cell.
            option.text = ''
            option.sortIndicator = option.SortIndicator.None_

    def indicator_size(self):
        style = self.style()
        return QSize(style.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth, widget=self),
                     style.pixelMetric(QStyle.PixelMetric.PM_IndicatorHeight, widget=self))

    def mark_width(self):
        return max(self.minimumSectionSize(), self.indicator_size().width() + 2 * tokens.SPACE_M)

    def indicator_rect(self, section):
        size = self.indicator_size()
        if self.caption:
            rect = section.adjusted(SPACE, 0, 0, 0)
            rect.setSize(size)
            rect.moveTop(section.center().y() - size.height() // 2)
            return rect
        return QStyle.alignedRect(self.layoutDirection(), Qt.AlignmentFlag.AlignCenter,
                                  size, section)

    def lock_mark_width(self):
        self.setSectionResizeMode(MARK_COLUMN, QHeaderView.ResizeMode.Fixed)
        self.resizeSection(MARK_COLUMN, self.mark_width())
        self.sectionResized.connect(self.keep_mark_width)

    @Slot(int, int, int)
    def keep_mark_width(self, column, _old, width):
        # ColumnLayout can still apply an older saved width to a fixed section.
        if column == MARK_COLUMN and width != self.mark_width() and not self.isSectionHidden(column):
            self.resizeSection(column, self.mark_width())

    def state(self):
        model=self.table.model();count=model.rowCount()
        marked=sum(model.index(row,MARK_COLUMN).data(Qt.ItemDataRole.CheckStateRole)==Qt.CheckState.Checked for row in range(count))
        return Qt.CheckState.Checked if count and marked==count else Qt.CheckState.PartiallyChecked if marked else Qt.CheckState.Unchecked
    def paintSection(self,painter,rect,logical):
        super().paintSection(painter,rect,logical)
        if logical!=MARK_COLUMN:
            return
        option=QStyleOptionButton()
        option.rect=self.indicator_rect(rect)
        option.state=QStyle.StateFlag.State_Enabled|{
            Qt.CheckState.Checked:QStyle.StateFlag.State_On,
            Qt.CheckState.Unchecked:QStyle.StateFlag.State_Off,
            Qt.CheckState.PartiallyChecked:QStyle.StateFlag.State_NoChange}[self.state()]
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorCheckBox,option,painter,self)
        if self.caption:
            painter.save()
            painter.setFont(self.font())
            painter.setPen(color(self,'text'))
            label_rect = rect.adjusted(option.rect.width() + SPACE * 2, 0, -SPACE, 0)
            painter.drawText(label_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.caption)
            painter.restore()
    def mousePressEvent(self,event):
        if self.logicalIndexAt(event.position().toPoint())==MARK_COLUMN:
            model=self.table.model();source=model.sourceModel()
            source.change_marks((model.index(row,0).data(Qt.ItemDataRole.UserRole).path for row in range(model.rowCount())),self.state()!=Qt.CheckState.Checked)
            self.viewport().update();event.accept();return
        super().mousePressEvent(event)


class MarkInput(QObject):
    def __init__(self,dialog):
        super().__init__(dialog);self.dialog=dialog;self.drag=None
        self.viewport=dialog.table.viewport()
        dialog.table.installEventFilter(self);self.viewport.installEventFilter(self);dialog.installEventFilter(self)
    def eventFilter(self,watched,event):
        table=self.dialog.table;model=self.dialog.model
        if watched in (self.dialog,table) and event.type() in (QEvent.Type.Hide,QEvent.Type.Close) and self.drag:self.finish_drag()
        if event.type()==QEvent.Type.KeyPress and matches('mark',event):
            rows=table.selectionModel().selectedRows()
            paths=[index.data(Qt.ItemDataRole.UserRole).path for index in rows]
            model.change_marks(paths,not all(path in model.marks for path in paths));event.accept();return True
        if watched is self.viewport:
            if event.type()==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
                index=table.indexAt(event.position().toPoint())
                if index.isValid() and index.column()==MARK_COLUMN:
                    path=index.data(Qt.ItemDataRole.UserRole).path
                    self.drag=(index.row(),path not in model.marks)
                    self.dialog._mark_drag=True;self.dialog.proxy.setDynamicSortFilter(False)
                    model.change_marks([path],self.drag[1]);return True
            if event.type()==QEvent.Type.MouseMove and self.drag:
                index=table.indexAt(event.position().toPoint())
                if index.isValid():
                    start,end=sorted((self.drag[0],index.row()))
                    paths=[self.dialog.proxy.index(row,0).data(Qt.ItemDataRole.UserRole).path for row in range(start,end+1)]
                    model.change_marks(paths,self.drag[1])
                return True
            if event.type()==QEvent.Type.MouseButtonRelease and self.drag:
                self.finish_drag();return True
        return super().eventFilter(watched,event)

    def finish_drag(self):
        self.drag=None;self.dialog._mark_drag=False
        self.dialog.proxy.setDynamicSortFilter(True)
        self.dialog.proxy.beginFilterChange();self.dialog.proxy.endFilterChange(self.dialog.proxy.Direction.Rows)
        self.dialog.refresh_result_count();self.dialog.show_details()



class AuditColumns(QObject):
    """Compatibility handle; the kit is the sole column-sizing authority."""
    def __init__(self,dialog,*,saved=False):
        super().__init__(dialog);self.table=dialog.table
        from .kit.table import ColumnLayout
        old=self.table._kit_columns;self.table.removeEventFilter(old);self.table.viewport().removeEventFilter(old);old.deleteLater()
        header = self.table.horizontalHeader()
        metrics = header.fontMetrics()
        self.readable_columns = {
            FILE_COLUMN: metrics.horizontalAdvance('Example files.pdf') + tokens.SPACE_M * 2,
            FOLDER_COLUMN: metrics.horizontalAdvance('Documents') + tokens.SPACE_M * 2,
        }
        self.table._kit_columns=ColumnLayout(self.table, FILE_COLUMN, key='pdf-audit',
            settings=dialog.settings, widths={MARK_COLUMN: header.mark_width(), **self.readable_columns},
            fill_min=self.readable_columns[FILE_COLUMN])
        header.lock_mark_width()
        self.fit()

    def readable_width(self):
        extra = self.table.verticalScrollBar().sizeHint().width() + 2 * self.table.frameWidth()
        return self.table.horizontalHeader().mark_width() + sum(self.readable_columns.values()) + extra

    def fit(self):self.table._kit_columns.schedule()
