"""Compact page model using the file table's shared mark header and input."""
from dataclasses import dataclass
from PySide6.QtCore import Qt,QAbstractTableModel,QSortFilterProxyModel,QModelIndex,Signal,QObject
from PySide6.QtGui import QPen
from PySide6.QtWidgets import QTableView,QAbstractItemView,QHeaderView,QStyledItemDelegate,QStyleOptionViewItem,QStyle
from .pdf_audit_marks import MarkHeader,MarkInput
from .theme import color,SPACE
from .kit import Table,STATE_ROLE
from .kit.table import KitDelegate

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
    def status(self,row):
        page=row+1;result=self.result
        if self.processed is not None and page in self.processed:
            return 'ready', 'Bearbeitet'
        if page in result.unreadable:
            return 'error', 'Text nicht lesbar'
        if page in result.mismatch:
            return 'error', 'Text weicht vom Seitenbild ab'
        if page in result.image_text:
            return 'warning', 'Teile der Seite nur als Bild'
        if page in result.scant_scan:
            return 'warning', 'Scan mit wenig Text'
        if page in result.graphics:
            return 'warning', 'Kein Text, vermutlich Grafik oder Text in Linien umgewandelt'
        if page in result.form_pages:
            return 'warning', 'Formularwerte'
        if page in result.large_pages:
            return 'warning', 'Große Seite'
        return ('neutral','Leer') if page in result.no_text and page not in result.image_pages else ('error','Kein Text') if page in result.no_text else ('warning','Teilweise') if page in result.sparse else ('ready','Text')
    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():return None
        page=index.row()+1
        if role==STATE_ROLE and index.column()==2:return self.status(index.row())[0]
        if role==Qt.ItemDataRole.UserRole:return PageIdentity(str(page))
        if role==Qt.ItemDataRole.ToolTipRole and index.column()==2:return self.status(index.row())[1]
        if role==Qt.ItemDataRole.CheckStateRole and index.column()==0:return Qt.CheckState.Checked if page in self.selected else Qt.CheckState.Unchecked
        if role==Qt.ItemDataRole.DisplayRole:return ('',f'Seite {page}',self.status(index.row())[1])[index.column()]
    def headerData(self,section,orientation,role=Qt.ItemDataRole.DisplayRole):
        if role==Qt.ItemDataRole.DisplayRole and orientation==Qt.Orientation.Horizontal:return ('In OCR','Seite','Zustand')[section]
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
        self.setHorizontalHeader(MarkHeader(self,caption='In OCR'));self.host=PageMarkHost(self,audit);self.mark_input=MarkInput(self.host)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection);self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().hide();self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);self.setItemDelegate(CurrentPageDelegate(self))
        from .theme import interactive_table
        interactive_table(self,fill=2,key='pdf-pages')
        self.verticalHeader().setDefaultSectionSize(self.fontMetrics().lineSpacing()+SPACE)
        self.ensurePolished();self.column_layout().fixed[0]=self.horizontalHeader().fontMetrics().horizontalAdvance('In OCR')+self.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth)+SPACE*3
        self.setColumnWidth(0,self.fontMetrics().horizontalAdvance('In OCR')+self.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth)+SPACE*3);self.setColumnWidth(1,self.fontMetrics().horizontalAdvance('Seite 1000')+SPACE*2)
        self.setMinimumWidth(self.columnWidth(0)+self.fontMetrics().horizontalAdvance('Seite')+SPACE*2+self.fontMetrics().horizontalAdvance('Status')+SPACE*2)
        self.selectionModel().currentRowChanged.connect(lambda current,previous:self.row_changed.emit(current.row()))
    def count(self):return self.source.rowCount()
    def clear(self):self.source.load(None,0)
    def setCurrentRow(self,row):self.setCurrentIndex(self.proxy.index(row,1))
    def load(self,result,count,processed=None):
        self.source.load(result,count,processed)
    def current_page(self,row):
        self.source.current=row;self.setCurrentRow(row);self.scrollTo(self.proxy.index(row,1));self.viewport().update()
