"""Global and per-job engine choice share the existing nonmodal Qt workspace."""
from dataclasses import replace
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import Mock,patch
from PySide6.QtCore import QSettings,QTimer
from PySide6.QtWidgets import QApplication,QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox
from document_search.config.settings import Config
from document_search.external_tools import ToolCatalog,ToolInfo
from document_search.errors import UserCancelled
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.pdf_audit_dialog import PdfAuditDialog,OcrThread
from document_search.search.models import SearchPage
from document_search.search.service import SearchResults
from tests import test_ui as fixture

class EngineUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    def setUp(self):fixture.UiTests.setUp(self);self.release=threading.Event()
    def tearDown(self):
        self.release.set();self.window.tool_updates.cancel();self.wait(lambda:not self.window.tool_updates.busy)
        fixture.UiTests.tearDown(self)
    def test_settings_persist_one_engine_list_and_opt_in_fallback(self):
        dialog=SettingsDialog(self.window.config,self.window)
        self.assertEqual([dialog.ocr_engine.itemData(i) for i in range(dialog.ocr_engine.count())],['auto','paddleocr','tesseract'])
        self.assertFalse(dialog.ocr_fallback.isChecked());self.assertTrue(dialog.paddle_runtime.isReadOnly())
        dialog.ocr_engine.setCurrentIndex(dialog.ocr_engine.findData('paddleocr'));dialog.ocr_fallback.setChecked(True)
        config=dialog.collect();self.assertEqual(config.ocr_engine,'paddleocr');self.assertTrue(config.ocr_fallback)
        self.assertEqual(self.window.config.ocr_engine,'auto');dialog.close()
    def test_per_job_override_does_not_change_saved_settings_and_probe_has_no_files(self):
        root=Path(self.directory.name);w=self.window
        w.config=replace(w.config,ocr_engine='tesseract')
        dialog=PdfAuditDialog(root/'audit.sqlite',QSettings(str(root/'layout.ini'),QSettings.Format.IniFormat),w)
        self.assertIsNone(dialog.ocr_engine.currentData())
        dialog.ocr_engine.setCurrentIndex(dialog.ocr_engine.findData('paddleocr'))
        with patch.object(OcrThread,'start'):
            dialog.begin_ocr(probe_only=True)
        worker=dialog.worker;self.assertEqual(worker.config.ocr_engine,'paddleocr');self.assertEqual(worker.paths,())
        self.assertEqual(w.config.ocr_engine,'tesseract')
        dialog.worker=None;worker.deleteLater();dialog.close()
    def test_abbyy_launch_is_only_manual_and_has_no_document_arguments(self):
        w=self.window;path=Path(self.directory.name)/'FineReader.exe';path.write_bytes(b'synthetic')
        w.config=replace(w.config,abbyy_executable=str(path))
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No),patch('document_search.external.open_program') as launch:
            w.open_abbyy();launch.assert_called_once_with(str(path))
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes),patch('document_search.external.open_program') as launch:
            w.open_abbyy();launch.assert_called_once_with(str(path))
        self.assertFalse(w.tool_updates.states['abbyy'].functional)
    def test_paddle_setup_worker_keeps_heartbeat_and_search_below_250ms(self):
        w=self.window;started=threading.Event();release=self.release
        class Provider:
            def __init__(self,config):pass
            def probe(self,event,**options):
                started.set()
                while not release.wait(.01):
                    if event.is_set():raise UserCancelled()
                return ToolInfo('paddleocr',status='Nicht installiert')
        w.tool_updates.catalog=ToolCatalog(lambda:w.config,factories={'paddleocr':Provider})
        w.tool_updates.check('paddleocr');self.wait(started.is_set);heartbeat=[];searched=[]
        def search(*args,**options):searched.append(time.monotonic());return SearchResults(SearchPage((),0,0,2),(),args[0],args[1])
        with patch.object(w.service,'search',side_effect=search):
            begin=time.monotonic();QTimer.singleShot(0,lambda:heartbeat.append(time.monotonic()))
            w.search_input.setText('synthetisch');w.search_button.click();self.wait(lambda:bool(heartbeat) and bool(searched))
        self.assertLess(heartbeat[0]-begin,.250);self.assertLess(searched[0]-begin,.250)
        self.assertTrue(w.tool_updates.busy);release.set();self.wait(lambda:not w.tool_updates.busy)
