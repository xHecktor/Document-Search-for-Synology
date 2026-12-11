import unittest
from types import SimpleNamespace as S
from unittest.mock import Mock,patch
from document_search.explorer_window import activate_folder
from document_search import external
class ExplorerTests(unittest.TestCase):
    def test_existing(self):
        window=S(Document=S(Folder=S(Self=S(Path=r'C:\synthetic\logs'))),HWND=42)
        api=Mock();api.IsIconic.return_value=True
        self.assertTrue(activate_folder('c:/synthetic/logs',shell=S(Windows=lambda:[window]),user32=api))
        api.ShowWindow.assert_called_once_with(42,9);api.SetForegroundWindow.assert_called_once_with(42)
    def test_open_fallback(self):
        opener=Mock()
        with patch('document_search.external.os.name','nt'),patch('document_search.external.os.path.isdir',return_value=True),patch('document_search.explorer_window.activate_folder',return_value=False):
            external.open_file('C:/synthetic/logs',opener)
        opener.assert_called_once_with('C:/synthetic/logs')
