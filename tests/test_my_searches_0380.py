import tempfile
from pathlib import Path
import unittest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from document_search.config.saved_searches import SavedSearches
from document_search.search.suggestions import SearchHistory
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.ui.saved_search_dialog import SavedSearchDialog
from document_search.ui.history_presentation import unique_entries

class MySearchTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_parallel_columns_missing_dates_and_rename_action(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);saved=SavedSearches(root/'saved.json');history=SearchHistory(root/'history.json')
   saved.save_query('Alt',NasQuery(text='Alt'),ResultFilters());saved.save_query('Neu',NasQuery(text='Neu'),ResultFilters());saved.record_use('Neu',37)
   dialog=SavedSearchDialog(saved,NasQuery(text='Neu'),ResultFilters(),history=history);self.addCleanup(dialog.close);dialog.show();self.app.processEvents()
   headings=lambda table:[table.horizontalHeaderItem(i).text() for i in range(5)]
   self.assertEqual(headings(dialog.table)[2:],headings(dialog.history_page.table)[2:])
   self.assertEqual(dialog.table.item(0,1).text(),'Neu');self.assertEqual(dialog.table.item(1,3).text(),'')
   self.assertTrue(dialog.table.item(0,0).data(__import__('document_search.ui.searches_page',fromlist=['STAR_ROLE']).STAR_ROLE));self.assertEqual(dialog.table.item(0,0).toolTip(),'Nicht mehr merken');self.assertEqual(dialog.table.item(0,4).text(),'37')
   from unittest.mock import patch
   dialog.table.setCurrentRow(0)
   with patch('document_search.ui.field_dialog.FieldDialog.getText',return_value=('Neuer Name',True)):dialog.rename()
   self.assertIn('Neuer Name',saved.documents());self.assertNotIn('Neu',saved.documents())
   self.assertEqual([b.text() for b in dialog.buttons][-2:],[b.text() for b in dialog.history_page.buttons][-2:])
 def test_duplicate_names_merge_for_equal_query_and_filters_without_deleting_originals(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);saved=SavedSearches(root/'saved.json');history=SearchHistory(root/'history.json')
   for name in ('A','B'):saved.save_query(name,NasQuery(text='Rechnung'),ResultFilters())
   dialog=SavedSearchDialog(saved,NasQuery(text='Rechnung'),ResultFilters(),history=history);self.addCleanup(dialog.close)
   self.assertEqual(dialog.table.rowCount(),1);self.assertEqual(len(saved.documents()),2)
   base={'schema':2,'nas_query':NasQuery(text='Rechnung').to_dict(),'result_filters':ResultFilters().to_dict(),'created_at':'2026-01-01T10:00:00+00:00','hit_count':2,'options':{'include_drive_shared':False}}
   newer=dict(base,last_used_at='2026-02-01T10:00:00+00:00',hit_count=37,options={'include_drive_shared':True})
   self.assertEqual(unique_entries([base,newer]),[newer,base])
   same_source=dict(newer,options=base['options']);self.assertEqual(unique_entries([base,same_source]),[same_source])
