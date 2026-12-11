import unittest
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.mapping_dialog import MappingDialog
from document_search.drive.windows_shares import Connection
class MappingHeight0402(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_height_and_connected_action(self):
        settings=SettingsDialog(Config());self.addCleanup(settings.close)
        dialog=MappingDialog(settings,'/home',r'\\nas.invalid\home','SMB');self.addCleanup(dialog.close)
        dialog.show()
        for _ in range(4):self.app.processEvents()
        self.assertGreaterEqual(dialog.tree.height(),288);self.assertLess(dialog.height(),500)
        dialog.connection_identifier=7
        dialog.completed(7,'mapping_connections',('/home',(Connection(r'\\nas.invalid\home','U:'),)))
        self.assertEqual(dialog.connect_button.text(),'Netzwerkfreigaben …')
        self.assertEqual(dialog.tree.columnCount(),2)
