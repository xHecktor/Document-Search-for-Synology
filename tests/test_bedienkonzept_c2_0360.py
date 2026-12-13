"""Engine-specific language evidence and persisted processing defaults."""
from dataclasses import replace
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt
from document_search.config.settings import Config
from document_search.errors import ConfigurationError
from document_search.external_tools import ToolInfo
from document_search.ocr.languages import languages
from document_search.ui.ocr_languages import OcrLanguages
from tests import test_ui as fixture


class ProcessingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=fixture.QApplication.instance() or fixture.QApplication([])
    wait=fixture.UiTests.wait
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown

    def test_other_engines_installation_cannot_supply_selected_engine_proof(self):
        states={'tesseract':ToolInfo('tesseract',True,languages=('deu','fra'),functional=True,ready_languages=('deu','fra')),
                'paddleocr':ToolInfo('paddleocr',True,languages=('deu','eng'),functional=True,ready_languages=('deu','eng'))}
        tess={row.code:row for row in languages('tesseract',states,'deu+eng')}
        paddle={row.code:row for row in languages('paddleocr',states,'deu+eng')}
        self.assertFalse(tess['eng'].installed);self.assertFalse(tess['eng'].ready)
        self.assertFalse(paddle['fra'].installed);self.assertFalse(paddle['fra'].ready)
        self.assertNotIn('ady',tess);self.assertIn('ady',paddle)

    def test_visible_engine_groups_installed_only_and_saved_missing_values_survive(self):
        states={'tesseract':ToolInfo('tesseract',True,languages=('deu','fra')),
                'paddleocr':ToolInfo('paddleocr',True,languages=('deu','eng'))}
        picker=OcrLanguages('deu+custom',engine='tesseract',states=states)
        self.addCleanup(picker.close)
        def codes():return [picker.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(picker.list.count())]
        self.assertEqual(set(codes()),{'deu','fra','custom'})
        picker.set_engine('paddleocr');self.assertEqual(set(codes()),{'deu','eng','custom'})
        picker.set_engine('auto')
        headers=[picker.list.item(i) for i in range(picker.list.count()) if not picker.list.item(i).data(Qt.ItemDataRole.UserRole)]
        self.assertEqual([row.text() for row in headers],['PaddleOCR','Tesseract'])
        self.assertTrue(all(not row.flags()&Qt.ItemFlag.ItemIsSelectable for row in headers))
        self.assertEqual(picker.text(),'deu+custom')
        custom=next(picker.list.item(i) for i in range(picker.list.count()) if picker.list.item(i).data(Qt.ItemDataRole.UserRole)=='custom')
        custom.setCheckState(Qt.CheckState.Unchecked);self.assertEqual(picker.text(),'deu')
        picker.set_engine('abbyy');self.assertIn('Hot Folder task',picker.hint.text())
        self.assertTrue(picker.manage.isHidden())

    def test_mode_help_options_external_preferences_and_model_link(self):
        from document_search.ui.dialogs import SettingsDialog
        dialog=SettingsDialog(self.window.config,self.window);self.addCleanup(dialog.close)
        dialog.tabs.set_page('processing');dialog.show();self.app.processEvents()
        self.assertTrue(dialog.ocr_mode_help.isVisible())
        dialog.ocr_default_mode.setCurrentIndex(dialog.ocr_default_mode.findData('redo'))
        self.assertIn('redo mode',dialog.ocr_mode_help.text());self.assertFalse(dialog.ocr_deskew.isEnabled())
        self.assertFalse(dialog.ocr_pdfa.isEnabled())
        dialog.external_ocr_directory.setText('C:/Synthetisch/Austausch')
        dialog.external_ocr_structure.setCurrentIndex(dialog.external_ocr_structure.findData('flat'))
        config=dialog.collect();self.assertEqual(config.external_ocr_directory,'C:/Synthetisch/Austausch')
        self.assertEqual(config.external_ocr_structure,'flat')
        self.assertEqual(Config.from_settings(config.to_settings()),config)
        with patch.object(self.window.tool_updates,'manage_languages') as manage:
            dialog.ocr_engine.setCurrentIndex(dialog.ocr_engine.findData('paddleocr'))
            dialog.ocr_languages.manage.click();manage.assert_called_once_with('paddleocr',parent=dialog)
        self.assertEqual(dialog.ocr_engine.findData('abbyy'),-1)
        self.assertEqual(Config.from_settings({'ocr_engine':'abbyy'}).ocr_engine,'auto')
        self.assertEqual(self.window.config.external_ocr_directory,'')

    def test_external_default_migration_and_path_validation(self):
        config=Config.from_settings({'ocr_languages':'deu+custom','ocr_default_mode':'redo'})
        self.assertEqual(config.external_ocr_directory,'');self.assertEqual(config.external_ocr_structure,'preserve')
        self.assertEqual(config.ocr_languages,'deu+custom');self.assertEqual(config.ocr_default_mode,'redo')
        with self.assertRaises(ConfigurationError):Config.from_settings({'external_ocr_directory':'../untrusted'})
        with self.assertRaises(ConfigurationError):Config.from_settings({'external_ocr_structure':'invalid'})
