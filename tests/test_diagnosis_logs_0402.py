import unittest
from unittest.mock import patch,Mock
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication
from tests import test_ui as fixtures
class DiagnosisLogs0402(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    setUp=fixtures.UiTests.setUp
    tearDown=fixtures.UiTests.tearDown
    wait=fixtures.UiTests.wait
    def test_real_settings_diagnosis_button_reaches_logs_request(self):
        seen=[];self.window.tools.request_started.connect(lambda kind,operation:seen.append(kind))
        with patch('document_search.external.open_file'):
            dialog=self.window.prepare_settings('diagnosis');dialog.show();self.app.processEvents()
            self.assertTrue(dialog.logs_button.isEnabled());dialog.logs_button.click()
            self.wait(lambda:'logs' in seen)
            self.wait(lambda:not self.window.jobs)
    def test_parent_grants_foreground_before_child(self):
        from document_search.explorer_window import activate_native
        order=[];api=Mock();api.AllowSetForegroundWindow.side_effect=lambda pid:order.append('parent')
        def child(*args,**kw):order.append('child');return 0,'activated',''
        with patch('ctypes.windll',SimpleNamespace(user32=api),create=True),patch('document_search.powershell.run_powershell',side_effect=child):
            self.assertTrue(activate_native('C:/synthetic/logs'))
        self.assertEqual(order,['parent','child'])
