"""Shared saved/history list matching the 0.39.1 search-window templates."""
from .layout_store import legacy_layout
from .kit import icons  # Runde S-a1 (3): Gruppenpfeil als Symbol der Zelle
from .kit import Button, TextField
from datetime import datetime,timedelta
from PySide6.QtCore import QObject,Qt,Signal,QSettings,QSize,QItemSelectionModel
from PySide6.QtGui import QFont,QPen
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTableWidgetItem, QAbstractItemView, QHeaderView
from document_search.ui.message_dialog import MessageBox
from .theme import relative_font,color,selection_bar
from .kit import TableWidget, Chip, Section, ButtonRow, EmptyState, GROUP_ROLE, ChipDelegate, CHIPS_ROLE, TITLE_ROLE
from .field_dialog import FieldDialog
from .history_presentation import history_identity,unique_entries,recent_time
from .search_snapshot import snapshot_columns,timestamp
from .result_filter_labels import fill

ENTRY_ROLE=int(Qt.ItemDataRole.UserRole)+25
STAR_ROLE=ENTRY_ROLE+2
# Settings key of a collapsed history group; the group id follows (today, week, older).
COLLAPSED_KEY='my-searches/collapsed/'
# Until 0.46.1 the key ended in the German heading; still read, removed on the next change.
LEGACY_GROUP_KEYS={'today':'Heute','week':'Diese Woche','older':'Älter'}


class SearchesPageTexts(QObject):
 pass


def group_title(group):
 """Heading of a history group, by its id."""
 return {'today':lambda:SearchesPageTexts.tr('Today'),'week':lambda:SearchesPageTexts.tr('This week'),'older':lambda:SearchesPageTexts.tr('Older')}[group]()


def location_chip(path):
 #: Chip of a stored search: a location filter; %1 is the path.
 return SearchesPageTexts.tr('Location: %1').replace('%1',path)

def paint_star(painter,rect,widget,filled):
 from math import sin,cos,pi
 from PySide6.QtGui import QPainterPath,QPainter
 path=QPainterPath();center=rect.center()
 for point in range(10):
  angle=-pi/2+point*pi/5;radius=8 if point%2==0 else 3.5;x=center.x()+cos(angle)*radius;y=center.y()+sin(angle)*radius
  if point:path.lineTo(x,y)
  else:path.moveTo(x,y)
 path.closeSubpath();painter.save();painter.setRenderHint(QPainter.RenderHint.Antialiasing);painter.setPen(QPen(color(widget,'warning' if filled else 'muted'),1.2));painter.setBrush(color(widget,'warning') if filled else Qt.BrushStyle.NoBrush);painter.drawPath(path);painter.restore()

def filter_chips(entry):
 if entry.get('schema')==1:return ()
 from dataclasses import replace
 from ..search.nas_query import NasQuery
 from ..search.result_filters import ResultFilters
 from ..search.suggestions import history_filter_description
 query=NasQuery.from_dict(entry['nas_query']);local=ResultFilters.from_dict(entry['result_filters'])
 chips=[item.text for item in query.summary_items()]
 if query.expand:chips.append(SearchesPageTexts.tr('Similar terms'))
 chips.extend(location_chip(path) for path in (*local.folders,*local.shares,*((local.share,) if local.share else ()),*((local.share_prefix,) if local.share_prefix else ())))
 other=replace(local,folders=(),shares=(),share='',share_prefix='')
 if other!=ResultFilters():chips.extend(history_filter_description(other.to_dict()).split('; '))
 return tuple(chips)

def compact_chip(text):
 import re
 prefix,suffix=location_chip('\0').split('\0',1)
 if prefix and text.startswith(prefix) and text.endswith(suffix) and len(text)>=len(prefix)+len(suffix):
  path=text[len(prefix):len(text)-len(suffix)];parts=re.split(r'[/\\]',path.strip().rstrip('/\\'));text=location_chip('…/'+'/'.join(parts[-2:]) if len([part for part in parts if part])>2 else path.strip())
 return text

class SearchHeader(QHeaderView):
 def paintSection(self,painter,rect,logical):
  super().paintSection(painter,rect,logical)
  if logical==0:paint_star(painter,rect,self,False)

from .kit.table import KitDelegate

