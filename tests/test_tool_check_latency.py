"""Program detection runs in the pool and reuses results for unchanged paths."""
from dataclasses import replace
from pathlib import Path
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtTest import QTest
from document_search.ui.tool_updates import ToolUpdates
from document_search.config.settings import Config
from document_search.external_tools import ToolInfo


class CheckCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_program_detection_is_off_thread_cached_and_invalidated_by_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            window=QWidget();window.config=Config();window.settings_store=SimpleNamespace(path=Path(directory)/'settings.json')
            window.request_id=0;window.demo=False;window.closing=False
            calls=[];gui=threading.get_ident()
            class Catalog:
                def quick_info(self,key):calls.append(threading.get_ident());return ToolInfo(key,status='Synthetic result')
            manager=ToolUpdates(window,Catalog())
            def wait():
                deadline=time.monotonic()+3
                while manager.busy and time.monotonic()<deadline:QTest.qWait(5)
                self.assertFalse(manager.busy)
            try:
                manager.ensure_checked('abbyy');wait()
                self.assertEqual(len(calls),1);self.assertNotEqual(calls[0],gui)
                manager.ensure_checked('abbyy');self.assertFalse(manager.busy);self.assertEqual(len(calls),1)
                manager.check('abbyy');wait();self.assertEqual(len(calls),2)
                window.config=replace(window.config,abbyy_executable='synthetic-program.exe')
                manager.ensure_checked('abbyy');wait();self.assertEqual(len(calls),3)
            finally:
                manager.cancel();manager.pool.waitForDone();window.close()


if __name__=='__main__':unittest.main()
