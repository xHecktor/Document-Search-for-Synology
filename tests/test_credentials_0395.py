import unittest
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.auth.credential_metadata import describe,namespace
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.kit import ActionDelegate

class CredentialOverviewTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_current_session_and_device_are_the_only_hidden_app_entries(self):
  cfg=Config(dsm_url='https://nas.example.invalid:5001',username='Synthetic');scope=namespace(cfg.dsm_url,cfg.username)
  targets=((scope+'/session',''),(scope+'/device',''),('synology-document-search-labor',cfg.dsm_url+'|Synthetic|passwort'),(cfg.dsm_url+'|Synthetic|geraet@synology-document-search-labor',''))
  entries=[describe(target,1,user,'',current=cfg) for target,user in targets]
  self.assertIsNone(describe('ForeignProgram/token',1,'','','',current=cfg))
  dialog=SettingsDialog(cfg);self.addCleanup(dialog.close);panel=dialog.credentials;panel.show_entries(entries)
  self.assertEqual(panel.other_table.rowCount(),2);self.assertFalse(panel.other_section.isHidden());self.assertFalse(panel.legacy_notice.isHidden())
  self.assertEqual([panel.other_table.item(row,3).text() for row in range(2)],['Unbekannt']*2)
  self.assertEqual({items[0].target for key,items in panel.other_groups},{target for target,user in targets[2:]})
  self.assertIsInstance(panel.other_table.itemDelegateForColumn(5),ActionDelegate);self.assertTrue(panel.other_table.itemDelegateForColumn(5).danger)
  panel.show_entries([]);self.assertFalse(panel.other_section.isHidden());self.assertFalse(panel.empty.isHidden());self.assertTrue(panel.other_table.isHidden())
