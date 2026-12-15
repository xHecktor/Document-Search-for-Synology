"""Compact page model using the file table's shared mark header and input."""
from dataclasses import dataclass
from PySide6.QtCore import Qt,QAbstractTableModel,QSortFilterProxyModel,QModelIndex,Signal,QObject
from PySide6.QtGui import QPen
from PySide6.QtWidgets import QTableView,QAbstractItemView,QHeaderView,QStyledItemDelegate,QStyleOptionViewItem,QStyle
from .pdf_audit_marks import MarkHeader,MarkInput
from .theme import color,SPACE
from .kit import Table,STATE_ROLE
from .kit.table import KitDelegate

class AuditPageTexts(QObject):
    pass


def in_ocr_caption():
    #: Header of the mark column in the page list: the page goes into OCR.
    return AuditPageTexts.tr("In OCR")


def page_caption(page):
    return AuditPageTexts.tr("Page %1").replace('%1', str(page))


@dataclass(frozen=True)
class PageIdentity:
    path: str

class PageModel(QAbstractTableModel):
    def __init__(self,audit,parent=None):super().__init__(parent);self.audit=audit;self.result=None;self.count=0;self.current=0;self.processed=None
    @property
    def selected(self):
        if self.processed is not None:
            return set(self.processed)
        return set(self.audit.model.pages_for(self.result)) if self.result and self.result.path in self.audit.model.marks else set()
    @property
    def marks(self):return {str(page):True for page in self.selected}
    def load(self,result,count,processed=None):self.beginResetModel();self.result=result;self.count=count;self.current=0;self.processed=processed;self.endResetModel()
    def rowCount(self,parent=QModelIndex()):return 0 if parent.isValid() else self.count
    def columnCount(self,parent=QModelIndex()):return 3
    def state(self,row):
        """Key of the page state; ``status`` adds its level and caption."""
        page=row+1;result=self.result
        if self.processed is not None and page in self.processed:return 'processed'
        for key,pages in (('unreadable',result.unreadable),('mismatch',result.mismatch),('image_text',result.image_text),
                          ('scant_scan',result.scant_scan),('graphics',result.graphics),('forms',result.form_pages),('large',result.large_pages)):
            if page in pages:return key
        if page in result.no_text:return 'empty' if page not in result.image_pages else 'no_text'
        return 'partial' if page in result.sparse else 'text'
    def status(self,row):
        return {
            'processed':('ready',AuditPageTexts.tr("Processed")),
            'unreadable':('error',AuditPageTexts.tr("Text not readable")),
            'mismatch':('error',AuditPageTexts.tr("Text differs from the page image")),
            'image_text':('warning',AuditPageTexts.tr("Parts of the page only as an image")),
            'scant_scan':('warning',AuditPageTexts.tr("Scan with little text")),
            'graphics':('warning',AuditPageTexts.tr("No text, probably graphics or text converted to outlines")),
            'forms':('warning',AuditPageTexts.tr("Form values")),
            'large':('warning',AuditPageTexts.tr("Large page")),
            'empty':('neutral',AuditPageTexts.tr("Empty")),
            'no_text':('error',AuditPageTexts.tr("No text")),
            'partial':('warning',AuditPageTexts.tr("Partial")),
            'text':('ready',AuditPageTexts.tr("Text")),
        }[self.state(row)]
    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():return None
        page=index.row()+1
        if role==STATE_ROLE and index.column()==2:return self.status(index.row())[0]
        if role==Qt.ItemDataRole.UserRole:return PageIdentity(str(page))
        if role==Qt.ItemDataRole.ToolTipRole and index.column()==2:return self.status(index.row())[1]
        if role==Qt.ItemDataRole.CheckStateRole and index.column()==0:return Qt.CheckState.Checked if page in self.selected else Qt.CheckState.Unchecked
        if role==Qt.ItemDataRole.DisplayRole:return ('',page_caption(page),self.status(index.row())[1])[index.column()]
    def headerData(self,section,orientation,role=Qt.ItemDataRole.DisplayRole):
        if role==Qt.ItemDataRole.DisplayRole and orientation==Qt.Orientation.Horizontal:return (in_ocr_caption(),AuditPageTexts.tr("Page"),AuditPageTexts.tr("State"))[section]
    def flags(self,index):return Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable
    def change_marks(self,paths,marked):
        if not self.result or self.processed is not None:return
        pages=self.selected;wanted={int(path) for path in paths}
        self.audit.model.set_pages(self.result,pages|wanted if marked else pages-wanted)
        self.refresh()
    def refresh(self):
        if self.count:self.dataChanged.emit(self.index(0,0),self.index(self.count-1,2))

class CurrentPageDelegate(KitDelegate):
    def paint(self,painter,option,index):
        super().paint(painter,option,index)
        if index.column()==0 and index.row()==self.parent().source.current:
            painter.save();painter.setPen(QPen(color(self.parent(),'selection_line'),3));painter.drawLine(option.rect.topLeft(),option.rect.bottomLeft());painter.restore()

class PageMarkHost(QObject):
    def __init__(self,table,audit):
        super().__init__(table);self.table=table;self.proxy=table.proxy;self.model=table.source;self.audit=audit;self._mark_drag=False
    def refresh_result_count(self):self.audit.refresh_result_count()
    def show_details(self):self.table.viewport().update()

class PageList(Table):
    row_changed=Signal(int)
    def __init__(self,audit):
        super().__init__(fill=2,key='pdf-pages');self.source=PageModel(audit,self);self.proxy=QSortFilterProxyModel(self);self.proxy.setSourceModel(self.source);self.setModel(self.proxy)
        self.setProperty('ownColumns',True);self.setProperty('fillColumn',2)
        self.setHorizontalHeader(MarkHeader(self,caption=in_ocr_caption()));self.host=PageMarkHost(self,audit);self.mark_input=MarkInput(self.host)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection);self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().hide();self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);self.setItemDelegate(CurrentPageDelegate(self))
        from .theme import interactive_table
        interactive_table(self,fill=2,key='pdf-pages')
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().lineSpacing()+SPACE)
        self.ensurePolished();self.column_layout().fixed[0]=self.horizontalHeader().fontMetrics().horizontalAdvance(in_ocr_caption())+self.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth)+SPACE*3
        self.setColumnWidth(0,self.fontMetrics().horizontalAdvance(in_ocr_caption())+self.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth)+SPACE*3);self.setColumnWidth(1,self.fontMetrics().horizontalAdvance(page_caption(1000))+SPACE*2)
        self.setMinimumWidth(self.columnWidth(0)+self.fontMetrics().horizontalAdvance(AuditPageTexts.tr("Page"))+SPACE*2+self.fontMetrics().horizontalAdvance('Status')+SPACE*2)
        self.selectionModel().currentRowChanged.connect(lambda current,previous:self.row_changed.emit(current.row()))
    def count(self):return self.source.rowCount()
    def clear(self):self.source.load(None,0)
    def setCurrentRow(self,row):self.setCurrentIndex(self.proxy.index(row,1))
    def load(self,result,count,processed=None):
        self.source.load(result,count,processed)
    def current_page(self,row):
        self.source.current=row;self.setCurrentRow(row);self.scrollTo(self.proxy.index(row,1));self.viewport().update()
