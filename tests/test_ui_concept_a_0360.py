"""Central styling, explicit disabled reasons and metadata-bound function proofs."""
from dataclasses import replace
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch,Mock

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette,QColor
from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QPushButton

from document_search.config.settings import Config
from document_search.external_tools import ToolInfo
from document_search.tool_proofs import ProofStore,fingerprint
from document_search.ui.theme import apply_theme,set_enabled,component_state,colors
from tests import test_ui as fixture


class ProofTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.program=self.root/'synthetic.exe';self.program.write_bytes(b'synthetic')
        self.models=self.root/'models';self.models.mkdir();(self.models/'deu.traineddata').write_bytes(b'model')
        self.config=Config(ocr_tessdata=str(self.models))
        self.info=ToolInfo('tesseract',True,'5.5.3',str(self.program),validated=True,functional=True,
                           ready_languages=('deu',),function_checked_at='synthetic',languages=('deu',))
        self.store=ProofStore(self.root/'proofs.json')

    def test_reuse_requires_unchanged_program_version_and_models(self):
        self.store.remember(self.info,self.config)
        self.assertTrue(self.store.proven(replace(self.info,functional=False),self.config).functional)
        self.assertIsNone(self.store.proven(replace(self.info,version='5.6.0'),self.config))
        self.program.write_bytes(b'changed program size')
        self.assertIsNone(self.store.proven(self.info,self.config))
        self.program.write_bytes(b'synthetic')
        self.store.remember(self.info,self.config)
        (self.models/'deu.traineddata').write_bytes(b'changed model')
        self.assertIsNone(self.store.proven(self.info,self.config))

    def test_selected_language_missing_root_and_deleted_binary_invalidate(self):
        self.store.remember(self.info,self.config)
        self.assertIsNone(self.store.proven(self.info,replace(self.config,ocr_languages='fra')))
        self.assertIsNone(fingerprint(self.info,replace(self.config,ocr_tessdata='')))
        self.program.unlink()
        self.assertIsNone(self.store.proven(self.info,self.config))

    def test_failure_is_persistent_and_broken_cache_never_counts_as_proof(self):
        self.store.remember(self.info,self.config);self.store.invalidate('tesseract','Synthetischer Fehler')
        self.assertFalse(ProofStore(self.store.path).latest()['tesseract'].functional)
        self.assertIsNone(self.store.proven(self.info,self.config))
        self.store.path.write_text('{broken', encoding='utf-8')
        self.assertEqual(self.store.latest(),{})

    def test_unrelated_model_change_keeps_unchanged_language_proofs(self):
        for code in ('eng','fra'):(self.models/(code+'.traineddata')).write_bytes(b'synthetic')
        info=replace(self.info,languages=('deu','eng','fra'),ready_languages=('deu','eng','fra'))
        self.store.remember(info,self.config)
        (self.models/'fra.traineddata').write_bytes(b'changed French model')
        proof=self.store.proven(info,self.config)
        self.assertTrue(proof.functional)
        self.assertEqual(set(proof.ready_languages),{'deu','eng'})
        self.assertIsNone(self.store.proven(info,replace(self.config,ocr_languages='fra')))


class UiFoundationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown

    def test_disabled_control_has_visible_reason_and_hides_it_when_enabled(self):
        window=QWidget();layout=QVBoxLayout(window);button=QPushButton('Verarbeiten');layout.addWidget(button)
        apply_theme(window);window.show()
        try:
            set_enabled(button,False,'Zuerst ein PDF markieren.')
            self.app.processEvents()
            label=button._row_reason
            self.assertTrue(label.isVisible());self.assertIn('Zuerst ein PDF markieren.',label.text())
            set_enabled(button,True);self.app.processEvents();self.assertFalse(label.isVisible())
        finally:window.close()

    def test_semantic_states_keep_words_in_both_palettes(self):
        for dark in (False,True):
            widget=QWidget();palette=widget.palette();palette.setColor(QPalette.ColorRole.Window,QColor('#151515' if dark else '#fafafa'));widget.setPalette(palette)
            apply_theme(widget)
            from document_search.ui.kit import Hint
            hint=Hint('Fehler',parent=widget,tone='error')
            self.assertIn(colors(widget)['error'],hint.styleSheet())
            def luminance(value):
                channels=(value.redF(),value.greenF(),value.blueF())
                linear=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in channels]
                return sum(v*w for v,w in zip(linear,(.2126,.7152,.0722)))
            link=luminance(widget.palette().color(QPalette.ColorRole.Link))
            background=luminance(widget.palette().color(QPalette.ColorRole.Window))
            self.assertGreaterEqual((max(link,background)+.05)/(min(link,background)+.05),4.5)
            self.assertEqual(component_state(ToolInfo('tesseract',True,functional=True)),('ready','Ready'))
            self.assertEqual(component_state(ToolInfo('tesseract',False)),('error','Missing'))
            self.assertEqual(component_state(ToolInfo('tesseract',True),active=True),('checking','Being checked'))

    def test_disabled_submenu_reason_is_added_to_its_containing_menu(self):
        from PySide6.QtWidgets import QMenu
        menu=QMenu(self.window)
        submenu=menu.addMenu('Kopieren')
        submenu.addAction('Dateiname')
        set_enabled(submenu.menuAction(),False,'Zuerst einen Treffer auswählen.')
        reasons=[action for action in menu.actions() if action.property('uiReason')]
        self.assertEqual(len(reasons),0)
        self.assertIn('Zuerst einen Treffer auswählen.',submenu.menuAction().toolTip())
        set_enabled(submenu.menuAction(),True)
        self.assertFalse(reasons)

    def test_function_check_runs_automatically_and_cached_proof_avoids_repeat(self):
        w=self.window;root=Path(self.directory.name)
        program=root/'synthetic.exe';program.write_bytes(b'program')
        models=root/'models';models.mkdir();(models/'deu.traineddata').write_bytes(b'model')
        w.config=replace(w.config,ocr_tessdata=str(models))
        info=ToolInfo('tesseract',True,'5.5.3',str(program),validated=True,languages=('deu','eng'))
        catalog=Mock();catalog.quick_info.return_value=None;catalog.info.return_value=info
        catalog.provider.return_value=Mock(config=w.config)
        w.tool_updates.catalog=catalog
        with patch.object(w.tool_updates,'function_result',return_value=replace(info,functional=True,ready_languages=('deu','eng'))) as function:
            w.tool_updates.check('tesseract');self.wait(lambda:not w.tool_updates.busy)
            self.assertEqual(function.call_count,1)
            w.tool_updates.check('tesseract');self.wait(lambda:not w.tool_updates.busy)
            self.assertEqual(function.call_count,1)
            program.write_bytes(b'changed program')
            w.tool_updates.check('tesseract');self.wait(lambda:not w.tool_updates.busy)
            self.assertEqual(function.call_count,2)
            w.tool_updates.mark_failure('tesseract','Synthetischer Auftragsfehler')
            self.assertFalse(w.tool_updates.states['tesseract'].functional)
            self.assertEqual(component_state(w.tool_updates.states['tesseract']),('error','Error'))

    def test_slow_background_probe_does_not_block_dispatch(self):
        w=self.window;release=threading.Event();self.addCleanup(release.set)
        catalog=Mock();catalog.quick_info.return_value=None
        def delayed(*args):
            release.wait(2)
            return ToolInfo('tesseract',False,status='Optional, nicht installiert')
        catalog.info.side_effect=delayed;w.tool_updates.catalog=catalog
        before=time.perf_counter();w.tool_updates.check('tesseract');elapsed=time.perf_counter()-before
        self.assertLess(elapsed,.5);self.assertIn('tesseract',w.tool_updates.active)
        release.set();self.wait(lambda:not w.tool_updates.busy)

    def test_model_window_opens_with_last_inventory_and_visible_loading_state(self):
        from document_search.ocr.model_inventory import ModelLanguage
        from document_search.ui.ocr_models_dialog import OcrModelsDialog
        from document_search.ui.workers import Task
        w=self.window;old=(ModelLanguage('deu','Deutsch',True,True,True),)
        w.tool_updates.model_inventories['tesseract']=old
        task=Task(900,'synthetic',None);w.tool_updates.jobs[900]=task
        callbacks=[]
        def inventory(key,callback):callbacks.append(callback);return 900
        with patch.object(w.tool_updates,'inventory_models',side_effect=inventory):
            dialog=OcrModelsDialog(w,'tesseract',w);dialog.show();self.app.processEvents()
            try:
                self.assertEqual(dialog.model.rows,old)
                self.assertTrue(dialog.loading.isVisible());self.assertFalse(dialog.install.isEnabled())
                callbacks[0]((ModelLanguage('eng','Englisch',True,True,True),))
                task.signals.finished.emit(900);self.app.processEvents()
                self.assertEqual(dialog.model.rows[0].code,'eng');self.assertFalse(dialog.loading.isVisible())
            finally:dialog.close();w.tool_updates.jobs.pop(900,None)

    def test_large_window_geometry_is_saved_and_restored(self):
        from document_search.ui.dialogs import SettingsDialog
        w=self.window;key='windows/SettingsDialog/geometry';w.layout_settings.remove(key)
        dialog=SettingsDialog(w.config,w);dialog.resize(720,640);dialog.show();self.app.processEvents()
        size=dialog.size();dialog.close();self.app.processEvents()
        self.assertTrue(w.layout_settings.contains(key))
        restored=SettingsDialog(w.config,w);restored.show();self.app.processEvents()
        try:
            self.assertTrue(restored.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint)
            self.assertEqual(restored.size(),size)
        finally:restored.close()

    def test_quitting_main_closes_owned_workspaces_before_qt_teardown(self):
        from document_search.ui.workspace_window import WorkspaceDialog
        from document_search.ui.component_table import ComponentTable
        dialog=WorkspaceDialog(self.window)
        layout=QVBoxLayout(dialog)
        components=ComponentTable(self.window,dialog,application=False)
        layout.addWidget(components)
        dialog.show();self.app.processEvents()
        self.assertTrue(dialog.isVisible())
        self.window.close();self.app.processEvents()
        self.assertFalse(dialog.isVisible())
        self.assertFalse(components._refresh_connected)
