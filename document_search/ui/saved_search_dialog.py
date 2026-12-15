"""Saved searches and history share the same list, chips and action order."""
from .kit import Tabs
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QDialog, QVBoxLayout
from .kit import Section
from .searches_page import SearchesPage,SearchTable as SavedTable

class SavedSearchDialogTexts(QObject):
 pass


class SavedSearchDialog(QDialog):
 load_requested=Signal(object);search_requested=Signal(object)
 history_load_requested=Signal(object);history_search_requested=Signal(object)
 def __init__(self,store,query,filters,parent=None,*,history=None,tab='saved'):
  super().__init__(parent);self.store=store;self.query=query;self.filters=filters;self.setWindowTitle(SavedSearchDialogTexts.tr('My searches'));self.resize(1100,620)
  from .window_state import track_window
  track_window(self);layout=QVBoxLayout(self);layout.setContentsMargins(16,16,16,16);layout.setSpacing(12);self.tabs=Tabs();self.tabs.setObjectName('mySearches');layout.addWidget(self.tabs,1)
  self.saved_page=SearchesPage(store,history,parent=self);self.history_page=SearchesPage(store,history,is_history=True,parent=self)
  self.tabs.addTab(self.saved_page,SavedSearchDialogTexts.tr('Saved'));self.tabs.addTab(self.history_page,SavedSearchDialogTexts.tr('History'));self.tabs.setCurrentIndex(1 if tab=='history' else 0)
  self.table=self.saved_page.table;self.list=self.table;self.buttons=self.saved_page.buttons;self.status=self.saved_page.status
  for page,load,search in ((self.saved_page,self.load_requested,self.search_requested),(self.history_page,self.history_load_requested,self.history_search_requested)):
   page.load_requested.connect(lambda entry,signal=load:(signal.emit(entry),self.accept()));page.search_requested.connect(lambda entry,signal=search:(signal.emit(entry),self.accept()));page.changed.connect(self.refresh)
  self.tabs.currentChanged.connect(self.tab_changed);self.refresh()
 def refresh(self):
  self.saved_page.refresh();self.history_page.refresh()
  #: Tab with the number of saved searches.
  self.tabs.setTabText(0,SavedSearchDialogTexts.tr('Saved (%1)').replace('%1',str(len(self.saved_page.entries()))))
  #: Tab with the number of history entries.
  self.tabs.setTabText(1,SavedSearchDialogTexts.tr('History (%1)').replace('%1',str(len(self.history_page.entries()))))
 def tab_changed(self,index):self.refresh()
 def name(self):
  entries=self.saved_page.selected();return entries[0]['_saved_name'] if len(entries)==1 else ''
 def load(self,*args,execute=False):self.saved_page.load(execute)
 def rename(self):self.saved_page.rename()
 def delete(self):self.saved_page.remove()
