"""21g: settings remain editable and inventory omits DSM system folders."""
import unittest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.external_tools import ToolInfo
from document_search.ui.dialogs import SettingsDialog
from document_search.drive.inventory import InventorySnapshot
from tests.main_parts_fixture import composition

class Settings0397Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])

    def test_language_uncheck_roundtrip_and_model_refresh(self):
        owner=composition(self)
        owner.tool_updates.states['tesseract']=ToolInfo('tesseract',True,languages=('deu','eng'),ready_languages=('deu','eng'))
        dialog=SettingsDialog(Config(ocr_engine='tesseract',ocr_languages='deu+eng'),owner)
        dialog.ocr_languages.button.setChecked(True)
        self.assertFalse(dialog.ocr_languages.plain)
        item=next(dialog.ocr_languages.list.item(i) for i in range(dialog.ocr_languages.list.count()) if dialog.ocr_languages.list.item(i).data(Qt.ItemDataRole.UserRole)=='eng')
        item.setCheckState(Qt.CheckState.Unchecked)
        saved=Config.from_settings(dialog.collect_values());dialog.config=saved;dialog.close()
        reopened=SettingsDialog(saved,owner)
        self.assertEqual(reopened.ocr_languages.text(),'deu')
        owner.tool_updates.states['tesseract']=ToolInfo('tesseract',True,languages=('deu','fra'))
        owner.tool_updates.changed.emit()
        codes=[reopened.ocr_languages.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(reopened.ocr_languages.list.count())]
        self.assertIn('fra',codes);self.assertNotIn('eng',codes)
        reopened.close()

    def test_system_folders_not_offered_and_state_column_fits(self):
        dialog=SettingsDialog(Config())
        dialog.apply_inventory(InventorySnapshot(tuple(dict(path=p,status='Neu erkannt') for p in ('/team','/home/#recycle','/home/@eaDir')),(),False))
        dialog.tabs.set_page('storage');dialog.resize(1180,800);dialog.show();self.app.processEvents()
        self.assertEqual(dialog.mappings.rowCount(),1)
        for _ in range(5):self.app.processEvents()
        width=dialog.mappings.column_layout().content_width(3,limit=False)
        self.assertGreaterEqual(dialog.mappings.columnWidth(3),width)
        self.assertTrue(dialog.mappings.isColumnHidden(4))
        dialog.close()
