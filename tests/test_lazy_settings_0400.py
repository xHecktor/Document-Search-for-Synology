import unittest
from PySide6.QtWidgets import QApplication
from document_search.ui.dialogs import SettingsDialog
from document_search.config.settings import Config
class LazySettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_unvisited_pages_are_preserved_and_build_once(self):
        config=Config(dsm_url='https://nas.invalid',username='synthetic',history_limit=314,ocr_timeout_seconds=777,preview_local_mb=123)
        dialog=SettingsDialog(config);self.addCleanup(dialog.close)
        self.assertEqual(dialog._built_pages,{'general'});self.assertEqual(Config.from_settings(dialog.collect_values()),config)
        dialog.tabs.set_page('connection')
        dialog.url.setText('https://new.invalid');values=dialog.collect_values()
        self.assertEqual(values['dsm_url'],'https://new.invalid');self.assertEqual(values['history_limit'],314)
        for key in ('storage','search','files','processing','programs','diagnosis'):
            from document_search.ui.settings_pages import ensure_page
            ensure_page(dialog,key);before=len(dialog.findChildren(__import__('PySide6.QtWidgets',fromlist=['QWidget']).QWidget))
            ensure_page(dialog,key);self.assertEqual(before,len(dialog.findChildren(__import__('PySide6.QtWidgets',fromlist=['QWidget']).QWidget)))
        self.assertEqual(dialog.collect_values()['ocr_timeout_seconds'],777)
