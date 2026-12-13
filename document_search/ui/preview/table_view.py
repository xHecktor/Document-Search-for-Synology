"""CSV content in the shared table, including document-local search."""
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal, QObject, QItemSelectionModel
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import QStackedWidget
from ..kit import Table, EmptyState, tokens




class TableViewTexts(QObject):
    pass


class CsvModel(QAbstractTableModel):
    def __init__(self, data, parent):
        super().__init__(parent);self.value=data;self.matches=set();self.active=None
    def rowCount(self,parent=QModelIndex()):return 0 if parent.isValid() else len(self.value.rows)
    def columnCount(self,parent=QModelIndex()):return 0 if parent.isValid() else len(self.value.headers)
    def headerData(self,section,orientation,role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Vertical:
            return section + 1
        if section in self.value.generated_columns:
            return TableViewTexts.tr("Column %1").replace("%1", str(section + 1))
        return self.value.headers[section]

    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():return None
        if role==Qt.ItemDataRole.DisplayRole:
            row=self.value.rows[index.row()];return row[index.column()] if index.column()<len(row) else ''
        if (index.row(),index.column()) in self.matches:
            p=tokens.palette(self.parent())
            if role==Qt.ItemDataRole.BackgroundRole:return QBrush(p.color('find_active' if (index.row(),index.column())==self.active else 'mark'))
            if role==Qt.ItemDataRole.ForegroundRole:return QBrush(p.color('mark_text'))


class TableView(QObject):
    matches_changed=Signal(int,int)
    def __init__(self,parent):
        super().__init__(parent);self.table=Table(fill=0);self.model=None;self.matches=[];self.match_index=-1
        self.widget=QStackedWidget();self.widget.addWidget(self.table);self.widget.setFocusProxy(self.table)
        self.empty=EmptyState(TableViewTexts.tr("No table rows"),TableViewTexts.tr("The CSV/TSV file is empty."),icon='file');self.widget.addWidget(self.empty)
    def load(self,data):
        old=self.model
        self.model=CsvModel(data,self.table);self.table.setModel(self.model);self.table.setSelectionBehavior(self.table.SelectionBehavior.SelectItems);self.matches=[];self.match_index=-1
        self.widget.setCurrentWidget(self.table if data.rows else self.empty)
        if old is not None:old.deleteLater()
    def search(self,terms):
        self.matches=[];self.match_index=-1
        if self.model:
            terms=[t.casefold() for t in terms if t]
            self.matches=[(r,c) for r,row in enumerate(self.model.value.rows) for c,text in enumerate(row)
                          if any(t in text.casefold() for t in terms)]
            self.model.matches=set(self.matches)
            if self.model.rowCount() and self.model.columnCount():
                self.model.dataChanged.emit(self.model.index(0,0),self.model.index(self.model.rowCount()-1,self.model.columnCount()-1))
            self.model.active=None
            selection=self.table.selectionModel();selection.clearSelection()
            self.table.viewport().update()
        self.matches_changed.emit(-1,len(self.matches))
        if self.matches:self.move_match(1)
    def move_match(self,delta):
        if self.matches:
            self.match_index=(self.match_index+delta)%len(self.matches)
            previous=self.model.active;self.model.active=self.matches[self.match_index]
            for cell in (previous,self.model.active):
                if cell is not None:
                    changed=self.model.index(*cell);self.model.dataChanged.emit(changed,changed)
            index=self.model.index(*self.matches[self.match_index]);self.table.selectionModel().setCurrentIndex(index,QItemSelectionModel.SelectionFlag.NoUpdate);self.table.scrollTo(index)
        self.matches_changed.emit(self.match_index,len(self.matches))
