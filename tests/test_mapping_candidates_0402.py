"""Known roots drive the wizard; folder names alone never imply a mapping."""
import unittest
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.drive.paths import PathMapping
from document_search.drive.discovery import LocalLocation
from document_search.drive.windows_shares import Connection
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.mapping_dialog import MappingDialog

class MappingCandidates0402(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_prefill_and_existing_row(self):
        settings=SettingsDialog(Config());self.addCleanup(settings.close)
        settings.mappings.rowCount()
        settings.local_locations=(LocalLocation(r'D:\Drive','local','synthetic',share_prefix='/home/Drive'),)
        dialog=MappingDialog(settings,'/home/Drive/Docs');self.addCleanup(dialog.close)
        self.assertEqual(dialog.kind.currentData(),'Lokal');self.assertEqual(dialog.root.text(),r'D:\Drive\Docs')
        dialog._network_rows=(Connection(r'\\nas.invalid\home','U:'),);dialog.prefill()
        self.assertEqual(dialog.kind.currentData(),'Lokal');self.assertIn('U:',dialog.kind.itemText(1))
        dialog.prefix.setText('/home/Photos')
        self.assertEqual(dialog.kind.currentData(),'SMB');self.assertEqual(dialog.root.text(),r'\\nas.invalid\home\Photos')
        dialog.prefix.setText('/unknown')
        self.assertEqual(dialog.kind.currentData(),'Lokal');self.assertEqual(dialog.root.text(),'');self.assertTrue(dialog.connection_row.is_visible());self.assertTrue(dialog.connect_button.isHidden(),'Teil R9: nur ein Knopf „Ordner auswählen …“')
        settings.add_mapping('/known',r'D:\Known','Lokal');dialog.prefix.setText('/known')
        self.assertEqual(dialog.windowTitle(),'Speicherort bearbeiten');self.assertIsNotNone(dialog.existing_row)
        self.assertEqual(dialog.root.text(),r'D:\Known')
