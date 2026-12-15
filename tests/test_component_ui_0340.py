"""Actual Qt routes with fake package backends, no system modifications."""
from dataclasses import replace
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock,patch
from document_search.tool_messages import message_text
from PySide6.QtCore import Qt,QRect
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication,QMessageBox,QSplitter,QDialog
from document_search.ui.message_dialog import MessageBox as QMessageBox
from document_search.config.settings import Config
from document_search.external_tools import ToolCatalog,ToolInfo,ToolPlan
from document_search.component_lifecycle import RemovalPlan
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.ocr_languages import OcrLanguages
from document_search.ui.pdf_audit_dialog import PdfAuditDialog
from tests import test_ui as fixture


class ComponentUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    def setUp(self):fixture.UiTests.setUp(self)
    def tearDown(self):
        self.window.tool_updates.cancel();self.wait(lambda:not self.window.tool_updates.busy)
        fixture.UiTests.tearDown(self)

    def test_standard_advanced_groups_preserve_all_legacy_values_and_new_defaults(self):
        w=self.window
        config=replace(w.config,ocr_languages='deu+eng+fra',ocr_max_mb=321,ocr_timeout_seconds=456,ocr_fallback=True,ocr_default_mode='redo',ocr_tessdata='synthetic-model-directory',abbyy_hotfolder_input='synthetic-input',abbyy_hotfolder_output='synthetic-output')
        dialog=SettingsDialog(config,w);dialog.tabs.set_page('processing');dialog.show();self.app.processEvents()
        self.assertEqual(dialog.tabs.tabText(dialog.tabs.currentIndex()), 'Dokumentenverarbeitung')
        self.assertTrue(dialog.ocr_engine.isVisible());self.assertTrue(dialog.ocr_languages.isVisible())
        self.assertFalse(dialog.tesseract_executable.isVisible());self.assertTrue(dialog.ocr_max_mb.isVisible())
        self.assertEqual(dialog.collect(),config)
        self.app.processEvents()
        self.assertFalse(dialog.tesseract_executable.isVisible());self.assertTrue(dialog.ocr_max_mb.isVisible())
        dialog.tabs.set_page("programs")
        dialog.components.table.setCurrentCell(dialog.components.keys.index("tesseract"),0)
        self.app.processEvents()
        self.assertTrue(dialog.program_settings.views["tesseract_executable"].isVisible())
        self.assertEqual(dialog.collect(),config)
        dialog.close()

    def test_same_multiselect_retains_unsupported_language_and_does_not_install(self):
        picker=OcrLanguages('deu+eng+fra',engine='tesseract')
        with patch('document_search.tool_processes.run') as run:
            picker.set_engine('paddleocr',{'paddleocr':ToolInfo('paddleocr',True,languages=('deu','eng'),functional=True)})
            self.assertEqual(picker.text(),'deu+eng+fra')
            texts=[picker.list.item(i).text() for i in range(picker.list.count())]
            self.assertIn('French · Missing',texts)
            self.assertIn('German',texts)
            item=next(picker.list.item(i) for i in range(picker.list.count()) if picker.list.item(i).data(Qt.ItemDataRole.UserRole)=='fra')
            item.setCheckState(Qt.CheckState.Unchecked)
            self.assertEqual(picker.text(),'deu+eng')
            run.assert_not_called()
        picker.close()

    def test_components_have_four_columns_scroll_and_adjustable_splitters_at_large_font(self):
        original=self.app.font();self.addCleanup(self.app.setFont,original)
        font=QFont(original);font.setPointSize(14);self.app.setFont(font)
        w=self.window
        with patch('PySide6.QtGui.QScreen.availableGeometry',return_value=QRect(0,0,1280,800)):
            dialog=SettingsDialog(w.config,w)
        dialog.resize(1000,650);dialog.tabs.set_page('programs');dialog.show();self.app.processEvents()
        components=dialog.extra_components;components.table.setCurrentCell(components.keys.index("tesseract"),0);self.app.processEvents()
        self.assertEqual(components.table.columnCount(),4)
        self.assertEqual([components.table.horizontalHeaderItem(i).text() for i in range(4)],['Program','Installed','Available','Status'])
        self.assertIs(dialog.tabs.navigation.parentWidget(),dialog.tabs)
        self.assertEqual(components.splitter.orientation(),Qt.Orientation.Vertical)
        components.splitter.setSizes([120,220]);self.app.processEvents()
        self.assertGreater(components.table.verticalScrollBar().maximum(),0)
        self.assertGreaterEqual(components.table.height(),components.table.horizontalHeader().height()+3*32)
        self.assertLessEqual(dialog.height(),800)
        self.assertEqual(components.table.item(components.keys.index('tesseract'),2).text(),'Unknown')
        self.assertIn('Function check: Not confirmed',components.details.text())
        self.assertEqual(dialog.collect(),w.config);dialog.close()

    def test_first_install_language_choice_and_confirmation_precede_backend_and_save(self):
        w=self.window;done=Mock()
        info=ToolInfo('tesseract',False,status='Nicht installiert',action='Installieren')
        class Provider:
            def __init__(self,config):self.config=config
            def prepare(self,event):return ToolPlan(info,('synthetic-install',),self.config,'Nur simulierte Installation')
            def execute(self,plan,event,progress):
                done(self.config.ocr_languages)
                return ToolInfo('tesseract',True,'5.5.0','synthetic-tesseract',functional=True,settings=(('tesseract_executable','synthetic-tesseract'),))
        w.tool_updates.catalog=ToolCatalog(lambda:w.config,factories={'tesseract':Provider})
        with patch.object(w.tool_updates,'select_install_languages',return_value=None),patch.object(QMessageBox,'question') as question:
            w.tool_updates.request('tesseract');self.wait(lambda:not w.tool_updates.busy)
            done.assert_not_called();question.assert_not_called()
        with patch.object(w.tool_updates,'select_install_languages',return_value='deu+eng+fra'),patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            w.tool_updates.request('tesseract');self.wait(lambda:not w.tool_updates.busy)
        done.assert_called_once_with('deu+eng+fra');self.assertEqual(w.config.ocr_languages,'deu+eng+fra')
        self.assertEqual(w.config.tesseract_executable,'synthetic-tesseract')

    def test_active_engine_resets_only_when_removal_observes_absence_and_syncs_draft(self):
        w=self.window;w.config=replace(w.config,ocr_engine='tesseract',tesseract_executable='synthetic-tesseract')
        w.tool_updates.catalog=ToolCatalog(lambda:w.config,factories={'tesseract':lambda config:Mock(config=config)})
        dialog=SettingsDialog(w.config,w);w.settings_dialog=dialog
        info=ToolInfo('tesseract',True,'5.5.0','synthetic-tesseract',source='WinGet-Zuordnung',validated=True)
        plan=RemovalPlan(info,'winget',('synthetic-uninstall',),explanation='Simulierter Windows-Uninstaller')
        with patch('document_search.component_lifecycle.prepare_removal',return_value=plan),patch('document_search.component_lifecycle.execute_removal',return_value=replace(info,status='Deinstallation nicht bestätigt')) as remove,patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No):
            w.tool_updates.uninstall('tesseract');self.wait(lambda:not w.tool_updates.busy);remove.assert_not_called()
            self.assertEqual(w.config.ocr_engine,'tesseract')
        with patch('document_search.component_lifecycle.prepare_removal',return_value=plan),patch('document_search.component_lifecycle.execute_removal',return_value=ToolInfo('tesseract',False,status='Deinstalliert')),patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            w.tool_updates.uninstall('tesseract');self.wait(lambda:not w.tool_updates.busy)
        self.assertEqual(w.config.ocr_engine,'auto');self.assertEqual(w.config.tesseract_executable,'')
        self.assertEqual(dialog.ocr_engine.currentData(),'auto');self.assertEqual(dialog.collect(),w.config)
        self.assertIn('Automatic',message_text(w.tool_updates.states['tesseract'].message));dialog.close()

    def test_abbyy_settings_link_is_one_surface_and_no_ui_construction_launches_anything(self):
        w=self.window;dialog=SettingsDialog(w.config,w);w.settings_dialog=dialog;dialog.show()
        with patch('document_search.external.open_program') as launch,patch('document_search.external.open_url') as browser,patch('document_search.tool_processes.run') as process:
            dialog.tabs.set_page('programs');dialog.extra_components.table.setCurrentCell(dialog.extra_components.keys.index('abbyy'),0);self.app.processEvents()
            self.assertFalse(dialog.extra_components.abbyy_prepare.isVisible());self.assertTrue(dialog.extra_components.abbyy_tasks.isVisible())
            dialog.abbyy_hotfolder_input.setText('synthetic-input');dialog.abbyy_hotfolder_output.setText('synthetic-output')
            config=dialog.collect();self.assertEqual(config.abbyy_hotfolder_input,'synthetic-input')
            launch.assert_not_called();browser.assert_not_called();process.assert_not_called()
        dialog.close()

    def test_old_settings_roundtrip_and_pdf_job_default_preserve_config(self):
        config=Config.from_settings({'ocr_languages':'deu+eng','ocr_max_mb':77,'ocr_timeout_seconds':150})
        self.assertEqual(config.ocr_default_mode,'auto');self.assertEqual(Config.from_settings(config.to_settings()),config)
        w=self.window;w.config=replace(w.config,ocr_default_mode='redo',ocr_languages='deu+eng+fra')
        from PySide6.QtCore import QSettings
        root=Path(self.directory.name)
        dialog=PdfAuditDialog(root/'audit.sqlite',QSettings(str(root/'layout.ini'),QSettings.Format.IniFormat),w)
        self.assertIsInstance(dialog.ocr_language,OcrLanguages);self.assertEqual(dialog.ocr_mode.currentData(),'redo')
        dialog.ocr_engine.setCurrentIndex(dialog.ocr_engine.findData('paddleocr'))
        self.assertEqual(dialog.ocr_language.text(),'deu+eng+fra');self.assertEqual(w.config.ocr_languages,'deu+eng+fra');dialog.close()

    def test_draft_function_check_does_not_replace_global_proof_and_failure_never_turns_green(self):
        w=self.window
        baseline=ToolInfo('tesseract',True,'5.5.0','synthetic-original',languages=('deu','eng'),functional=True,validated=True)
        w.tool_updates.states['tesseract']=baseline
        class Provider:
            def __init__(self,config):self.config=config;self.call=Mock()
            def probe(self,event,**options):return replace(baseline,path=self.config.tesseract_executable or 'synthetic-auto-detected')
        w.tool_updates.catalog=ToolCatalog(lambda:w.config,factories={'tesseract':Provider})
        dialog=SettingsDialog(w.config,w);w.settings_dialog=dialog
        dialog.tesseract_executable.setText('synthetic-draft')
        from document_search.errors import ConfigurationError
        with patch('document_search.ocr.tool_selftest.tesseract_test',side_effect=ConfigurationError('Synthetischer Fehler')):
            dialog.check_program('tesseract');self.wait(lambda:not w.tool_updates.busy)
        self.assertIs(w.tool_updates.states['tesseract'],baseline)
        self.assertIn('Function check: Not confirmed',dialog.path_status['tesseract'].text())
        self.assertIn('failed',dialog.path_status['tesseract'].text())
        dialog.tesseract_executable.setText(w.config.tesseract_executable)
        self.assertNotIn('failed',dialog.path_status['tesseract'].text())
        with patch('document_search.ocr.tool_selftest.tesseract_test',side_effect=ConfigurationError('Synthetischer Fehler')):
            w.tool_updates.check_function('tesseract');self.wait(lambda:not w.tool_updates.busy)
        self.assertFalse(w.tool_updates.states['tesseract'].functional)
        dialog.close()
