"""New job defaults use the existing settings page and preserve selections."""
from dataclasses import replace
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.ocr_languages import OcrLanguages
from document_search.external_tools import ToolInfo
from tests import test_ui as fixture


class OcrSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    def test_options_and_visibility_follow_engine_without_changing_languages(self):
        w=self.window;cfg=replace(w.config,ocr_languages='deu+fra+custom',ocr_rotate_pages=False,ocr_deskew=True)
        dialog=SettingsDialog(cfg,w);dialog.tabs.set_page('processing');dialog.show();self.app.processEvents()
        try:
            from document_search.ui.kit import Section
            groups={x.title_label.text() for x in dialog.findChildren(Section)}
            self.assertIn('Text recognition',groups);self.assertNotIn('ABBYY Hot Folder vorbereiten',groups)
            self.assertEqual(dialog.collect(),cfg);self.assertFalse(dialog.ocr_pdfa.isEnabled())
            dialog.ocr_engine.setCurrentIndex(dialog.ocr_engine.findData('paddleocr'));self.app.processEvents()
            self.assertTrue(dialog.ocr_fallback.isVisible());self.assertEqual(dialog.ocr_languages.text(),cfg.ocr_languages)
            self.assertEqual(dialog.ocr_engine.findData('abbyy'),-1)
            dialog.ocr_engine.setCurrentIndex(dialog.ocr_engine.findData('tesseract'));self.app.processEvents()
            self.assertTrue(dialog.ocr_rotate_pages.isEnabled());self.assertEqual(dialog.ocr_languages.text(),cfg.ocr_languages)
            w.tool_updates.ghostscript_ready=True;w.tool_updates.changed.emit();self.app.processEvents()
            self.assertTrue(dialog.ocr_pdfa.isEnabled())
            dialog.ocr_pdfa.setChecked(True);self.assertTrue(dialog.collect().ocr_pdfa)
        finally:dialog.close()
    def test_checked_but_unsaved_ghostscript_decides_about_pdfa(self):
        w=self.window;dialog=SettingsDialog(w.config,w);dialog.tabs.set_page('processing');dialog.show();self.app.processEvents()
        try:
            self.assertFalse(dialog.ocr_pdfa.isEnabled())
            dialog.draft_program_states['ghostscript']=(dialog.processing_config(),ToolInfo('ghostscript',True,functional=True))
            dialog.refresh_ocr_options();self.assertTrue(dialog.ocr_pdfa.isEnabled())
            other=replace(dialog.processing_config(),ghostscript_executable='C:/Synthetisch/gs.exe')
            dialog.draft_program_states['ghostscript']=(other,ToolInfo('ghostscript',True,functional=True))
            dialog.refresh_ocr_options();self.assertFalse(dialog.ocr_pdfa.isEnabled())
        finally:dialog.close()
    def test_automatic_model_folder_shows_actual_reported_path_and_custom_changes_recheck(self):
        w=self.window;dialog=SettingsDialog(w.config,w)
        try:
            dialog.show_program_path('tesseract',ToolInfo('tesseract',checks=(('Modellordner','C:/Synthetisch/tessdata'),)))
            self.assertIn('Detected automatically',dialog.tessdata_status.text());self.assertIn('C:/Synthetisch/tessdata',dialog.tessdata_status.text())
            with patch.object(w.tool_updates,'check_function') as check:
                dialog.ocr_tessdata.setText('C:/Synthetisch/eigene-modelle');dialog.ocr_tessdata.editingFinished.emit()
                check.assert_called_once();self.assertEqual(check.call_args.args[1].ocr_tessdata,'C:/Synthetisch/eigene-modelle')
        finally:dialog.close()
    def test_language_union_reports_actual_ready_engines_without_installing(self):
        states={'paddleocr':ToolInfo('paddleocr',True,functional=True,languages=('deu','eng','fra'),ready_languages=('deu','eng','fra')),
                'tesseract':ToolInfo('tesseract',True,functional=True,languages=('deu','rus'),ready_languages=('deu','rus'))}
        with patch('document_search.tool_processes.run') as run:
            picker=OcrLanguages('deu+custom',states=states)
            texts=[picker.list.item(i).text() for i in range(picker.list.count())]
            self.assertIn('French',texts)
            self.assertIn('PaddleOCR',texts);self.assertIn('Tesseract',texts)
            self.assertIn('German',texts);self.assertIn('German',texts)
            picker.set_engine('abbyy');picker.set_engine('paddleocr');self.assertEqual(picker.text(),'deu+custom');run.assert_not_called()
            picker.close()
