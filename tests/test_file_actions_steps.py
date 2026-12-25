"""Steps of a file action: checks before it starts, decision after the route check, and handing over."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject

from document_search.drive.paths import Availability, ResolvedPath
from document_search.errors import ConfigurationError, UserCancelled
from document_search.preview.policy import MAX_DOWNLOAD_BYTES
from document_search.search.models import SearchHit
from document_search.ui.file_actions import FileActions

HIT = SearchHit('Example.pdf', '/example/Example.pdf', '/volume1/example/Example.pdf', False, 'pdf', 10, doc_id='1')
LOCAL = ResolvedPath('/local/Example.pdf', True, Availability.LOCAL)
SHARE = ResolvedPath(r'\\nas.example\example\Example.pdf', False, Availability.REMOTE)


class Actions(FileActions):
    """File actions with replaceable next steps and without the button in the status bar."""

    def __init__(self, window):
        QObject.__init__(self)
        self.window = window
        self.confirming = False
        self.pending_actions = {}
        self.pool = 'pool'
        self.show_folder = window.show_folder
        for name in ('perform', 'open_folder', 'reject_preview', 'update_path', 'refresh_route'):
            setattr(self, 'original_' + name, getattr(self, name))
            setattr(self, name, getattr(window.steps, name))


class ActionCase(unittest.TestCase):
    def setUp(self):
        self.window = w = Mock(name='window')
        self.service = w.service = Mock(spec_set=['confirm_preview', 'cache_capacity', 'resolver', 'preview', 'open',
                                                  'preview_confirmed', 'obtain_file', 'prepare_full_preview',
                                                  'preview_full', 'startfile', 'reveal_files', 'touch_cached'])
        self.service.preview_confirmed.return_value = False
        w._runtime = None
        w.demo = w.closing = False
        w.jobs = {}
        w.preview_id = w.action_id = None
        w.query_generation = 1
        w.transfers.manager.maximum = 2
        w.selected.return_value = (HIT, LOCAL)
        w.config = SimpleNamespace(open_smb_mb=1, open_smb_external_mb=1, open_download_confirm_mb=1,
                                   open_online_external_mb=1, office_executable='')
        self.started = []
        w.drive.action.side_effect = self.action
        for target in ('document_search.ui.file_actions.set_enabled', 'document_search.ui.office_preview.begin'):
            self.enterContext(patch(target, getattr(w, target.rsplit('.', 1)[1])))
        self.choice = self.enterContext(patch('document_search.ui.open_confirmation.confirm_remote_open',
                                              return_value='open'))
        self.actions = Actions(w)
        self.steps = w.steps

    def action(self, kind, run, ready, *, pool=None, finished=None):
        task = SimpleNamespace(identifier=len(self.started) + 7, cancelled=Event(), kind=kind, run=run, ready=ready,
                               finished=finished)
        self.started.append(task)
        return task

    def act(self, operation='open', hit=HIT):
        self.actions.act(hit, operation)
        return self.started[-1]

    def shown(self):
        return [call.args[0] for call in self.window.status.setText.call_args_list]


class PrepareTests(ActionCase):
    """The decision before the file is read."""

    def test_demo_without_a_resolver_uses_the_demo_service(self):
        w = self.window
        w.demo, w.service = True, Mock(spec_set=['preview', 'open'])
        event = object()
        self.actions.act(HIT, 'preview')
        name, hit, run = w.start_document_task.call_args.args
        self.assertEqual((name, hit), ('preview', HIT))
        run(event)
        w.service.preview.assert_called_once_with(HIT, event)
        self.actions.act(HIT)
        name, run = w.start.call_args.args
        self.assertEqual(name, 'open')
        run(event)
        w.service.open.assert_called_once_with(HIT)
        self.assertFalse(self.started or self.actions.pending_actions)

    def test_browser_action_for_other_types_opens_the_file(self):
        self.act('local_browser', replace(HIT, name='Example.docx', extension='docx')).ready((LOCAL, 10, False, None))
        self.assertEqual(self.steps.perform.call_args.args[1], 'open')
        self.act('local_browser').ready((LOCAL, 10, False, None))
        self.assertEqual(self.steps.perform.call_args.args[1], 'local_browser')

    def test_same_action_runs_once_and_the_number_is_limited(self):
        first = self.act()
        self.actions.act(HIT)
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.shown()[-1], 'This file is already being prepared or loaded for the chosen action.')
        self.act('folder')
        self.actions.act(HIT, 'local_browser')
        self.assertEqual(len(self.started), 2)
        self.window.drive.show_error.assert_called_once_with(
            'Too many file tasks. Finish or cancel running transfers first.')
        first.finished()
        self.assertEqual(len(self.actions.pending_actions), 1)

    def test_preview_replaces_the_running_preview(self):
        w, previous = self.window, SimpleNamespace(cancelled=Event())
        w.preview_id, w.jobs = 3, {3: previous}
        task = self.act('preview')
        self.assertTrue(previous.cancelled.is_set())
        self.assertEqual(w.preview_id, task.identifier)
        w.preview_timer.stop.assert_called_once_with()
        w.preview.set_state.assert_called_once_with('loading')
        w.preview.set_online.assert_called_once_with(True, busy=True)
        self.assertEqual([call.args[0] for call in w.activity.record.call_args_list], ['preview_acquire'])

    def test_outdated_results_do_nothing_and_release_the_action(self):
        def closing(task): self.window.closing = True
        def cancelled(task): task.cancelled.set()
        def other_account(task): self.window.service = Mock()
        def other_search(task): self.window.query_generation = 2
        def other_preview(task): self.window.preview_id = 99
        def other_selection(task): self.window.selected.return_value = (replace(HIT, share_path='/example/Other.pdf'), None)
        def no_selection(task): self.window.selected.return_value = (None, None)
        for change in (closing, cancelled, other_account, other_search, other_preview, other_selection, no_selection):
            with self.subTest(change.__name__):
                self.setUp()
                task = self.act('preview')
                change(task)
                task.ready((LOCAL, 10, False, None))
                self.steps.perform.assert_not_called()
                self.steps.reject_preview.assert_not_called()
                self.assertFalse(self.actions.pending_actions)

    def test_finished_check_frees_the_action_number(self):
        task = self.act()
        self.window.action_id = task.identifier
        task.ready((LOCAL, 10, False, None))
        self.assertIsNone(self.window.action_id)
        task.finished()
        self.assertEqual(len(self.actions.pending_actions), 1)
        self.steps.perform.call_args.kwargs['finished']()
        self.assertFalse(self.actions.pending_actions)

    def test_preview_limits_are_reported_in_the_preview(self):
        for limit, message in ((Mock(return_value=5), 'The file exceeds the technical preview limit.'),
                               (Mock(side_effect=ConfigurationError('No preview')), 'No preview')):
            with patch('document_search.preview.policy.preview_acquisition_limit', limit):
                self.act('preview').ready((LOCAL, 10, False, None))
            self.steps.reject_preview.assert_called_with(message, 'preview')
        self.act().ready((None, MAX_DOWNLOAD_BYTES + 1, True, None))
        self.steps.reject_preview.assert_called_with('The file exceeds the download limit.', 'open')
        self.actions.confirm = lambda hit, size: False
        self.act().ready((None, 10, True, None))
        self.steps.reject_preview.assert_called_with('Preview or provisioning canceled.', 'open')
        self.steps.perform.assert_not_called()
        self.assertFalse(self.actions.pending_actions)

    def test_folder_without_a_drive_opens_file_station(self):
        self.act('folder').ready((None, 10, True, None))
        parent, = self.window.drive.file_station.call_args.args
        self.assertEqual((parent.share_path, parent.name, parent.is_dir), ('/example', 'example', True))
        self.assertEqual(self.shown()[-1], 'Folder is not connected as a drive; opened in File Station.')
        self.act('folder').ready((SHARE, MAX_DOWNLOAD_BYTES + 1, True, None))
        self.assertEqual(self.steps.perform.call_args.args, (HIT, 'folder', SHARE))
        self.choice.assert_not_called()

    def test_remote_file_is_confirmed_and_the_limit_is_passed_on(self):
        self.act().ready((SHARE, 10, False, None))
        self.choice.assert_called_once_with(self.window, (HIT,), 10, 0, file_station=False, groups={'smb': (10, 0)},
                                            space=None, preview=False)
        values = self.steps.perform.call_args.kwargs
        self.assertEqual((values['make_space'], values['expected_access'], values['max_bytes']), (False, 'smb', 1_000_000))
        self.act().ready((None, None, True, None))
        self.assertEqual(self.choice.call_args.args[2:], (0, 1))
        self.assertTrue(self.choice.call_args.kwargs['file_station'])
        self.assertIsNone(self.steps.perform.call_args.kwargs['max_bytes'])
        self.service.preview_confirmed.return_value = True
        self.choice.reset_mock()
        self.act().ready((SHARE, 10, False, None))
        self.choice.assert_not_called()

    def test_answers_of_the_question(self):
        self.choice.return_value = 'file_station'
        self.act().ready((SHARE, 10, False, None))
        self.window.drive.file_station.assert_called_once_with(HIT)
        self.assertEqual(self.shown()[-1], 'File opened in File Station.')
        self.choice.return_value = 'cancel'
        self.act().ready((SHARE, 10, False, None))
        self.assertEqual(self.shown()[-1], 'File action canceled.')
        self.window.preview.show_message.assert_not_called()
        space = SimpleNamespace(needs_confirmation=True)
        self.act('preview').ready((LOCAL, 10, False, space))
        self.assertTrue(self.choice.call_args.kwargs['preview'])
        self.window.preview.show_message.assert_called_once_with('Preview not loaded.')
        self.window.preview.set_online.assert_called_with(True)
        self.steps.perform.assert_not_called()
        self.assertFalse(self.actions.confirming or self.actions.pending_actions)

    def test_window_closed_during_the_question(self):
        def close(*_args, **_values):
            self.assertTrue(self.actions.confirming)
            self.window.closing = True
            return 'open'
        self.choice.side_effect = close
        self.act().ready((SHARE, 10, False, None))
        self.steps.perform.assert_not_called()
        self.assertFalse(self.actions.confirming or self.actions.pending_actions)

    def test_preview_is_confirmed_only_for_the_selected_file(self):
        self.act('preview').ready((LOCAL, 10, False, None))
        self.service.confirm_preview.assert_called_once_with(HIT)
        self.assertEqual(self.steps.perform.call_args.args[1], 'preview')
        self.steps.perform.reset_mock()
        # Same file, but the selected row has been replaced meanwhile.
        self.window.selected.return_value = (replace(HIT, size=11), LOCAL)
        self.act('preview').ready((LOCAL, 10, False, None))
        self.steps.perform.assert_not_called()

    def test_failed_step_is_reported(self):
        self.steps.perform.side_effect = OSError('Synthetic failure')
        self.act().ready((LOCAL, 10, False, None))
        self.steps.reject_preview.assert_called_once_with('Synthetic failure', 'open')
        self.assertFalse(self.actions.pending_actions)

    def test_space_is_checked_only_for_files_that_need_the_cache(self):
        event = Event()
        for route, size, loading, operation, checked in (
                (None, 10, True, 'open', True), (None, None, True, 'open', True), (LOCAL, 10, False, 'open', False),
                (None, 10, True, 'folder', False), (None, MAX_DOWNLOAD_BYTES + 1, True, 'open', False)):
            self.service.cache_capacity.reset_mock()
            self.actions.pending_actions.clear()
            task = self.act(operation)
            with patch.object(self.actions, 'prepare', return_value=(route, size, loading)) as prepare:
                result = task.run(event)
            prepare.assert_called_once_with(HIT, event, service=self.service)
            self.assertEqual(self.service.cache_capacity.called, checked)
            self.assertEqual(result, (route, size, loading, self.service.cache_capacity.return_value if checked else None))


class PerformTests(ActionCase):
    """The step that reads, shows or opens the file."""

    def perform(self, operation, route, **values):
        self.actions.original_perform(HIT, operation, route, **values)
        return self.started[-1]

    def test_online_preview_uses_the_nas_preview(self):
        online = ResolvedPath('/local/Example.pdf', True, Availability.ONLINE)
        self.service.obtain_file.return_value = online
        event = Event()
        route, preview = self.perform('preview', online, make_space=True, expected_access='online').run(event)
        self.assertEqual((route, preview), (online, self.service.preview_full.return_value))
        self.service.preview_full.assert_called_once_with(HIT, self.service.prepare_full_preview.return_value, event)
        values = self.service.obtain_file.call_args.kwargs
        self.assertEqual({key: values[key] for key in ('make_space', 'expected_access', 'provider')},
                         dict(make_space=True, expected_access='online', provider=True))
        self.service.touch_cached.assert_called_once_with(HIT, online)

    def test_no_route_and_cancelled(self):
        self.service.obtain_file.return_value = None
        with self.assertRaisesRegex(ConfigurationError, 'No checked access path available'):
            self.perform('open', None).run(Event())
        self.service.obtain_file.return_value = LOCAL
        cancelled = Event()
        cancelled.set()
        with self.assertRaises(UserCancelled):
            self.perform('open', LOCAL).run(cancelled)
        task = self.perform('open', LOCAL)
        self.window.service = Mock()
        with self.assertRaises(UserCancelled):
            task.run(Event())

    def test_browser_reads_a_placeholder_first(self):
        folder = self.enterContext(TemporaryDirectory())
        file = Path(folder) / 'Example.pdf'
        file.write_bytes(b'x' * 10)
        online = ResolvedPath(str(file), True, Availability.ONLINE)
        self.service.obtain_file.return_value = online
        with patch('document_search.drive.windows_files.open_in_browser') as opened:
            self.assertEqual(self.perform('local_browser', online, max_bytes=5).run(Event()), (online, None))
            opened.assert_called_once_with(str(file))
            self.assertEqual(self.service.obtain_file.call_args.kwargs['max_bytes'], 5)
            with patch('document_search.preview.policy.MAX_DOWNLOAD_BYTES', 9), \
                    patch('document_search.ui.file_actions.MAX_DOWNLOAD_BYTES', 9), \
                    self.assertRaisesRegex(ConfigurationError, 'download limit'):
                self.perform('local_browser', online).run(Event())
            opened.assert_called_once()

    def test_result_of_an_outdated_action_is_ignored(self):
        task = self.perform('open', LOCAL)
        self.window.action_id = task.identifier
        task.cancelled.set()
        task.ready((LOCAL, None))
        self.steps.update_path.assert_not_called()
        task.cancelled.clear()
        task.ready((LOCAL, None))
        self.assertIsNone(self.window.action_id)
        self.steps.update_path.assert_called_once_with(HIT, LOCAL, keep_visible=True)
        self.window.open_preview.opened.assert_called_once_with(task.identifier)


if __name__ == '__main__':
    unittest.main()
