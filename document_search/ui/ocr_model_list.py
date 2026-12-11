"""One scalable table model, no per-language widgets or second selection list."""
from PySide6.QtCore import Qt,QAbstractTableModel,QModelIndex,QSortFilterProxyModel
from PySide6.QtWidgets import QStyledItemDelegate,QStyleOptionButton,QStyle,QApplication
from .theme import language_state
from .kit import STATE_ROLE
from .kit.table import KitDelegate


class LanguageModel(QAbstractTableModel):
    def __init__(self,parent=None):super().__init__(parent);self.rows=();self.engine="tesseract"
    def set_rows(self,rows):self.beginResetModel();self.rows=tuple(rows);self.endResetModel()
    @property
    def action_column(self):return 3 if self.engine=='paddleocr' else 2
    def set_engine(self,key):self.beginResetModel();self.engine=key;self.endResetModel()
    def rowCount(self,parent=QModelIndex()):return 0 if parent.isValid() else len(self.rows)
    def columnCount(self,parent=QModelIndex()):return 4 if self.engine=="paddleocr" else 3
    def headerData(self,section,orientation,role):
        if orientation==Qt.Orientation.Horizontal and role==Qt.ItemDataRole.DisplayRole:return (('Name','Enthaltene Sprachen','Zustand','Aktion') if self.engine=='paddleocr' else ('Sprache','Zustand','Aktion'))[section]
    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():return None
        row=self.rows[index.row()]
        if role==Qt.ItemDataRole.DisplayRole:
            names=[name for code,name in row.languages]
            short=', '.join(names[:3])+(' und '+str(len(names)-3)+' weitere' if len(names)>3 else '')
            values=(row.name,short,language_state(row)[1],row.action) if self.engine=='paddleocr' else (row.name,language_state(row)[1],row.action)
            return values[index.column()]
        if role==STATE_ROLE and index.column()==(2 if self.engine=="paddleocr" else 1):return language_state(row)[0]
        if role==Qt.ItemDataRole.UserRole:return row
        if role==Qt.ItemDataRole.ToolTipRole:
            return (row.name+' ('+row.code+')\n'+(', '.join(name for code,name in row.languages)+'\n' if row.languages else '')+row.status+'\n'+row.origin+'\nDatei vorhanden: '+('Ja' if row.present else 'Nicht bestätigt')+
                '\nVon der Engine erkannt: '+('Ja' if row.recognized else 'Nein')+'\nFunktionsprüfung: '+('Bestanden' if row.ready else 'Offen')+
                ('\n'+row.path if row.path else '')+('\nGemeinsame Modellfamilie: '+row.family if row.shared else ''))
    def flags(self,index):return Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable if index.isValid() else Qt.ItemFlag.NoItemFlags


class LanguageProxy(QSortFilterProxyModel):
    def __init__(self,parent=None):super().__init__(parent);self.text='';self.kind='all';self.setDynamicSortFilter(True)
    def set_filter(self,text,kind):
        self.beginFilterChange();self.text=text.casefold();self.kind=kind
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows);self.sort(0)
    def filterAcceptsRow(self,row,parent):
        item=self.sourceModel().rows[row]
        return (self.kind=='all' or item.installed==(self.kind=='installed')) and self.text in (item.name+' '+item.code+' '+item.origin+' '+' '.join(name+' '+code for code,name in item.languages)).casefold()
    def lessThan(self,left,right):
        a=self.sourceModel().rows[left.row()];b=self.sourceModel().rows[right.row()]
        return (not a.installed,a.name.casefold(),a.code)<(not b.installed,b.name.casefold(),b.code)
