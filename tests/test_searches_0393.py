import tempfile,unittest
from pathlib import Path
from dataclasses import replace
from PySide6.QtWidgets import QApplication
from document_search.config.saved_searches import SavedSearches
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.search.suggestions import SearchHistory,history_filter_description
from document_search.ui.searches_page import filter_chips,SearchesPage
from document_search.ui.history_presentation import history_identity,unique_entries

class SearchTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_filter_values_are_localized_and_expansion_is_visible(self):
  from document_search.search.filter_display import CHOICES,filter_value
  for key,values in CHOICES.items():
   for value,label in values.items():self.assertEqual(filter_value(key,value),label)
  filters=ResultFilters(kind='files',match_source='name');description=history_filter_description(filters.to_dict());self.assertIn('Treffertyp: Dateien',description);self.assertIn('Trefferquelle: Dateiname',description)
  entry={'schema':2,'nas_query':NasQuery(text='synthetic',expand=True).to_dict(),'result_filters':filters.to_dict()};self.assertIn('Ähnliche Begriffe',filter_chips(entry));self.assertNotEqual(history_identity(entry),history_identity(dict(entry,nas_query=replace(NasQuery.from_dict(entry['nas_query']),expand=False).to_dict())))
 def test_saved_usage_is_counted_once_and_completion_records_hits(self):
  with tempfile.TemporaryDirectory() as folder:
   saved=SavedSearches(Path(folder)/'saved.json');saved.save_query('Synthetic',NasQuery(text='synthetic'),ResultFilters());saved.record_use('Synthetic');saved.record_use('Synthetic',75,increment=False);meta=saved.documents()['Synthetic']['metadata'];self.assertEqual(meta['used_count'],1);self.assertEqual(meta['hit_count'],75);self.assertTrue(meta['last_used_at'])
 def test_fresh_columns_fit_bold_headers_and_keep_numeric_alignment(self):
  from PySide6.QtGui import QFont,QFontMetrics
  from PySide6.QtCore import Qt
  with tempfile.TemporaryDirectory() as folder:
   saved=SavedSearches(Path(folder)/'saved.json');saved.save_query('Synthetic',NasQuery(text='synthetic'),ResultFilters());saved.record_use('Synthetic',75)
   page=SearchesPage(saved,None);self.addCleanup(page.close);page.resize(1180,720);page.show();page.table.column_layout().reset()
   for _ in range(8):self.app.processEvents()
   header=page.table.horizontalHeader();font=QFont(header.font());font.setWeight(QFont.Weight.DemiBold);metrics=QFontMetrics(font)
   for column in (2,3,4):self.assertGreaterEqual(page.table.columnWidth(column),metrics.horizontalAdvance(page.table.horizontalHeaderItem(column).text())+22)
   self.assertEqual(page.table.columnWidth(0),44)
   self.assertEqual(page.table.kit_alignment(2)&Qt.AlignmentFlag.AlignHorizontal_Mask,Qt.AlignmentFlag.AlignRight)
   history=SearchHistory(Path(folder)/'history.json');history.add_query(NasQuery(text='synthetic'),ResultFilters());recent=SearchesPage(saved,history,is_history=True);self.addCleanup(recent.close);recent.resize(1180,720);recent.show();recent.table.column_layout().reset()
   for _ in range(8):self.app.processEvents()
   self.assertEqual(recent.table.columnWidth(0),44)
 def test_saved_missing_usage_cells_are_filled_from_matching_history(self):
  from PySide6.QtCore import Qt
  from document_search.ui.kit import ChipDelegate
  with tempfile.TemporaryDirectory() as folder:
   saved=SavedSearches(Path(folder)/'saved.json');query=NasQuery(text='synthetic');filters=ResultFilters();saved.save_query('Synthetic',query,filters);saved.record_use('Synthetic')
   history=SearchHistory(Path(folder)/'history.json');identity=history.add_query(query,filters);history.set_count(identity,75)
   page=SearchesPage(saved,history);self.addCleanup(page.close)
   self.assertTrue(page.table.item(0,3).text());self.assertEqual(page.table.item(0,4).text(),'75')
   self.assertIsInstance(page.table.itemDelegateForColumn(1),ChipDelegate)
   self.assertIsNone(page.table.cellWidget(0,1))
 def test_source_column_uses_only_visible_filtered_rows(self):
  with tempfile.TemporaryDirectory() as folder:
   saved=SavedSearches(Path(folder)/'saved.json');saved.save_query('Only this',NasQuery(text='synthetic'),ResultFilters(),include_drive_shared=True);saved.save_query('Other',NasQuery(text='other'),ResultFilters(),include_drive_shared=False)
   page=SearchesPage(saved,None);self.addCleanup(page.close);self.assertEqual(page.table.columnCount(),6);page.search.setText('Only this');self.assertEqual(page.table.columnCount(),5)

if __name__=='__main__':unittest.main()
