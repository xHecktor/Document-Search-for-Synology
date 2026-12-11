"""Embedded selection stores only a name, no implicit process or NAS call."""
from pathlib import Path
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from document_search.external_tools import ToolInfo
from document_search.ocr.abbyy_tasks import TaskFile
from document_search.ui.dialogs import SettingsDialog
from tests import test_ui as fixture


class AbbyyUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    def test_tasks_live_in_processing_and_programs_only_links_there(self):
        from document_search.ui.dialogs import SettingsDialog
        w=self.window;dialog=SettingsDialog(w.config,w)
        try:
            panel=dialog.components.abbyy_tasks
            self.assertFalse(hasattr(panel,'tasks'))
            self.assertEqual(panel.open.text(),'Aufgaben in der Dokumentenverarbeitung')
            tasks=dialog.processing_tasks
            self.assertEqual(tasks.table.columnCount(),3)
            self.assertEqual(len(tasks.form.rows),12)
        finally:dialog.close()
    def test_hot_folder_launch_requires_click_and_has_no_arguments(self):
        from types import SimpleNamespace
        w=self.window
        with patch('document_search.ocr.abbyy.AbbyyProvider.capabilities',return_value=SimpleNamespace(hot_folder='C:/Synthetisch/HotFolder.exe')),patch('document_search.external.open_program') as launch:
            dialog=SettingsDialog(w.config,w);dialog.tabs.set_page('programs');dialog.show();dialog.extra_components.table.setCurrentCell(dialog.extra_components.keys.index('abbyy'),0);self.app.processEvents()
            launch.assert_not_called();dialog.extra_components.abbyy_start.click()
            launch.assert_called_once_with('C:/Synthetisch/HotFolder.exe');dialog.close()

    def test_finished_abbyy_job_refreshes_the_shared_page_counter(self):
        from document_search.ui.pdf_audit_dialog import OcrThread
        from dataclasses import replace
        w=self.window;dialog=w.open_pdf_audit()
        dialog.worker=OcrThread(replace(w.config,ocr_engine='abbyy'),(),False,dialog)
        with patch.object(w.tool_updates,'check') as check:
            dialog.on_worker_finished();check.assert_called_once_with('abbyy')
        dialog.close()
