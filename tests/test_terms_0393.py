import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication,QDialog
from document_search.search.related_terms import TermsStore,Thesaurus
from document_search.search.expansion import SearchExpansionPlanner
from document_search.search.nas_query import NasQuery
from document_search.ui.terms_dialog import TermsDialog

class TermsTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_rank_persists_and_selects_reserved_dictionary_term(self):
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');dictionary=Thesaurus(Path(folder)/'dict.txt');dictionary.lookup={'urlaub':['Ferien','Reise','Auszeit','Freizeit','Erholung','Pause']}
   dialog=TermsDialog(store,dictionary);self.addCleanup(dialog.close);dialog.select('urlaub')
   self.assertIn('in Reserve',dialog.state.detail.text());self.assertEqual(dialog.new_term.width(),320);self.assertGreaterEqual(dialog.minimumWidth(),1000);self.assertTrue(dialog.table.verticalHeader().isHidden())
   terms=['Pause',*[term for term in dialog.ordered_terms if term!='Pause']];store.reorder('Urlaub',terms)
   restored=TermsStore(store.path);planned=SearchExpansionPlanner(store=restored,dictionary=dictionary).plan(NasQuery(text='Urlaub',expand=True));self.assertEqual(planned[1].related_word,'Pause')
   store.add('Urlaub','Sonderurlaub');store.add('Urlaub','Ruhezeit');self.assertEqual(store.entry('Urlaub')['added'][0],'Ruhezeit')
 def test_binding_size_keeps_all_columns_and_actions_visible(self):
  from PySide6.QtCore import Qt
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');store.add('Urlaub','Reise');store.add('ZOR','Zor 2001');store.add('ZOR','Sonderedition');dictionary=Thesaurus(Path(folder)/'dict.txt');dictionary.lookup={'urlaub':['Ferien','Auszeit']}
   dialog=TermsDialog(store,dictionary);self.addCleanup(dialog.close);dialog.resize(1180,720);dialog.show();dialog.select('zor');dialog.select('urlaub')
   for _ in range(8):self.app.processEvents()
   table=dialog.table;header=table.horizontalHeader();self.assertLessEqual(header.length(),table.viewport().width())
   self.assertGreater(table.height(),300);self.assertLess(dialog.splitter.sizes()[0],400)
   for column in range(table.columnCount()):self.assertGreaterEqual(table.columnWidth(column),header.fontMetrics().horizontalAdvance(table.horizontalHeaderItem(column).text())+16)
   # Auftrag 44 B (Entwurf 0510b): Spalten Begriff, Treffer zuletzt, Zustand; „Entfernen“ für eigene Begriffe
   # steht im Rechtsklick, keine Aktionsspalte und keine Zellwidgets mehr.
   self.assertEqual([table.horizontalHeaderItem(column).text() for column in range(table.columnCount())],['Begriff','Treffer zuletzt','Zustand'])
   for row in range(table.rowCount()):
    for column in range(table.columnCount()):self.assertIsNone(table.cellWidget(row,column))
   self.assertEqual([dialog.term_at(row) for row in range(table.rowCount()) if dialog.term_at(row)[0]],[('Reise','own'),('Ferien','meaning'),('Auszeit','meaning')])

 def test_settings_owner_reuses_nonmodal_front_window(self):
  from document_search.ui.main.auxiliary_windows import AuxiliaryWindows,AuxiliaryWindowsControls
  from dataclasses import fields
  from unittest.mock import Mock
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');dictionary=Thesaurus(Path(folder)/'dict.txt');dictionary.lookup={'urlaub':['Ferien']}
   host=QDialog();self.addCleanup(host.close);host.show();runtime=SimpleNamespace(related=store,dictionary=dictionary)
   values={field.name:Mock() for field in fields(AuxiliaryWindowsControls)};values['dialog_parent']=host
   owner=AuxiliaryWindows(AuxiliaryWindowsControls(**values),dialogs=None,runtime=runtime,tasks=None)
   first=owner.manage_related_terms(parent=host);second=owner.manage_related_terms(parent=host);self.addCleanup(first.close)
   self.app.processEvents();self.assertIs(first,second);self.assertIs(first.parentWidget(),host);self.assertFalse(first.isModal());self.assertTrue(first.isVisible());self.assertTrue(first.isActiveWindow())

if __name__=='__main__':unittest.main()