class SearchCellDelegate(KitDelegate):
 def content_width(self,index):return max(44,super().content_width(index)) if index.column()==0 else super().content_width(index)
 def paint(self,painter,option,index):
  super().paint(painter,option,index)
  if index.data(ENTRY_ROLE) and index.column()==0:paint_star(painter,option.rect,option.widget,bool(index.data(STAR_ROLE)))

class SearchTable(TableWidget):
 def count(self):return self.rowCount()
 def setCurrentRow(self,row):self.setCurrentCell(row,1);self.selectRow(row)
 def item(self,row,column=0):return super().item(row,column)

class SearchesPage(QWidget):
 load_requested=Signal(object);search_requested=Signal(object);changed=Signal()
 def __init__(self,saved,history,*,is_history=False,parent=None):
  super().__init__(parent);self.saved=saved;self.history=history;self.is_history=is_history;self.settings=legacy_layout();self.group_rows={}
  layout=QVBoxLayout(self);self.search=TextField();self.search.setPlaceholderText(SearchesPageTexts.tr('Text, name or filter'));filter_row=QHBoxLayout();filter_row.addWidget(QLabel(SearchesPageTexts.tr('Search in the history') if is_history else SearchesPageTexts.tr('Search in saved searches')));filter_row.addWidget(self.search,1);layout.addLayout(filter_row)
  self.table=SearchTable(0,5,fill=1,align={2:'right',4:'right'},key='my-searches-history' if is_history else 'my-searches-saved');self.table.setShowGrid(False);self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter);self.table.setHorizontalHeaderLabels(['',SearchesPageTexts.tr('Search'),SearchesPageTexts.tr('Used'),SearchesPageTexts.tr('Last'),SearchesPageTexts.tr('Results')]);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection);self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
  self.table.column_layout().busy=True
  for column,width in ((0,44),(2,90),(3,130),(4,90)):self.table.setColumnWidth(column,width)
  self.table.column_layout().busy=False
  self.table.setItemDelegate(SearchCellDelegate(self.table));self.table.setItemDelegateForColumn(1,ChipDelegate(self.table));layout.addWidget(self.table,1)
  self.empty=EmptyState(SearchesPageTexts.tr('No searches yet'),SearchesPageTexts.tr('Saved searches and the local history appear here.'));layout.addWidget(self.empty)
  self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
  self.button_row=ButtonRow();layout.addWidget(self.button_row);row=self.button_row.row;self.buttons=[]
  if is_history:
   clear=Button(SearchesPageTexts.tr('Clear history …'));clear.clicked.connect(self.clear);row.addWidget(clear)
  row.addStretch(1)
  for key,title,callback in [('delete',SearchesPageTexts.tr('Delete'),self.remove),*(([] if is_history else [('rename',SearchesPageTexts.tr('Rename …'),self.rename)])),('load',SearchesPageTexts.tr('Load into search field'),lambda:self.load(False)),('search',SearchesPageTexts.tr('Search again'),lambda:self.load(True))]:
   button=Button(title,danger=key=='delete');button.clicked.connect(callback);button.set_primary(key=='search');row.addWidget(button);self.buttons.append(button)
  close=Button(SearchesPageTexts.tr('Close'));close.clicked.connect(lambda:self.window().close());row.addWidget(close)
  self.search.textChanged.connect(self.refresh);self.table.cellDoubleClicked.connect(lambda *_:self.load(True));self.table.cellClicked.connect(self.clicked)
  self.refresh()
 def entries(self):
  if self.is_history:return unique_entries(self.history.entries()) if self.history else []
  history={history_identity(e):e for e in unique_entries(self.history.entries())} if self.history else {}
  unique={}
  for name,entry in self.saved.documents().items():
   key=history_identity(entry);meta=dict(entry.get('metadata',{}));previous=dict(history.get(key,{}));previous['last_used_at']=previous.get('last_used_at') or previous.get('created_at')
   for field in ('last_used_at','hit_count'):
    if meta.get(field) in (None,'') and previous.get(field) is not None:meta[field]=previous[field]
   entry=dict(entry,metadata=meta);stamp=timestamp(meta.get('last_used_at'))[1]
   if key not in unique or stamp>unique[key][0]:unique[key]=(stamp,dict(entry,_saved_name=name))
  return [entry for stamp,entry in sorted(unique.values(),key=lambda pair:pair[0],reverse=True)]
 def refresh(self,*args):
  selected={history_identity(entry) for entry in self.selected()};position=self.table.verticalScrollBar().value()
  entries=self.entries();needle=self.search.text().casefold();rows=[];today=datetime.now().astimezone().date();monday=today-timedelta(days=today.weekday());grouped={key:[] for key in ('today','week','older')}
  for entry in entries:
   text,filters,source=snapshot_columns(entry);name=entry.get('_saved_name','')
   if needle and needle not in (name+' '+text+' '+filters+' '+source).casefold():continue
   if self.is_history:
    _,stamp=timestamp(entry.get('last_used_at') or entry.get('created_at'));day=datetime.fromtimestamp(stamp).date();group='today' if day==today else 'week' if day>=monday else 'older';grouped[group].append(entry)
   else:rows.append(entry)
  if self.is_history:
   for group,values in grouped.items():
    if values:rows.append((group,len(values)));rows.extend(values)
  visible_entries=[entry for entry in rows if not isinstance(entry,tuple)];sources={snapshot_columns(entry)[2] for entry in visible_entries};mixed_sources=len(sources)>1
  self.table.setColumnCount(6 if mixed_sources else 5);self.table.setHorizontalHeaderLabels(['',SearchesPageTexts.tr('Name and search') if not self.is_history else SearchesPageTexts.tr('Search'),SearchesPageTexts.tr('Used'),SearchesPageTexts.tr('Last'),SearchesPageTexts.tr('Results')]+([SearchesPageTexts.tr('Source')] if mixed_sources else []))
  self.table.clearSpans();self.table.setRowCount(0);self.table.setRowCount(len(rows));self.group_rows={};saved_identities={history_identity(entry):name for name,entry in self.saved.documents().items()};hidden=False
  for row,entry in enumerate(rows):
   if isinstance(entry,tuple):
    group,count=entry;hidden=self.collapsed(group)
    #: History group heading with its number of entries.
    item=QTableWidgetItem(SearchesPageTexts.tr('%1 (%2)').replace('%2',str(count)).replace('%1',group_title(group)));item.setIcon(icons.icon('chevron-right' if hidden else 'chevron-down',self.table));item.setData(GROUP_ROLE,True);font=item.font();font.setBold(True);item.setFont(font);item.setBackground(color(self,'background'));self.table.setItem(row,0,item);self.table.setSpan(row,0,1,self.table.columnCount());self.table.setRowHeight(row,30);self.table.setRowHidden(row,False);self.group_rows[row]=group;continue
   identity=history_identity(entry);saved_name=saved_identities.get(identity);meta=entry if self.is_history else entry.get('metadata',{});date,stamp=timestamp(meta.get('last_used_at') or meta.get('created_at'));count=meta.get('hit_count')
   values=['',snapshot_columns(entry)[0],
    #: How often a search was used: %1 is the number.
    SearchesPageTexts.tr('%1 ×').replace('%1',str(meta.get('used_count',1))),recent_time(meta.get('last_used_at') or meta.get('created_at')),str(count) if count is not None else '']
   if mixed_sources:values.append(snapshot_columns(entry)[2])
   for column,value in enumerate(values):
    item=QTableWidgetItem(value);item.setData(ENTRY_ROLE,entry);item.setData(Qt.ItemDataRole.UserRole,entry if self.is_history else entry['_saved_name']);self.table.setItem(row,column,item)
    if column==0:item.setData(STAR_ROLE,bool(saved_name));item.setToolTip(SearchesPageTexts.tr('Stop remembering') if saved_name else SearchesPageTexts.tr('Remember search'))
    if column in (2,4):item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
    if column==1:
     item.setData(CHIPS_ROLE,[compact_chip(c) for c in filter_chips(entry)]);item.setData(TITLE_ROLE,entry.get('_saved_name'))
     from ..search.nas_query import NasQuery
     query=NasQuery(text=entry['legacy_text']) if entry.get('schema')==1 else NasQuery.from_dict(entry['nas_query'])
     modes={'all':lambda:SearchesPageTexts.tr('Name and content'),'name':lambda:SearchesPageTexts.tr('Name only'),'content':lambda:SearchesPageTexts.tr('Content only')}
     #: Tooltip of a stored search: %1 search text, %2 search mode, %3 yes or no, %4 one filter per line.
     item.setToolTip(fill(SearchesPageTexts.tr('Search filters (next search)\nSearch text: %1\nSearch mode: %2\nSimilar terms: %3\nLocal result filters\n%4'),
      query.text,modes[query.mode](),SearchesPageTexts.tr('Yes') if query.expand else SearchesPageTexts.tr('No'),'\n'.join(filter_chips(entry))))
   self.table.setRowHidden(row,hidden if self.is_history else False)
  for row in range(self.table.rowCount()):
   item=self.table.item(row,1)
   if row not in self.group_rows and item is not None and history_identity(item.data(ENTRY_ROLE)) in selected and not self.table.isRowHidden(row):
    self.table.selectionModel().select(self.table.model().index(row,1),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
  self.table.resizeRowsToContents();self.table.verticalScrollBar().setValue(position);self.table.setVisible(bool(visible_entries));self.empty.setVisible(not visible_entries);self.status.setText(
   SearchesPageTexts.tr('%Ln entries. Identical searches with identical filters appear only once in the list. The star remembers a search under Saved.','',len(entries)) if self.is_history
   else SearchesPageTexts.tr('%n saved searches. Long locations are shortened; the full path is in the tooltip.','',len(entries)))
 def selected(self):return [self.table.item(index.row(),1).data(ENTRY_ROLE) for index in self.table.selectionModel().selectedRows() if index.row() not in self.group_rows and self.table.item(index.row(),1)]
 def clicked(self,row,column):
  if row in self.group_rows:
   group=self.group_rows[row];collapsed=self.collapsed(group)
   self.settings.setValue(COLLAPSED_KEY+group,not collapsed);self.settings.remove(COLLAPSED_KEY+LEGACY_GROUP_KEYS[group]);self.refresh();return
  if column==0:self.star(row)
 def collapsed(self,group):
  """Whether a history group is collapsed; reads the key of 0.46.1 and older as long as no new one exists."""
  key=COLLAPSED_KEY+group
  if not self.settings.contains(key):key=COLLAPSED_KEY+LEGACY_GROUP_KEYS[group]
  return self.settings.value(key,False,type=bool)
 def star(self,row):
  entry=self.table.item(row,1).data(ENTRY_ROLE);matches={history_identity(value):name for name,value in self.saved.documents().items()};name=matches.get(history_identity(entry))
  if name:
   if MessageBox.question(self,SearchesPageTexts.tr('Remove saved search'),SearchesPageTexts.tr('Remove the saved search? The history is kept.'),MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)==MessageBox.StandardButton.Yes:self.saved.delete(name)
  else:
   name,ok=FieldDialog.getText(self,SearchesPageTexts.tr('Remember search'),SearchesPageTexts.tr('Name of the saved search:'))
   if ok:
    from ..search.nas_query import NasQuery
    from ..search.result_filters import ResultFilters
    query=NasQuery(text=entry['legacy_text']) if entry.get('schema')==1 else NasQuery.from_dict(entry['nas_query']);filters=ResultFilters.from_dict(entry.get('result_filters',{}));self.saved.save_query(name,query,filters,include_drive_shared=entry.get('options',{}).get('include_drive_shared'))
  self.refresh();self.changed.emit()
 def load(self,execute=False):
  entries=self.selected()
  if len(entries)==1:(self.search_requested if execute else self.load_requested).emit(entries[0])
 def remove(self):
  entries=self.selected()
  if not entries:return
  if MessageBox.question(self,SearchesPageTexts.tr('Delete searches'),SearchesPageTexts.tr('Delete the selected searches?'),MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)!=MessageBox.StandardButton.Yes:return
  if self.is_history:self.history.remove_entries(entries)
  else:
   for entry in entries:self.saved.delete(entry['_saved_name'])
  self.refresh();self.changed.emit()
 def rename(self):
  entries=self.selected()
  if len(entries)!=1:return
  name,ok=FieldDialog.getText(self,SearchesPageTexts.tr('Rename search'),SearchesPageTexts.tr('New name:'),text=entries[0]['_saved_name'])
  if ok:self.saved.rename(entries[0]['_saved_name'],name);self.refresh();self.changed.emit()
 def clear(self):
  if self.history and MessageBox.question(self,SearchesPageTexts.tr('Clear history'),SearchesPageTexts.tr('Clear the entire history? Saved searches are kept.'),MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)==MessageBox.StandardButton.Yes:self.history.clear();self.refresh();self.changed.emit()
