"""Package scope, tab switching and protection of shared runtime foundations."""
from dataclasses import replace
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox
from document_search.ocr.model_inventory import ModelLanguage,packages
from document_search.ocr.paddle_families import FAMILIES,DETECTOR
from tests import test_ui as fixture


class ModelWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=fixture.QApplication.instance() or fixture.QApplication([])
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    wait=fixture.UiTests.wait

    def rows(self):
        return tuple(ModelLanguage(code,name,True,True,True,True,shared=True,family='latin',path='C:/Synthetisch/Modelle/Latin',version='a'*40)
            for code,name in (('deu','Deutsch'),('eng','Englisch'),('fra','Französisch')))

    def test_one_package_row_can_expand_languages_and_actions_use_package_key(self):
        from document_search.ui.ocr_models_dialog import OcrModelsDialog
        w=self.window
        with patch.object(w.tool_updates,'inventory_models',side_effect=lambda key,cb:(cb(self.rows()),None)[1]):
            dialog=OcrModelsDialog(w,'paddleocr',w);self.addCleanup(dialog.close)
            dialog.show();self.app.processEvents()
            self.assertEqual(dialog.tabs.count(),2);self.assertEqual(dialog.tabs.currentIndex(),1)
            self.assertEqual(dialog.model.rowCount(),1)
            self.assertEqual(dialog.model.rows[0].languages,(('deu','Deutsch'),('eng','Englisch'),('fra','Französisch')))
            dialog.table.selectRow(0);dialog.package_languages.click();self.app.processEvents()
            self.assertTrue(dialog.package_details.isVisible());self.assertIn('Französisch',dialog.package_details.toPlainText())
            self.assertIn('C:/Synthetisch/Modelle/Latin',dialog.selection_details.path())
            self.assertIn('Model commit: '+12*'a',dialog.selection_details.path())
            self.assertTrue(dialog.foundations.isVisible())
            with patch.object(w.tool_updates,'remove_language') as remove,patch.object(w.tool_updates,'uninstall') as uninstall,patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes) as question:
                dialog.row_action(dialog.proxy.index(0,dialog.model.action_column));remove.assert_called_once_with('paddleocr','latin');uninstall.assert_not_called()
                self.assertIn('currently selected',question.call_args.args[2]);self.assertNotIn('deu',question.call_args.args[2])

    def test_late_inventory_from_previous_tab_does_not_replace_current_tab(self):
        from document_search.ui.ocr_models_dialog import OcrModelsDialog
        w=self.window;callbacks={}
        # No worker is needed: capture delayed read completions independently.
        def inventory(key,callback):callbacks[key]=callback;return None
        with patch.object(w.tool_updates,'inventory_models',side_effect=inventory):
            dialog=OcrModelsDialog(w,'tesseract',w);self.addCleanup(dialog.close)
            dialog.tabs.setCurrentIndex(1)
            callbacks['paddleocr'](self.rows());callbacks['tesseract']((ModelLanguage('ita','Italienisch'),))
            self.assertEqual(dialog.key,'paddleocr');self.assertEqual(dialog.model.rowCount(),1)
            self.assertEqual(dialog.model.rows[0].family,'latin')

    def test_last_recognition_package_can_be_removed_without_removing_runtime(self):
        from tests.test_paddle_runtime_278 import RuntimeTests
        from document_search.ocr.paddle_runtime import remove_family,json_read,specs_from
        from document_search.ocr.paddle_checks import installed_keys
        case=RuntimeTests();case.setUp();self.addCleanup(case.doCleanups)
        case.provider.execute(case.plan(),case.event);root=case.provider.active_root()
        before=(root/'models'/DETECTOR/'inference.pdiparams').read_bytes()
        remove_family(case.provider,'latin',case.event)
        self.assertTrue(root.is_dir());self.assertFalse((root/'models'/FAMILIES['latin'].model).exists())
        self.assertEqual((root/'models'/DETECTOR/'inference.pdiparams').read_bytes(),before)
        self.assertEqual(installed_keys(specs_from(json_read(root/'installed.json')['models'])),())
        info=case.provider.probe(case.event,updates=False)
        self.assertTrue(info.installed);self.assertFalse(info.functional)
        self.assertEqual(info.languages,());self.assertEqual(info.state,'language_pack_missing')
