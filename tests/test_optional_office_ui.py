"""Modeless tool jobs preserve search/download responsiveness without real setup."""
from dataclasses import replace
from pathlib import Path
import threading
from document_search.tool_states import has_status
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox
from document_search.external_tools import ToolCatalog,ToolInfo,ToolPlan,stamp
from document_search.errors import UserCancelled
from document_search.search.models import SearchPage
from document_search.search.service import SearchResults
from tests import test_ui as fixture


class OptionalToolUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait

    def setUp(self):
        fixture.UiTests.setUp(self)
        self.release=threading.Event()
        self.started=threading.Event()
        self.executed=threading.Event()
        self.execute_release=threading.Event()
        self.prepare_calls=0
        self.path=Path(self.directory.name)/'soffice.exe'
        self.path.write_bytes(b'synthetic')
        owner=self
        class Provider:
            def __init__(self,config):self.config=config
            def probe(self,event,*,updates=True):
                owner.started.set()
                while not owner.release.wait(.01):
                    if event.is_set():raise UserCancelled()
                return ToolInfo('libreoffice',True,'1.0.0',self.config.office_executable or str(owner.path),
                    '2.0.0','WinGet-Zuordnung','Update verfügbar','Aktualisieren',stamp(),validated=True)
            def prepare(self,event):
                owner.prepare_calls+=1
                return ToolPlan(ToolInfo('libreoffice',True,'1.0.0',str(owner.path),'2.0.0',
                    'WinGet-Zuordnung','Update verfügbar','Aktualisieren',stamp(),validated=True),('synthetic',),self.config)
            def execute(self,plan,event,progress):
                owner.executed.set();progress('Installiere oder aktualisiere')
                while not owner.execute_release.wait(.01):
                    if event.is_set():raise UserCancelled()
                return replace(plan.info,version='2.0.0',status='Vorhanden',functional=True)
        self.window.tool_updates.catalog=ToolCatalog(lambda:self.window.config,factories={'libreoffice':Provider})
        with patch.object(self.window,'check_updates'):
            self.window.open_update_dialog()

    def tearDown(self):
        self.release.set();self.execute_release.set()
        self.window.tool_updates.cancel()
        self.wait(lambda:not self.window.tool_updates.busy)
        fixture.UiTests.tearDown(self)

    def test_blocked_tool_version_check_allows_qt_and_real_search_worker(self):
        w=self.window
        w.tool_updates.check('libreoffice')
        self.wait(self.started.is_set)
        seen=[];heartbeat=[]
        def search(*args,**kwargs):
            seen.append(time.monotonic())
            return SearchResults(SearchPage((),0,0,2),(),args[0],args[1])
        with patch.object(w.service,'search',side_effect=search):
            begin=time.monotonic()
            QTimer.singleShot(0,lambda:heartbeat.append(time.monotonic()))
            w.search_input.setText('synthetisch')
            w.search_button.click()
            self.wait(lambda:bool(seen) and bool(heartbeat))
        self.assertLess(seen[0]-begin,.250)
        self.assertLess(heartbeat[0]-begin,.250)
        self.assertTrue(w.tool_updates.busy)
        w.cancel()
        self.assertTrue(w.tool_updates.busy)
        self.release.set()
        self.wait(lambda:not w.tool_updates.busy)
        self.assertEqual(w.tool_updates.states['libreoffice'].version,'1.0.0')
        self.assertEqual(w.update_dialog.components.keys,['group:programs','synology','libreoffice','tesseract','ocrmypdf','paddleocr','ghostscript','abbyy','group:dictionaries','dictionary','office-dictionaries','hunspell','wordlists'])

    def test_decline_never_installs_and_confirmed_install_keeps_downloads_and_service(self):
        w=self.window
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No):
            w.tool_updates.request('libreoffice')
            self.wait(lambda:not w.tool_updates.busy)
        self.assertFalse(self.executed.is_set())
        service=w.service
        w.search_input.setText('synthetisch')
        self.app.processEvents()
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            w.tool_updates.request('libreoffice')
            self.wait(self.executed.is_set)
            self.assertTrue(w.search_input.isEnabled())
            self.assertTrue(w.search_button.isEnabled())
            exported=Path(self.directory.name)/'Datei.bin'
            def transfer(event):exported.write_bytes(b'synthetic');return exported
            w.transfers.manager.add([(('synthetic',),'Datei.bin','drive',transfer)],group=1)
            self.wait(lambda:not w.transfers.busy)
            self.assertEqual(exported.read_bytes(),b'synthetic')
            self.execute_release.set()
            self.wait(lambda:not w.tool_updates.busy)
        self.assertIs(w.service,service)
        self.assertEqual(w.config.office_executable,str(self.path))
        self.assertEqual(w.tool_updates.states['libreoffice'].version,'2.0.0')
        self.assertTrue(w.tool_updates.states['libreoffice'].functional)

    def test_cancel_check_discards_queued_install_request(self):
        w=self.window
        w.tool_updates.check('libreoffice')
        self.wait(self.started.is_set)
        w.tool_updates.request('libreoffice')
        with patch.object(QMessageBox,'question') as question:
            view=w.update_dialog.components
            view.table.setCurrentCell(view.keys.index('libreoffice'),0);self.app.processEvents()
            view.primary_action.click()
            self.wait(lambda:not w.tool_updates.busy)
            question.assert_not_called()
        self.assertEqual(self.prepare_calls,0)
        self.assertFalse(self.executed.is_set())
        self.assertTrue(has_status(w.tool_updates.states['libreoffice'],'check_cancelled'))

    def test_draft_office_probe_does_not_replace_active_catalog_path(self):
        from document_search.ui.dialogs import SettingsDialog
        w=self.window
        dialog=SettingsDialog(w.config,w)
        w.settings_dialog=dialog
        draft=str(Path(self.directory.name)/'Anderes'/'soffice.exe')
        dialog.office.setText(draft)
        self.release.set()
        w.probe_office(draft)
        self.wait(lambda:not w.tool_updates.busy)
        self.assertIn('1.0.0',dialog.office_status.text())
        self.assertEqual(w.tool_updates.states['libreoffice'].version,'')
        self.assertEqual(w.config.office_executable,'')
        w.settings_dialog=None
        dialog.close()

    def test_update_view_large_font_groups_seven_programs_without_extra_window(self):
        dialog=self.window.update_dialog
        font=dialog.font();font.setPointSize(14);dialog.setFont(font)
        dialog.resize(1000,720)
        self.app.processEvents()
        self.assertEqual(len(dialog.components.program_keys),7)
        groups = [key for key in dialog.components.keys if key.startswith('group:')]
        self.assertEqual(groups,['group:programs','group:dictionaries'])
        self.assertEqual(dialog.components.table.rowCount(),len(dialog.components.keys))
        self.assertTrue(dialog.isModal())
        self.assertIs(dialog.install,dialog.components.primary_action)
        self.assertFalse(hasattr(self.window,'office_update_dialog'))
        self.assertGreater(dialog.components.table.viewport().height(),dialog.fontMetrics().lineSpacing()*3)

    def test_late_prepare_result_after_cancel_never_asks_or_installs(self):
        w=self.window
        controller=w.tool_updates
        provider=controller.catalog.provider('libreoffice')
        plan=provider.prepare(threading.Event())
        block=threading.Event()
        identifier=controller.submit('libreoffice','prepare',lambda event,progress:block.wait(.2))
        controller.cancel('libreoffice')
        with patch.object(QMessageBox,'question') as question:
            controller.completed(identifier,'tool_prepare',(provider,plan))
            question.assert_not_called()
        block.set()
        self.wait(lambda:not controller.busy)
        self.assertFalse(self.executed.is_set())
