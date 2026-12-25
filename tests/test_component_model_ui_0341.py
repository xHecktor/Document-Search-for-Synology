"""Visible component actions, clamped layouts and a single correctly owned dialog."""
from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import patch,Mock
from PySide6.QtCore import Qt,QPoint,QItemSelectionModel
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication,QPushButton,QTableView,QListWidget,QDialog
from PySide6.QtTest import QTest
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.component_table import component_status
from document_search.ocr.model_inventory import ModelLanguage
from tests import test_ui as fixture


class ComponentModelUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    def setUp(self):
        fixture.UiTests.setUp(self)
        # This fixture deliberately has no executable provider. Automatic
        # proofs have their own tests with a complete provider below/elsewhere.
        proof=patch.object(self.window.tool_updates,'check_languages')
        proof.start();self.addCleanup(proof.stop)
    def tearDown(self):
        dialog=getattr(self.window.tool_updates,'models_dialog',None)
        if dialog is not None:dialog.reject()
        fixture.UiTests.tearDown(self)
    def settings(self):
        dialog=SettingsDialog(self.window.config,self.window);self.window.settings_dialog=dialog
        dialog.resize(1000,700);dialog.tabs.set_page('programs');dialog.extra_components.table.setCurrentCell(dialog.extra_components.keys.index('libreoffice'),0);dialog.show();self.app.processEvents()
        return dialog
    def test_initial_details_have_forty_percent_and_actions_are_outside_scrolling_text(self):
        dialog=self.settings();view=dialog.extra_components;self.app.processEvents()
        sizes=view.splitter.sizes();self.assertGreaterEqual(sizes[1]/sum(sizes),.39)
        self.assertTrue(view.details.isVisible());self.assertTrue(view.function.isVisible())
        self.assertIs(view.function.parentWidget(),view.action_area)
        self.assertTrue(any(button.text()=='Check again' for button in view.action_area.findChildren(QPushButton)))
        self.assertTrue(view.rect().contains(view.action_area.mapTo(view,view.action_area.rect().center())))
        self.assertIn('Version:',view.details.text());self.assertIn('Function check:',view.details.text());self.assertTrue(view.table.item(view.keys.index('tesseract'),0).toolTip())
        dialog.close()
    def test_splitter_user_ratio_is_restored_and_invalid_saved_sizes_are_corrected(self):
        dialog=self.settings();view=dialog.extra_components;key=view.splitter.key
        total=sum(view.splitter.sizes());view.splitter.setSizes([total//2,total-total//2]);view.save_split()
        saved=self.window.layout_settings.value(key);dialog.close()
        dialog=self.settings();view=dialog.extra_components
        sizes=view.splitter.sizes();self.assertAlmostEqual(sizes[0]/sum(sizes),int(saved[0])/sum(map(int,saved)),delta=.07)
        dialog.close();self.window.layout_settings.setValue(key,[999999,0])
        dialog=self.settings();view=dialog.extra_components
        self.assertGreaterEqual(view.splitter.sizes()[1],view.detail_pane.minimumHeight())
        self.assertGreaterEqual(view.splitter.sizes()[1]/sum(view.splitter.sizes()),.39);dialog.close()
    def test_long_paths_wrap_without_horizontal_scroll_and_proof_is_consistent(self):
        from document_search.external_tools import ToolInfo
        w=self.window
        state=ToolInfo('paddleocr',True,'3.7.0','C:/'+('SynthetischerLangerOrdner/'*30)+'python.exe',status='Vorhanden',functional=True,languages=('deu','eng'),checks=(('Laufzeitordner','C:/'+('SynthetischerLangerOrdner/'*30)),))
        w.tool_updates.states['paddleocr']=state
        dialog=self.settings();view=dialog.extra_components;view.table.setCurrentCell(view.keys.index('paddleocr'),0);self.app.processEvents()
        self.assertEqual(view.table.item(view.keys.index('paddleocr'),3).text(),'Ready')
        self.assertIn('Function check: Passed',view.details.text())
        self.assertEqual(dialog.program_settings.views['paddle_runtime'].text(),dict(state.checks)['Laufzeitordner'])
        self.assertEqual(view.information_scroll.horizontalScrollBar().maximum(),0)
        self.assertEqual(view.details.text().count(state.path),1)
        self.assertNotIn('Funktionsgeprüft',component_status(replace(state,functional=False)))
        dialog.close()
    def rows(self):return (
        ModelLanguage('deu','Deutsch',True,True,False,False,False,'Extern verwaltet'),
        ModelLanguage('eng','Englisch',True,True,True,True),
        ModelLanguage('fra','Französisch',installable=True),
        ModelLanguage('ita','Italienisch',installable=True))
    def inventory(self,key,callback):callback(self.rows());return None
    def open_models(self,dialog):
        view=dialog.extra_components;view.table.setCurrentCell(view.keys.index('tesseract'),0)
        view.models.click();self.app.processEvents()
        return self.window.tool_updates.models_dialog
    def test_one_language_list_search_filter_and_defaults_are_unchanged(self):
        w=self.window;before=w.config.ocr_languages;dialog=self.settings()
        with patch.object(w.tool_updates,'inventory_models',side_effect=self.inventory):
            models=self.open_models(dialog)
            models.finish_contents()
            self.assertEqual(len(models.findChildren(QTableView)),1);self.assertEqual(models.findChildren(QListWidget),[])
            self.assertEqual(models.proxy.rowCount(),4)
            models.filter.setCurrentIndex(1);self.assertEqual(models.proxy.rowCount(),2)
            models.filter.setCurrentIndex(2);self.assertEqual(models.proxy.rowCount(),2)
            models.search.setText('franz');self.assertEqual(models.proxy.rowCount(),1)
            self.assertEqual(models.proxy.index(0,0).data(),'Französisch')
            models.search.setText('Kein synthetischer Treffer');self.app.processEvents()
            self.assertEqual(models.proxy.rowCount(),0)
            self.assertTrue(models.empty.isVisible());self.assertFalse(models.table.isVisible())
            models.search.clear();self.app.processEvents()
            self.assertTrue(models.table.isVisible());self.assertFalse(models.empty.isVisible())
            self.assertEqual(w.config.ocr_languages,before);models.reject()
        dialog.close()
    def test_model_dialog_uses_settings_owner_is_modeless_and_reuses_one_instance(self):
        w=self.window;dialog=self.settings()
        with patch.object(w.tool_updates,'inventory_models',side_effect=self.inventory):
            models=self.open_models(dialog)
            self.assertIs(models.parentWidget(),dialog);self.assertEqual(models.windowModality(),Qt.WindowModality.NonModal)
            self.assertIs(QApplication.activeWindow(),models)
            w.tool_updates.manage_languages('tesseract',parent=dialog);self.assertIs(w.tool_updates.models_dialog,models)
            models.reject();self.app.processEvents();self.assertTrue(dialog.isActiveWindow())
            models2=self.open_models(dialog);self.assertIs(models2,models)
            self.assertTrue(models2.isWindow());self.assertEqual(models2.windowModality(),Qt.WindowModality.NonModal)
            models2.reject()
        dialog.close()
    def test_install_multiselection_and_external_remove_protection(self):
        from PySide6.QtWidgets import QMessageBox
        from document_search.ui.message_dialog import MessageBox as QMessageBox
        w=self.window;dialog=self.settings();before=w.config.ocr_languages
        with patch.object(w.tool_updates,'inventory_models',side_effect=self.inventory),patch.object(w.tool_updates,'install_languages') as install,patch.object(w.tool_updates,'remove_language') as remove,patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            models=self.open_models(dialog)
            for i in (2,3):models.table.selectionModel().select(models.proxy.index(i,0),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
            models.install.click();install.assert_called_once_with('fra+ita',repair=False)
            models.row_action(models.proxy.index(0,models.model.action_column));remove.assert_not_called()
            models.row_action(models.proxy.index(1,2));remove.assert_called_once_with('tesseract','eng')
            self.assertEqual(w.config.ocr_languages,before);models.reject()
        dialog.close()
    def test_paddle_removal_is_shared_and_does_not_claim_only_one_language(self):
        from PySide6.QtWidgets import QMessageBox
        from document_search.ui.message_dialog import MessageBox as QMessageBox
        w=self.window;dialog=self.settings()
        shared=tuple(ModelLanguage(code,name,True,True,True,True,shared=True,family='latin') for code,name in (('deu','Deutsch'),('eng','Englisch')))
        with patch.object(w.tool_updates,'inventory_models',side_effect=lambda key,cb:(cb(shared),None)[1]),patch.object(w.tool_updates,'remove_language') as remove,patch.object(w.tool_updates,'uninstall') as uninstall,patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes) as question:
            w.tool_updates.manage_languages('paddleocr',parent=dialog);models=w.tool_updates.models_dialog
            self.assertEqual(models.model.rowCount(),1)
            self.assertIn('Latin script · 2 language(s)',models.model.index(0,0).data())
            models.row_action(models.proxy.index(0,models.model.action_column));remove.assert_called_once_with('paddleocr','latin');uninstall.assert_not_called()
            self.assertIn('Deutsch',question.call_args.args[2]);self.assertIn('Englisch',question.call_args.args[2]);self.assertIn('currently selected',question.call_args.args[2]);models.reject()
        dialog.close()
    def test_many_models_use_a_table_model_and_remain_searchable(self):
        w=self.window;dialog=self.settings();rows=tuple(ModelLanguage('synthetic'+str(i),'Synthetische Sprache '+str(i),installable=True) for i in range(500))
        with patch.object(w.tool_updates,'inventory_models',side_effect=lambda key,cb:(cb(rows),None)[1]):
            models=self.open_models(dialog);self.assertEqual(models.proxy.rowCount(),500)
            self.assertLess(len(models.table.findChildren(QPushButton)),5)
            models.search.setText('Sprache 499');self.assertEqual(models.proxy.rowCount(),1);models.reject()
        dialog.close()

    def test_model_installation_never_changes_standard_languages_or_stops_on_close(self):
        from document_search.external_tools import ToolCatalog,ToolInfo
        w=self.window;w.config=replace(w.config,ocr_languages='deu')
        class Provider:
            def __init__(self,config):self.config=config;self.call=Mock()
            def probe(self,event,**options):return ToolInfo('tesseract',True,'5.5.0','synthetic-tesseract',languages=('deu','eng','fra','ita'),validated=True)
        w.tool_updates.catalog=ToolCatalog(lambda:w.config,factories={'tesseract':Provider})
        dialog=self.settings()
        import threading
        release=threading.Event();started=threading.Event()
        def install(event,**options):
            started.set();release.wait(3)
            if event.is_set():raise AssertionError('switching windows must not cancel the installation')
            return '/synthetic/models'
        try:
            with patch.object(w.tool_updates,'check_languages'),patch('document_search.ocr.tessdata.prepare',return_value=__import__('types').SimpleNamespace(files=(),previous=(),size=0,root=__import__('pathlib').Path('/synthetic/models'))),patch('document_search.ocr.tessdata.copy_models',return_value='/synthetic/models'),patch('document_search.ocr.tessdata.verify_complete',return_value=('deu','eng','fra','ita','osd')),patch.object(w.tool_updates,'inventory_models',side_effect=self.inventory),patch('document_search.ocr.tool_models.install_models',side_effect=install) as installer,patch('document_search.ocr.tool_selftest.tesseract_test'):
                models=self.open_models(dialog);w.tool_updates.install_languages('fra+ita');self.wait(started.is_set)
                models.reject();self.assertTrue(w.tool_updates.busy)
                w.tool_updates.manage_languages('tesseract',parent=dialog);self.assertIs(w.tool_updates.models_dialog,models)
                release.set();self.wait(lambda:not w.tool_updates.busy)
                self.assertEqual(w.config.ocr_languages,'deu');self.assertEqual(w.config.ocr_tessdata,'/synthetic/models')
                self.assertEqual(set(installer.call_args.kwargs['languages']),{'deu','eng','fra','ita','osd'});models.reject()
        finally:release.set()
        dialog.close()
    def test_paddle_model_setup_skips_default_language_selection(self):
        from document_search.external_tools import ToolCatalog,ToolInfo,ToolPlan
        from PySide6.QtWidgets import QMessageBox
        from document_search.ui.message_dialog import MessageBox as QMessageBox
        w=self.window;w.config=replace(w.config,ocr_languages='fra');executed=Mock()
        class Provider:
            def __init__(self,config):self.config=config
            def prepare(self,event):return ToolPlan(ToolInfo('paddleocr',False,action='Installieren'),('synthetic',),self.config)
            def execute(self,plan,event,progress):
                executed()
                return ToolInfo('paddleocr',True,'3.7.0','synthetic-runtime',functional=True,settings=(('paddle_runtime','synthetic-runtime'),),languages=('deu','eng'))
        w.tool_updates.catalog=ToolCatalog(lambda:w.config,factories={'paddleocr':Provider})
        with patch.object(w.tool_updates,'select_install_languages',side_effect=AssertionError('do not choose default languages in the model dialog')),patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            w.tool_updates.request('paddleocr',preserve_languages=True);self.wait(lambda:not w.tool_updates.busy)
        executed.assert_called_once();self.assertEqual(w.config.ocr_languages,'fra')

    def test_readonly_component_probe_keeps_matching_function_proof_and_its_time(self):
        from document_search.external_tools import ToolCatalog,ToolInfo
        w=self.window
        root=Path(self.directory.name);program=root/'synthetic.exe';program.write_bytes(b'synthetic')
        models=root/'models';models.mkdir();(models/'deu.traineddata').write_bytes(b'synthetic')
        w.config=replace(w.config,ocr_tessdata=str(models))
        old=ToolInfo('tesseract',True,'5.5.0',str(program),validated=True,functional=True,languages=('deu','eng'),ready_languages=('deu','eng'),function_checked_at='2026-01-01T12:00:00+00:00')
        w.tool_updates.states['tesseract']=old
        w.tool_updates.proofs.remember(old,w.config)
        w.tool_updates.function_bindings['tesseract']=w.tool_updates.binding('tesseract')
        class Provider:
            def __init__(self,config):pass
            def probe(self,event,**options):return replace(old,functional=False,function_checked_at='',status='Vorhanden',checked_at='2026-02-02T12:00:00+00:00')
        w.tool_updates.catalog=ToolCatalog(lambda:w.config,factories={'tesseract':Provider})
        w.tool_updates.check('tesseract');self.wait(lambda:not w.tool_updates.busy)
        info=w.tool_updates.states['tesseract']
        self.assertTrue(info.functional);self.assertEqual(info.function_checked_at,old.function_checked_at)
        self.assertEqual(component_status(info),'Ready')

        w.config=replace(w.config,ocr_tessdata='/synthetic/other-models')
        w.tool_updates.check('tesseract');self.wait(lambda:not w.tool_updates.busy)
        self.assertFalse(w.tool_updates.states['tesseract'].functional)

    def test_paddle_function_button_runs_real_selftest_stage_without_install_metadata(self):
        from document_search.external_tools import ToolCatalog
        from tests import test_paddle_runtime_278 as runtime_fixture
        from document_search.errors import ConfigurationError
        case=runtime_fixture.RuntimeTests();case.setUp();self.addCleanup(case.doCleanups)
        case.provider.execute(case.plan(),case.event);case.selftest.reset_mock()
        case.provider.manifest=Mock(side_effect=AssertionError('the function check does not load an installation manifest'))
        w=self.window;w.tool_updates.catalog=ToolCatalog(lambda:w.config,factories={'paddleocr':lambda config:case.provider})
        w.tool_updates.check_function('paddleocr');self.wait(lambda:not w.tool_updates.busy)
        case.selftest.assert_called_once();self.assertTrue(w.tool_updates.states['paddleocr'].functional)
        case.selftest.side_effect=ConfigurationError('Synthetischer Funktionsfehler')
        w.tool_updates.check_function('paddleocr');self.wait(lambda:not w.tool_updates.busy)
        self.assertFalse(w.tool_updates.states['paddleocr'].functional)
        self.assertFalse(case.provider.probe(case.event,updates=False).functional)
