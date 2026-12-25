"""Results and errors of actions and pages (``ui/main/search_actions.py``), without a window."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QPushButton

from document_search.ui.main import search_actions
from document_search.ui.main.state import SearchProgress
from document_search.ui.main.tools import LOG_FOLDER_PATH_ONLY


class ActionCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.log = log = Mock()
        self.offline = False
        self.progress = SearchProgress(stalled_offset=None, count_error='old', last_results=object())
        self.settings = SimpleNamespace(connection_status=log.connection_status, update_status=log.update_status,
                                        office_status=log.office_status, office_install_button=QPushButton())
        self.settings.office_install_button.setEnabled(False)
        self.addCleanup(self.settings.office_install_button.deleteLater)
        log.model.rows = []
        log.service.sessions.return_value = SimpleNamespace(last_auth_result=None)
        log.storage.matches_dialog.return_value = False
        self.dialogs = SimpleNamespace(settings_dialog=self.settings)
        self.tasks = SimpleNamespace(action_id=7)
        self.runtime = SimpleNamespace(demo=False, service=log.service, settings_store=SimpleNamespace(path='settings.json'))
        context = SimpleNamespace(dialogs=self.dialogs, runtime=self.runtime, search_progress=self.progress, tasks=self.tasks,
                                  services=SimpleNamespace(storage=log.storage, open_preview=log.open_preview))
        actions = {name: getattr(log, name) for name in search_actions.SearchActionsActions.__dataclass_fields__}
        actions['is_offline'] = lambda: self.offline
        self.part = search_actions.SearchActions(
            SimpleNamespace(dialog_parent=None, model=log.model, status=log.status), context,
            search_actions.SearchActionsActions(**actions))

    def names(self):
        """Calls in order, without the queries of the state."""
        return [name for name, _, _ in self.log.mock_calls if name not in ('service.sessions', 'storage.matches_dialog')]

    def status(self):
        return self.log.status.setText.call_args.args[0]


class CompletedTests(ActionCase):
    def test_session_checks_keep_the_running_action(self):
        self.part.complete_action(1, 'session_evidence', None)
        self.assertEqual(self.names(), [])
        self.part.complete_action(1, 'session_check', None)
        self.assertEqual(self.names(), ['set_connection_status', 'connection_checked.emit'])
        self.assertEqual(self.tasks.action_id, 7)

    def test_result_of_an_older_action_changes_nothing(self):
        self.part.complete_action(1, 'open', None)
        self.assertEqual(self.names(), ['open_preview.opened'])
        self.assertEqual(self.tasks.action_id, 7)

    def test_each_action_shows_its_result(self):
        cases = (('forget_device', 'Local device trust', []),
                 ('open', 'Windows open request sent.', []),
                 ('connection', 'HTTPS connection', ['connection_status.setText', 'connection_checked.emit', 'start']),
                 ('shortcut', 'Desktop shortcut created.', ['update_status.setText']),
                 ('logs', 'Log folder opened.', ['update_status.setText']),
                 ('other', 'Action completed.', []))
        for kind, text, calls in cases:
            with self.subTest(kind=kind):
                self.log.reset_mock()
                self.tasks.action_id = 7
                self.part.complete_action(7, kind, None)
                self.assertTrue(self.status().startswith(text))
                before = ['open_preview.opened'] if kind == 'open' else []
                self.assertEqual(self.names(), before + ['status.setText'] + calls + ['busy'])
                self.assertIsNone(self.tasks.action_id)
        self.dialogs.settings_dialog = None
        self.tasks.action_id = 7
        self.log.reset_mock()
        self.part.complete_action(7, 'logs', None)
        self.assertEqual(self.names(), ['status.setText', 'busy'])

    def test_sign_in_continues_loading_and_names_missing_device_trust(self):
        self.log.storage.matches_dialog.return_value = True
        self.log.service.sessions.return_value.last_auth_result = {'device_requested': True}
        self.progress.stalled_offset = 0
        self.part.complete_action(7, 'login', None)
        self.assertEqual(self.names(), ['status.setText', 'connection_checked.emit', 'set_connection_status', 'start',
                                        'storage.refresh', 'status.setText', 'resume_loading', 'busy'])
        self.assertIn('DSM did not return device trust', self.status())
        for registered in ('device_registered', 'device_used'):
            self.log.service.sessions.return_value.last_auth_result = {'device_requested': True, registered: True}
            self.tasks.action_id = 7
            self.part.complete_action(7, 'login', None)
            self.assertEqual(self.status(), 'Signed in. You can start searching.')

    def test_demo_reports_no_checked_connection(self):
        self.runtime.demo = True
        self.part.complete_action(7, 'connection', None)
        self.log.connection_checked.emit.assert_not_called()

    def test_sign_out_forgets_the_results(self):
        self.progress.count_state, self.progress.end_state = 'confirmed', 'observed'
        self.progress.reported_total = 9
        self.part.complete_action(7, 'logout', None)
        self.assertEqual(self.names(), ['status.setText', 'set_connection_status', 'model.clear', 'clear_preview', 'busy'])
        self.log.set_connection_status.assert_called_once_with('logged_out')
        self.assertEqual(self.progress, SearchProgress(reported_total=9))


class FailedTests(ActionCase):
    def test_session_check_tells_a_rejected_password_from_no_connection(self):
        for code, status in (('password_rejected', 'password_rejected'), ('offline', 'offline')):
            with patch('document_search.ui.main.connection.session_code', return_value=code):
                self.part.fail_action(1, 'session_check', 'reason', False)
            self.log.set_connection_status.assert_called_with(status, detail='reason')
        self.log.reset_mock()
        self.part.fail_action(1, 'session_evidence', 'reason', False)
        self.assertEqual(self.names(), [])
        self.part.fail_action(1, 'session_evidence', 'reason', True)
        self.assertEqual(self.names(), ['session_expired'])

    def test_failed_opening_ends_only_its_own_action(self):
        self.part.fail_action(1, 'open', 'reason', False)
        self.assertEqual(self.names(), ['status.setText', 'status.show'])
        self.assertEqual(self.tasks.action_id, 7)
        self.log.reset_mock()
        self.part.fail_action(7, 'open', 'reason', True)
        self.assertEqual(self.names(), ['status.setText', 'status.show', 'busy', 'session_expired'])
        self.assertIsNone(self.tasks.action_id)

    def test_failed_page_keeps_the_position(self):
        self.progress.fetch_id, self.progress.fetch_offset, self.progress.loading = 5, 40, True
        self.part.fail_action(4, 'fetch', 'reason', False)
        self.assertEqual(self.names(), [])
        self.part.fail_action(5, 'fetch', 'Error (Code 1600)', False)
        self.assertEqual(self.names(), ['observe_connection_error', 'status.setText', 'status.setText', 'busy'])
        self.assertIn('error 1600', self.status())
        progress = self.progress
        self.assertEqual((progress.fetch_id, progress.loading, progress.paused, progress.stalled_offset,
                          progress.universal_error, progress.nas_end, progress.fetched_variants),
                         (None, False, True, 40, 'Error (Code 1600)', None, {0}))
        self.assertEqual(self.tasks.action_id, 7)

    def test_failed_page_after_many_results_is_the_end(self):
        universal, drive = SimpleNamespace(source='universal'), SimpleNamespace(source='drive')
        self.log.model.rows = [(universal, None)] * 1000 + [(drive, None)]
        for expired, nas_end, offset, error in ((True, None, 40, 'reason'), (False, 1000, None, '')):
            self.progress.fetch_id, self.progress.fetch_offset, self.progress.step_done = 5, 40, True
            with patch.object(search_actions.diagnostics, 'event') as event:
                self.part.fail_action(5, 'fetch', 'reason', expired)
            self.assertEqual((self.progress.nas_end, self.progress.stalled_offset, self.progress.universal_error,
                              self.progress.step_done), (nas_end, offset, error, expired))
            self.assertEqual(event.call_count, 0 if expired else 1)

    def test_errors_appear_in_the_open_settings(self):
        cases = (('connection', ['connection_status.setText']), ('shortcut', ['update_status.setText']),
                 ('logs', ['update_status.setText']), ('office_probe', ['office_status.setText']),
                 ('office_install', ['office_status.setText']), ('login', []))
        for kind, calls in cases:
            with self.subTest(kind=kind):
                self.log.reset_mock()
                self.tasks.action_id = 7
                self.part.fail_action(7, kind, 'reason', False)
                self.assertEqual(self.names(), ['status.setText'] + calls + ['busy'])
                self.assertEqual(self.status(), 'reason')
        self.assertTrue(self.settings.office_install_button.isEnabled())
        self.tasks.action_id = 7
        self.part.fail_action(7, 'logs', LOG_FOLDER_PATH_ONLY, False)
        self.log.update_status.setText.assert_called_with('Open the log folder using the path shown.')
        self.dialogs.settings_dialog = None
        self.tasks.action_id = 7
        self.log.reset_mock()
        self.part.fail_action(7, 'connection', 'reason', False)
        self.assertEqual(self.names(), ['status.setText', 'busy'])

    def test_failed_sign_out_still_clears_the_window(self):
        self.progress.end_state = 'observed'
        self.offline = True
        self.part.fail_action(7, 'logout', 'reason', True)
        self.assertEqual(self.names(), ['status.setText', 'model.clear', 'clear_preview', 'status.setText',
                                        'session_expired', 'busy', 'show_offline'])
        self.assertEqual(self.status(), 'Local session removed; DSM sign-out could not be confirmed.')
        self.assertEqual((self.progress.last_results, self.progress.end_state, self.progress.count_error),
                         (None, 'observed', 'old'))

    def test_error_of_an_older_action_changes_nothing(self):
        self.part.fail_action(1, 'connection', 'reason', True)
        self.assertEqual(self.names(), [])
        self.assertEqual(self.tasks.action_id, 7)


del ActionCase

if __name__ == '__main__':
    unittest.main()
