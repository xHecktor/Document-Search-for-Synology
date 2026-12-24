"""Synthetic credential overview and staged storage scan diagnostics."""
import threading,unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from document_search.i18n import using_region
from document_search.config.settings import Config
from document_search.ui.dialogs import SettingsDialog
from document_search.auth.credential_metadata import CredentialMetadata,namespace
from document_search.drive.inventory import ShareInventory
from tests.test_share_inventory import Service

class Settings0398Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_metadata_dates_and_all_rows_in_fixed_scrollable_table(self):
  self.enterContext(using_region("de_DE"))
  cfg=Config(dsm_url='https://nas.example.invalid',username='synthetic');d=SettingsDialog(cfg);self.addCleanup(d.close)
  scope=namespace('https://other.example.invalid','example')
  entries=[CredentialMetadata(scope+'/'+str(n),1,'password','https://other.example.invalid','account-'+str(n),created='2026-11-08T12:00:00+00:00') for n in range(8)]
  d.credentials.show_entries(entries+[entries[0]])
  table=d.credentials.other_table;self.assertEqual(table.rowCount(),8);self.assertIn('08.11.2026',table.item(0,3).text());self.assertNotEqual(table.item(0,1).text(),table.item(1,1).text())
  d.show();d.tabs.set_page('connection');self.app.processEvents()
  height=table.height()
  self.assertGreater(table.verticalScrollBar().maximum(),0)
  table.scrollToBottom();self.assertEqual(table.verticalScrollBar().value(),table.verticalScrollBar().maximum())
  d.credentials.show_entries(entries[:1])
  self.assertEqual(table.rowCount(),1)
  self.assertEqual(table.height(),height)
 def test_scan_publishes_before_slow_home_step_and_logs_each_duration(self):
  service=Service();updates=[];events=[]
  def folders(*args):
   self.assertEqual(len(updates),2)
   return dict(folders=(dict(path='/home/Drive'),),next_offset=None)
  service.folders=folders
  with patch('document_search.diagnostics.event',side_effect=lambda name,**data:events.append((name,data))):
   inventory=ShareInventory();final=inventory.refresh(service,threading.Event(),local_discover=lambda:(),updated=updates.append)
  self.assertEqual(len(updates),3);self.assertEqual(len(final.shares),2)
  self.assertEqual({data['kind'] for name,data in events if name=='storage_scan'},{'shares','home','index','status','total'})
  self.assertTrue(all(data['elapsed_ms']>=0 for _,data in events));self.assertIs(inventory.snapshot,final)
