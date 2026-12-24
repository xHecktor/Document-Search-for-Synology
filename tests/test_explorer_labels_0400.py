"""Windows connection and Explorer APIs are faked; no native mappings are changed."""
import ctypes
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest
from document_search.drive.windows_shares import Connection, WindowsShares
from document_search.drive.explorer_labels import update_explorer_label, notify_drive, SHCNE_DRIVEREMOVED, SHCNE_DRIVEADD, SHCNE_UPDATEDIR, SHCNF_PATHW, SHCNF_IDLIST, CSIDL_DRIVES


class ExplorerTests(unittest.TestCase):
    def test_remembered_other_share_is_forgotten_before_connect_and_label(self):
        backend=WindowsShares();calls=[]
        previous=Connection(r'\\nas.invalid\docker','Z:',remembered=True,connected=False)
        backend.remembered_connections=lambda:(previous,)
        backend.forget_remembered=lambda row:calls.append(('forget',row.remote))
        mpr=Mock();mpr.WNetAddConnection3W.side_effect=lambda *args:(calls.append(('connect',)),0)[1]
        with patch.object(backend,'_mpr',return_value=mpr), \
             patch('document_search.drive.explorer_labels.update_explorer_label',side_effect=lambda *args:calls.append(('label',*args))):
            backend.connect(r'\\nas.invalid\photo','Z:')
        self.assertEqual(calls,[('forget',previous.remote),('connect',),('label',r'\\nas.invalid\photo','Z:')])

    def test_same_share_is_not_forgotten(self):
        backend=WindowsShares();row=Connection(r'\\nas.invalid\photo','Z:',remembered=True)
        mpr=Mock();mpr.WNetAddConnection3W.return_value=0
        with patch.object(backend,'remembered_connections',return_value=(row,)), \
             patch.object(backend,'forget_remembered') as forget,patch.object(backend,'_mpr',return_value=mpr), \
             patch('document_search.drive.explorer_labels.update_explorer_label'):
            backend.connect(r'\\NAS.INVALID\PHOTO','z:')
        forget.assert_not_called()

    def test_registry_label_uses_new_share(self):
        registry=Mock();shell=Mock();key=Mock()
        registry.CreateKeyEx.return_value.__enter__=Mock(return_value=key)
        registry.CreateKeyEx.return_value.__exit__=Mock(return_value=False)
        with patch.dict('sys.modules',winreg=registry), \
             patch('document_search.drive.explorer_labels.os',SimpleNamespace(name='nt')), \
             patch('document_search.drive.explorer_labels.ctypes.WinDLL',return_value=shell,create=True), \
             patch('document_search.drive.explorer_labels.diagnostics.event') as record:
            update_explorer_label(r'\\nas.invalid\photo','Z:')
        self.assertEqual(registry.CreateKeyEx.call_args.args[1],r'Software\Microsoft\Windows\CurrentVersion\Explorer\MountPoints2\##nas.invalid#photo')
        registry.SetValueEx.assert_called_once_with(key,'_LabelFromReg',0,registry.REG_SZ,'photo')
        shell.SHChangeNotify.assert_not_called()
        self.assertEqual(record.call_args.kwargs['code'],0)

    def test_drive_change_refreshes_this_pc_and_frees_pidl(self):
        for added,event in ((True,SHCNE_DRIVEADD),(False,SHCNE_DRIVEREMOVED)):
            with self.subTest(added=added):
                shell=Mock();ole=Mock();calls=[]
                def pidl(owner,folder,output):
                    self.assertEqual(folder,CSIDL_DRIVES)
                    ctypes.cast(output,ctypes.POINTER(ctypes.c_void_p))[0]=42
                    return 0
                shell.SHGetSpecialFolderLocation.side_effect=pidl
                shell.SHChangeNotify.side_effect=lambda event,flags,first,second:calls.append((event,flags,ctypes.wstring_at(first) if flags==SHCNF_PATHW else first.value,second))
                with patch('document_search.drive.explorer_labels.os',SimpleNamespace(name='nt')),patch('document_search.drive.explorer_labels.ctypes.WinDLL',side_effect=lambda name,**kw:shell if name=='shell32' else ole,create=True):
                    notify_drive('Z:',added=added)
                self.assertEqual(calls,[(event,SHCNF_PATHW,'Z:\\',None),(SHCNE_UPDATEDIR,SHCNF_IDLIST,42,None)])
                self.assertEqual(ole.CoTaskMemFree.call_args.args[0].value,42)

    def test_native_notifications_follow_success_only(self):
        backend=WindowsShares();mpr=Mock();row=Connection(r'\\nas.invalid\synthetic','Z:')
        with patch.object(backend,'_mpr',return_value=mpr),patch.object(backend,'remembered_connections',return_value=()),patch('document_search.drive.explorer_labels.update_explorer_label'),patch('document_search.drive.explorer_labels.notify_drive') as notify:
            mpr.WNetAddConnection3W.return_value=0;backend.connect(row.remote,row.local)
            notify.assert_called_once_with('Z:',added=True)
            notify.reset_mock();mpr.WNetCancelConnection2W.return_value=0;backend.disconnect(row)
            notify.assert_called_once_with('Z:',added=False)
            notify.reset_mock();mpr.WNetCancelConnection2W.return_value=5
            from document_search.drive.windows_shares import WindowsShareError
            with self.assertRaises(WindowsShareError):backend.disconnect(row)
            notify.assert_not_called()

    def test_label_failure_is_separate_from_successful_network_connection(self):
        registry=Mock();registry.CreateKeyEx.side_effect=PermissionError(5,'synthetic')
        with patch.dict('sys.modules',winreg=registry), \
             patch('document_search.drive.explorer_labels.os',SimpleNamespace(name='nt')), \
             patch('document_search.drive.explorer_labels.diagnostics.event') as record:
            update_explorer_label(r'\\nas.invalid\photo','Z:')
        self.assertEqual(record.call_args.kwargs['outcome'],'failed')

    def test_synthetic_reference_has_real_large_size_and_never_overwrites(self):
        from scripts.test_package.manual_check_0400 import build, LARGE_BYTES, LARGE
        with tempfile.TemporaryDirectory() as directory:
            folder=build(directory)
            self.assertEqual((folder/LARGE).stat().st_size,LARGE_BYTES)
            with (folder/LARGE).open('rb') as stream:self.assertIn(b'Synthetischer',stream.read(100))
            with self.assertRaises(FileExistsError):build(directory)
        with self.assertRaises(ValueError):build(r'\\nas.invalid\photo')
