import unittest
from PySide6.QtWidgets import QApplication,QLabel
from PySide6.QtCore import QSize
from document_search.storage_status import STATUSES,UNKNOWN,AVAILABILITY_FILTERS,AVAILABILITY_ICONS,details_status_text,storage_status
from document_search.drive.paths import ResolvedPath,Availability
from document_search.search.models import SearchHit
from document_search.search.result_filters import ResultFilters
from document_search.ui.storage_icons import StorageLegend
from document_search.ui.result_filter_panel import ResultFilterPanel
from tests.test_native_storage_0272 import cloud

class StorageWordsTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_words_match_filter_legend_tooltip_and_details_for_every_state(self):
  hit=SearchHit('Synthetic.pdf','/synthetic/Synthetic.pdf','',False)
  paths={'online_cloud':ResolvedPath('synthetic',True,Availability.ONLINE),'local_available':ResolvedPath('synthetic',True,native_storage=cloud()),'synology_pinned':ResolvedPath('synthetic',True),'smb_network':ResolvedPath('synthetic',False,smb_verified=True),'app_cache':ResolvedPath('synthetic',True,Availability.CACHED),'unknown':ResolvedPath('synthetic',True,Availability.UNKNOWN)}
  panel=ResultFilterPanel(None);legend=StorageLegend();self.addCleanup(panel.close);self.addCleanup(legend.close)
  captions=[label.text() for label in legend.findChildren(QLabel)]
  self.assertEqual(len(panel.availability.checkboxes),6)
  for state,path in paths.items():
   status=storage_status(path,hit) or UNKNOWN;key={'online_cloud':'online','smb_network':'smb'}.get(state,state)
   self.assertEqual(panel.availability.checkboxes[key].text(),status.text)
   self.assertTrue(details_status_text(path,hit).startswith(status.text));self.assertTrue(status.tooltip.startswith(status.text))
   self.assertTrue(any(text.startswith(status.text+'\n') for text in captions))
   self.assertEqual(panel.availability.checkboxes[key].icon().isNull(),state=='unknown')
   self.assertEqual(panel.availability.checkboxes[key].iconSize(),QSize(16,16))
  for old in ('nas','browser'):self.assertEqual(ResultFilters.from_dict({'availability':old}).availability,'online')
  self.assertIn('kein lokaler Ordner zugeordnet',details_status_text(None,hit))
  self.assertIn('Platzhalter von Synology Drive',details_status_text(paths['online_cloud'],hit))
