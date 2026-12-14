"""The OCR entry point shares catalog state, workers and explicit confirmation."""
from dataclasses import replace
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QTimer,Qt
from PySide6.QtWidgets import QApplication,QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox
from document_search.external_tools import ToolCatalog,ToolInfo,ToolPlan
from document_search.errors import UserCancelled,ConfigurationError
from document_search.search.models import SearchPage
from document_search.search.service import SearchResults
from tests import test_ui as fixture


class OcrSetupUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait

    def setUp(self):
        fixture.UiTests.setUp(self)
        self.release=threading.Event();self.started=threading.Event();self.executed=0;self.block=False
        self.path=Path(self.directory.name)/'ocrmypdf.exe';self.path.write_bytes(b'synthetic')
        owner=self
        class Provider:
            def __init__(self,config):self.config=config
            def probe(self,event,**options):
                owner.started.set()
                while owner.block and not owner.release.wait(.01):
                    if event.is_set():raise UserCancelled()
                return ToolInfo('ocrmypdf',True,'17.12.0',str(owner.path),'17.13.0','Isoliertes uv-Tool','Update verfügbar','Aktualisieren',languages=('deu','eng'))
            def prepare(self,event):return ToolPlan(self.probe(event),('synthetic',),self.config,'Isoliertes uv-Tool aus PyPI.')
            def execute(self,plan,event,progress):
                owner.executed+=1
                return replace(plan.info,version='17.13.0',status='Vorhanden',functional=True,settings=(('ocr_executable',str(owner.path)),))
        self.window.tool_updates.catalog=ToolCatalog(lambda:self.window.config,factories={'ocrmypdf':Provider})
        self.window.open_ocr_setup()
        self.wait(lambda:not self.window.tool_updates.busy)

    def tearDown(self):
        self.release.set();self.window.tool_updates.cancel();self.wait(lambda:not self.window.tool_updates.busy)
        self.window.ocr_setup_dialog.close()
        fixture.UiTests.tearDown(self)

    def test_setup_uses_one_settings_window_states_and_detail_actions(self):
        w=self.window;dialog=w.ocr_setup_dialog
        self.assertEqual(dialog.windowModality(),Qt.WindowModality.WindowModal)
        self.assertEqual(dialog.components.keys,['group:Programme','synology','libreoffice','tesseract','ocrmypdf','paddleocr','ghostscript','abbyy','group:Wörterbücher','dictionary','office-dictionaries','hunspell','wordlists'])
        dialog.components.table.setCurrentCell(dialog.components.keys.index('ocrmypdf'),0)
        with patch.object(w,'check_updates'):w.open_update_dialog()
        self.assertIs(dialog,w.update_dialog)
        self.assertIs(dialog,w.settings_dialog)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No):
            dialog.components.primary_action.click();self.wait(lambda:not w.tool_updates.busy)
        self.assertEqual(self.executed,0)
        service=w.service
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            dialog.components.primary_action.click();self.wait(lambda:not w.tool_updates.busy)
        self.assertEqual(self.executed,1);self.assertIs(w.service,service)
        self.assertEqual(w.config.ocr_executable,str(self.path))
        self.assertEqual(w.update_dialog.components.table.item(dialog.components.keys.index('ocrmypdf'),1).text(),'17.13.0')

    def test_blocked_ocr_check_does_not_block_search_or_heartbeat(self):
        w=self.window;self.block=True;self.started.clear();seen=[];heartbeat=[]
        w.tool_updates.check('ocrmypdf');self.wait(self.started.is_set)
        def search(*args,**options):
            seen.append(time.monotonic());return SearchResults(SearchPage((),0,0,2),(),args[0],args[1])
        with patch.object(w.service,'search',side_effect=search):
            begin=time.monotonic();QTimer.singleShot(0,lambda:heartbeat.append(time.monotonic()))
            w.search_flow_part.connection_changed('connected','Verbunden (synthetisch)','connected');w.search_input.setText('synthetisch');w.search_button.click();self.wait(lambda:bool(seen) and bool(heartbeat))
        self.assertLess(seen[0]-begin,.250);self.assertLess(heartbeat[0]-begin,.250)
        self.assertTrue(w.tool_updates.busy)
        self.release.set();self.wait(lambda:not w.tool_updates.busy)

    def test_stale_program_path_result_never_overwrites_user_change(self):
        w=self.window;self.block=True;self.started.clear();w.tool_updates.request('ocrmypdf');self.wait(self.started.is_set)
        w.config=replace(w.config,ocr_executable='synthetic-other-program')
        with patch.object(QMessageBox,'question') as question:
            self.release.set();self.wait(lambda:not w.tool_updates.busy);question.assert_not_called()
        self.assertEqual(self.executed,0);self.assertEqual(w.config.ocr_executable,'synthetic-other-program')

    def test_ghostscript_check_is_shared_readonly_and_keeps_ocr_state(self):
        w=self.window;state=w.tool_updates.states['ocrmypdf']
        with patch('document_search.ocr.tools.ghostscript_check',return_value=(False,'Ghostscript 10.0.0 detected, optional.')):
            view=w.ocr_setup_dialog.components
            view.table.setCurrentCell(view.keys.index('ghostscript'),0)
            w.tool_updates.check_ghostscript(lambda text:None);self.wait(lambda:not w.tool_updates.busy)
        self.assertIs(w.tool_updates.states['ocrmypdf'],state)
        self.assertIn('10.0.0',w.tool_updates.states['ghostscript'].message);self.assertEqual(self.executed,0)
