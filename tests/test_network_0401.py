import unittest,threading
from unittest.mock import Mock,patch
from document_search.drive.windows_shares import WindowsShares,Connection,known_servers,private_candidate,matching_connection,WindowsShareError
from document_search.config.settings import Config
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.network_shares_dialog import NetworkSharesDialog
from PySide6.QtWidgets import QApplication
from tests.test_network_dialog_0400 import DialogWindows
class Network0401(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_auth_retry_and_subfolder(self):
        backend=WindowsShares();mpr=Mock();mpr.WNetAddConnection3W.side_effect=[5,0]
        with (patch.object(backend,'_mpr',return_value=mpr),
              patch.object(backend,'remembered_connections',return_value=()),
              patch('document_search.drive.explorer_labels.update_explorer_label'),
              patch('document_search.drive.explorer_labels.notify_drive'),
              patch('document_search.diagnostics.event') as log):
            backend.connect(r'\\nas.invalid\home\Drive','X:')
            self.assertEqual([c.args[-1] for c in mpr.WNetAddConnection3W.call_args_list],[9,25])
            self.assertEqual([c.kwargs['code'] for c in log.call_args_list],[5,0])
            mpr.WNetAddConnection3W.side_effect=[1223]
            with self.assertRaisesRegex(WindowsShareError,'cancelled'):backend.connect(r'\\nas.invalid\home')
    def test_identity_and_longest(self):
        resolved=known_servers('https://nas.invalid',('192.0.2.9',),resolver=lambda *args:[(0,0,0,0,('192.0.2.8',0))])
        self.assertIn('192.0.2.8',resolved)
        self.assertTrue(private_candidate(Connection(r'\\192.0.2.9\home','Z:'),['/home']))
        rows=[Connection(r'\\nas.invalid\home','Z:'),Connection(r'\\nas.invalid\home\Drive','X:')]
        self.assertEqual(matching_connection('/home/Drive/Docs',rows)[1],r'X:\Docs')
        routes=[Connection(r'\\nas.invalid\home','Z:',remembered=True,connected=False),Connection(r'\\nas.invalid\home','','synthetic')]
        self.assertTrue(matching_connection('/home',routes)[0].connected)
    def make(self,**kwargs):
        settings=SettingsDialog(Config(dsm_url='https://nas.invalid'));settings.tabs.set_page('storage');self.addCleanup(settings.close)
        backend=DialogWindows();dialog=NetworkSharesDialog(settings,prefix='/home/Drive',backend=backend,**kwargs);self.addCleanup(dialog.close)
        return settings,backend,dialog
    def test_private_confirmation_and_reserved_letter(self):
        settings,backend,dialog=self.make();dialog.tree.select_path('/home');dialog.ask_address=lambda server:'yes'
        dialog.present([Connection(r'\\192.0.2.9\home','Z:',remembered=True,connected=False)],occupied={'Z:':('connection',r'\\192.0.2.9\home',True)})
        self.assertIn('192.0.2.9',settings.collect_values()['network_shares']['servers'])
        self.assertEqual(dialog.letter.currentData(),'Z:');self.assertEqual(dialog.connect_button.text(),'Connect')
        dialog.connect_share();self.assertEqual(backend.calls[-1][2],'Z:')
    def test_subfolder_without_letter_and_return(self):
        settings,backend,dialog=self.make(return_to_mapping=True);dialog.present([],occupied={})
        self.assertTrue(dialog.use_app.isHidden());dialog.letter.setCurrentIndex(0);dialog.connect_share()
        self.assertEqual(backend.calls[-1],('connect',r'\\nas.invalid\home',''))
        self.assertEqual(dialog.result_remote,r'\\nas.invalid\home\Drive');self.assertEqual(settings.mappings.rowCount(),0)
    def test_address_updates_only_after_success(self):
        settings,backend,dialog=self.make();dialog.tree.select_path('/home');settings.add_mapping('/home/Drive',r'\\nas.invalid\home\Drive','SMB')
        dialog.present([Connection(r'\\nas.invalid\home','Z:')]);dialog.confirm=lambda *a:(True,False)
        dialog.replace_address('192.0.2.9')
        self.assertEqual(settings.mapping_root(0),r'\\192.0.2.9\home\Drive')
    def test_address_question_is_marked_for_the_testlauf_dialog_guard(self):
        # Task 43 D3: the Testlauf recognises the question by a property, not by its German title.
        settings,backend,dialog=self.make();seen=[]
        with patch('document_search.ui.network_shares_dialog.MessageDialog.exec',lambda question:seen.append(question.property('question')) or 0):
            self.assertEqual(dialog.ask_address('192.0.2.9'),'later')
        self.assertEqual(seen,['nas_address'])
    def test_app_state_link_replaces_checkbox(self):
        # Teil M5 (0451d): kein Kästchen; „In der App“ zeigt den Stand, ohne Zuordnung ein Link.
        settings,backend,dialog=self.make();dialog.update_route()
        self.assertTrue(dialog.use_app.isHidden());self.assertFalse(dialog.zuordnen.isHidden())
        settings.add_mapping('/home/Drive',dialog.remote(),'SMB');dialog.update_route()
        self.assertTrue(dialog.zuordnen.isHidden());self.assertEqual(dialog.app_state.word.text(),'In the app: mapped (/home/Drive)')

    def test_operations_wait_for_worker_and_stale_result_is_ignored(self):
        settings,backend,dialog=self.make();operations=[]
        class Controller:
            def run(self,kind,operation,receiver):operations.append((kind,operation));return len(operations)
            def cancel_task(self,identifier):pass
        dialog.controller=Controller()
        with patch.object(backend,'connections',wraps=backend.connections) as connections:
            dialog.refresh();connections.assert_not_called()
        old=dialog.pending
        dialog.address.setCurrentText('other.invalid')
        dialog.completed(old,'windows_shares',(True,('/home/Drive','nas.invalid',{'nas.invalid'},[],{},None,None)))
        self.assertFalse(dialog.checked)
    def test_each_windows_error_is_visible_and_cancelled_probe_is_quiet(self):
        from document_search.errors import UserCancelled
        settings,backend,dialog=self.make()
        for code in (5,53,67,86,1219,1223,1326,9999):
            dialog.show_error(WindowsShareError(code))
            self.assertIn(str(code),dialog.notice.text.text())
            self.assertFalse(dialog.notice.isHidden())
        dialog.notice.hide();dialog.show_error(UserCancelled());self.assertTrue(dialog.notice.isHidden())
    def test_disconnect_failure_preserves_mapping(self):
        from document_search.errors import ConfigurationError
        settings,backend,dialog=self.make();dialog.tree.select_path('/home');settings.add_mapping('/home',r'\\nas.invalid\home','SMB')
        dialog.present([Connection(r'\\nas.invalid\home','Z:')]);dialog.confirm=lambda *a:(True,True)
        with patch.object(backend,'disconnect',side_effect=ConfigurationError('Synthetic failure')):dialog.disconnect_selected()
        self.assertEqual(settings.mapping_root(0),r'\\nas.invalid\home')

    def test_adopted_private_address_updates_warning(self):
        settings,backend,dialog=self.make();dialog.tree.select_path('/home')
        dialog.allowed.add('192.0.2.9')
        dialog.present([Connection(r'\\192.0.2.9\home','Z:')])
        self.assertEqual(dialog.address_value(),'192.0.2.9')
        self.assertNotIn('Öffentliche Adresse',dialog.address_note.text.text())

    def test_restore_with_new_address_confirms_and_moves_all_affected_mappings(self):
        settings,backend,dialog=self.make();dialog.tree.select_path('/home')
        settings.add_mapping('/home/Drive',r'\\nas.invalid\home\Drive','SMB')
        settings.add_mapping('/documents',r'\\nas.invalid\home\Documents','SMB')
        dialog.address.setCurrentText('192.0.2.9')
        dialog.present([Connection(r'\\nas.invalid\home','Z:',remembered=True,connected=False)])
        dialog.confirm=lambda *a:(False,False);dialog.connect_share();self.assertFalse(backend.calls)
        dialog.confirm=lambda *a:(True,False);dialog.connect_share()
        self.assertEqual(settings.mapping_root(0),r'\\192.0.2.9\home\Drive')
        self.assertEqual(settings.mapping_root(1),r'\\192.0.2.9\home\Documents')
        self.assertIn('effective after saving',dialog.app_state.word.text())
    def test_inherited_mapping_shows_actual_windows_route(self):
        settings,backend,dialog=self.make();settings.add_mapping('/home',r'\\nas.invalid\home','SMB')
        dialog.present([Connection(r'\\nas.invalid\home','Z:')])
        self.assertEqual(dialog.effective_mapping()[1],r'\\nas.invalid\home\Drive')
        # Runde nach 0460g (5e, Entwurf 0451e B): Zustand nennt den NAS-Ordner, keinen Windows-Pfad.
        self.assertEqual(dialog.app_state.word.text(),'In the app: mapped (/home)')
        self.assertIsNone(dialog.current_mapping())

    def test_mapping_status_comes_from_native_enumeration(self):
        backend=WindowsShares()
        rows=(Connection(r'\\nas.invalid\home','Z:',remembered=True,connected=False),Connection(r'\\nas.invalid\home\Drive','X:'))
        with patch.object(backend,'native_connections',return_value=rows),patch.object(backend,'sessions',return_value=()),patch('document_search.powershell.run_powershell') as run:
            actual=backend.connections('',threading.Event())
        self.assertFalse(actual[0].connected);self.assertTrue(actual[1].connected);run.assert_not_called()
