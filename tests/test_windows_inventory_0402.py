import json,threading,unittest,tempfile
from pathlib import Path
from unittest.mock import call,patch,Mock
from PySide6.QtWidgets import QApplication,QWidget
from types import SimpleNamespace
from document_search.drive.windows_shares import WindowsShares,Connection,WindowsShareError,occupied_text
from document_search.config.settings import Config,SettingsStore
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.network_shares_dialog import NetworkSharesDialog
from tests import test_network_dialog_0400 as fixtures
class NativeInventory0402(unittest.TestCase):
    def test_native_rows_occupied_reasons_and_cached_sessions(self):
        backend=WindowsShares();backend.invalidate_sessions()
        with patch.object(backend,'connected_connections',return_value=(Connection(r'\\nas.invalid\music','U:'),)),patch.object(backend,'remembered_connections',return_value=(Connection(r'\\nas.invalid\home','Z:',remembered=True,connected=False),)):
            rows=backend.native_connections();self.assertEqual(len(rows),2)
        with patch('document_search.drive.windows_shares.os.name','posix'):occupied=backend.occupied_letters(rows)
        self.assertEqual(occupied['Z:'],('connection',r'\\nas.invalid\home',True))
        self.assertIn('(remembered)',occupied_text(occupied['Z:']));self.assertIn(r'\\nas.invalid\home',occupied_text(occupied['Z:']))
        native=(Connection(r'\\nas.invalid\music'),Connection(r'\\nas.invalid\home','Z:'))
        with patch.object(backend,'connected_connections',return_value=native) as enumerate_rows,patch('document_search.powershell.run_powershell') as ps:
            first=backend.sessions(threading.Event());backend.sessions(threading.Event());self.assertEqual(enumerate_rows.call_count,1)
            self.assertEqual(first[0].remote,r'\\nas.invalid\music')
            self.assertEqual(len(first),1);ps.assert_not_called()
            backend.invalidate_sessions();backend.sessions(threading.Event());self.assertEqual(enumerate_rows.call_count,2)
        backend.invalidate_sessions()
    def test_session_result_cannot_repopulate_cache_after_an_action(self):
        backend=WindowsShares();backend.invalidate_sessions()
        def action(*args,**kwargs):backend.invalidate_sessions();return ()
        with patch.object(backend,'connected_connections',side_effect=action) as enumerate_rows:
            backend.sessions(threading.Event());backend.sessions(threading.Event());self.assertEqual(enumerate_rows.call_count,2)
        backend.invalidate_sessions()
    def test_unavailable_sessions_keep_drive_inventory_and_record_code(self):
        backend=WindowsShares();backend.invalidate_sessions();row=Connection(r'\\nas.invalid\music','V:')
        with patch.object(backend,'connected_connections',side_effect=WindowsShareError(5)),patch('document_search.diagnostics.event') as log:
            self.assertEqual(backend.sessions(threading.Event()),())
            self.assertEqual(log.call_args.kwargs,dict(source='sessions',code=5))
        with patch.object(backend,'native_connections',return_value=(row,)),patch.object(backend,'sessions',side_effect=WindowsShareError(5)):
            self.assertEqual(backend.connections('nas.invalid',threading.Event()),(row,))
        backend.invalidate_sessions()
    def test_disconnect_codes_are_logged_and_force_and_missing_profile(self):
        backend=WindowsShares();row=Connection(r'\\nas.invalid\music','U:',remembered=True)
        mpr=Mock();mpr.WNetCancelConnection2W.side_effect=[2401,0,2250,2250]
        with (patch.object(backend,'_mpr',return_value=mpr),
              patch('document_search.drive.explorer_labels.notify_drive') as notify,
              patch('document_search.diagnostics.event') as log):
            with self.assertRaisesRegex(WindowsShareError,'still open on U:'):backend.disconnect(row)
            backend.disconnect(row,force=True);self.assertEqual(mpr.WNetCancelConnection2W.call_args.args[-1],True)
            backend.disconnect(row)
            self.assertEqual([c.kwargs['code'] for c in log.call_args_list],[2401,0,2250])
            self.assertTrue(all(c.args[0]=='share_disconnect' for c in log.call_args_list))
            self.assertEqual(notify.call_args_list,[call('U:',added=False)]*2)
class Membership0402(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    dialog=fixtures.NetworkDialogTests.dialog
    def test_no_and_later_are_not_repeated(self):
        settings,backend,dialog=self.dialog();row=Connection(r'\\192.0.2.9\music','U:')
        answers=Mock(return_value='no');dialog.ask_address=answers
        for _ in range(3):dialog.present([row])
        self.assertEqual(answers.call_count,1);self.assertFalse(dialog.rows)
        config=Config.from_settings(settings.collect_values());self.assertIn('192.0.2.9',config.network_not_this_nas)
        settings2=SettingsDialog(config);self.addCleanup(settings2.close);second=NetworkSharesDialog(settings2,prefix='/music',backend=backend);self.addCleanup(second.close)
        second.ask_address=Mock();second.present([row]);second.ask_address.assert_not_called()
        dialog.rejected_servers.clear();dialog.asked_servers.clear();dialog.ask_address=Mock(return_value='later')
        for _ in range(3):dialog.present([row])
        self.assertEqual(dialog.ask_address.call_count,1)
    def test_unknown_write_is_warning_and_force_disconnect(self):
        settings,backend,dialog=self.dialog();dialog.show_access(dict(readable=True,writable=None,error='Code 401'))
        dialog.present([],access=None)
        self.assertEqual(dialog.nas_state.state,'warning');self.assertNotIn('401',dialog.nas_state.word.text());self.assertIn('401',dialog.nas_state.toolTip())
        row=Connection(r'\\nas.invalid\music','U:');dialog.present([row]);dialog.confirm=lambda *args:(True,False)
        backend.disconnect=Mock(side_effect=[WindowsShareError(2401,'U:'),None])
        dialog.disconnect_selected();self.assertEqual(dialog.private_action.text(),'Remove anyway …')
        dialog.private_action.click();self.assertTrue(backend.disconnect.call_args.kwargs['force'])
