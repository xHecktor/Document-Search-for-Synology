"""Preparing downloads and showing their state."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow

from document_search.drive.paths import Availability, ResolvedPath
from document_search.errors import ConfigurationError, UserCancelled
from document_search.preview.policy import MAX_DOWNLOAD_BYTES
from document_search.search.models import SearchHit
from document_search.ui.kit import STATE_ROLE
from document_search.ui.message_dialog import MessageBox
from document_search.ui.transfers import Downloads

ACCOUNT = SimpleNamespace(id='first', name='Example account', color='#336699')


def hit(name, **values):
    return SearchHit(name, '/example/' + name, '', False, 'bin', values.pop('size', 10), '1', doc_id=name,
                     account_id='first', **values)


def row(identifier, state, **values):
    return SimpleNamespace(**{**dict(identifier=identifier, key=identifier, name=f'Example {identifier}.bin', state=state,
                                     error='', result='', access='download', transferred=0, total=None,
                                     remaining_seconds=None), **values})


class TransferSteps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        w = self.window = QMainWindow()
        self.addCleanup(w.deleteLater)
        w.closing, w.request_id = False, 0
        w.config = SimpleNamespace(accounts=(ACCOUNT,))
        w.status, w.drive, w.files = Mock(), Mock(), Mock()
        self.service = w.service = Mock()
        self.service.config = SimpleNamespace(download_destination='windows', account_id='first')
        self.service.cache_capacity.return_value = None
        w.files.service_for.return_value = self.service
        self.downloads = Downloads(w)
        self.downloads.timer.stop()
        self.addCleanup(self.downloads.close)
        self.downloads.pool = Mock()
        self.downloads.manager = Mock(maximum=3, busy=False)
        self.rows = ()
        self.downloads.manager.snapshots.side_effect = lambda: tuple(self.rows)

    def request(self, *hits):
        self.downloads.request(hits)
        return self.downloads.pool.start.call_args.args[0]

    def prepare(self, task, *routes):
        """Runs the worker part; a route is ``(route, size, remote)`` or an error."""
        self.window.files.prepare.side_effect = routes
        with patch('document_search.downloads.destination_folder', side_effect=self.destination):
            return task.operation(Event())

    def destination(self, config, override):
        self.override = override
        return self.folder / 'missing' / 'folder'

    def messages(self):
        return [call.args[0] for call in self.window.status.setText.call_args_list]

    def test_request_that_cannot_start(self):
        with patch.object(MessageBox, 'information') as information:
            self.downloads.request(())
            information.assert_not_called()
            self.downloads.request([hit(str(index)) for index in range(4)])
            self.downloads.preparations[1] = Mock()
            self.downloads.request([hit('one')])
            self.assertEqual(information.call_count, 2)
            self.assertEqual(information.call_args.args[2],
                             'At most 3 files per selection. Complete or cancel the current precheck first.')
            self.window.closing = True
            self.downloads.request([hit('one')])
        self.assertEqual(information.call_count, 2)
        self.downloads.pool.start.assert_not_called()

    def test_folder_question(self):
        self.service.config.download_destination = 'ask'
        with patch.object(QFileDialog, 'getExistingDirectory', return_value='') as choose:
            self.downloads.request([hit('one')])
            self.downloads.pool.start.assert_not_called()
            choose.return_value = str(self.folder)
            task = self.request(hit('one'))
        prepared = self.prepare(task, (None, 10, True))
        self.assertEqual(self.override, self.folder)
        task.signals.completed.emit(task.identifier, task.kind, prepared)
        self.operation(0)(Event())
        self.service.download_to_folder.assert_called_once()
        self.assertEqual(self.service.download_to_folder.call_args.kwargs, {'destination': self.folder})

    def operation(self, index):
        entries, = self.downloads.manager.add.call_args.args
        return entries[index][3]

    def test_files_that_cannot_be_loaded_become_failed_rows(self):
        hits = (hit('unreadable', readable=False), hit('large'), hit('error'), hit('local', size=None))
        self.downloads.manager.maximum = 4
        task = self.request(*hits)
        local = ResolvedPath('/local/Example.bin', True, Availability.LOCAL)
        rows, spaces = prepared = self.prepare(task, (None, MAX_DOWNLOAD_BYTES + 1, True),
                                               ConfigurationError('No route'), (local, 7, False))
        self.assertEqual([(values[0].name, values[2], values[3]) for values in rows],
                         [('unreadable', 10, False), ('large', MAX_DOWNLOAD_BYTES + 1, True), ('error', 10, False),
                          ('local', 7, False)])
        self.assertEqual((rows[3][0].size, spaces), (7, {}))
        self.service.cache_capacity.assert_not_called()
        task.signals.completed.emit(task.identifier, task.kind, prepared)
        texts = []
        for index in range(3):
            with self.assertRaises(ConfigurationError) as caught:
                self.operation(index)(Event())
            texts.append(str(caught.exception))
        self.assertEqual(texts, ['No readable file.', 'The file exceeds the download limit.', 'No route'])
        event = Event()
        self.operation(3)(event)
        self.service.download_to_folder.assert_called_once_with(rows[3][0], event)

    def test_cancelled_preparation(self):
        task = self.request(hit('one'))
        cancelled = Event()
        cancelled.set()
        with self.assertRaises(UserCancelled):
            task.operation(cancelled)

    def test_missing_space_in_the_folder(self):
        task = self.request(hit('one'), hit('two'))
        with patch('document_search.ui.transfers.shutil.disk_usage', return_value=SimpleNamespace(free=19)) as usage:
            prepared = self.prepare(task, (None, 10, True), (None, 10, True))
            usage.assert_called_once_with(self.folder)
        self.assertIsNone(prepared)
        task.signals.completed.emit(task.identifier, task.kind, prepared)
        text = 'Not enough free space for the known total size.'
        self.assertEqual((self.messages()[-1], self.downloads.preparation_error), (text, text))
        self.downloads.manager.add.assert_not_called()

    def test_cache_space_is_confirmed_once_per_account(self):
        space = self.service.cache_capacity.return_value = SimpleNamespace(needs_confirmation=True)
        with patch('document_search.ui.open_confirmation.confirm_remote_open', return_value='cancel') as confirm:
            task = self.request(hit('one'), hit('two', size=None))
            prepared = self.prepare(task, (None, 10, True), (None, None, True))
            self.service.cache_capacity.assert_called_once_with(None)
            self.assertEqual(prepared[1], {'first': space})
            task.signals.completed.emit(task.identifier, task.kind, prepared)
            self.downloads.manager.add.assert_not_called()
            args, values = confirm.call_args
            self.assertEqual(([item.name for item in args[1]], args[2:]), (['one', 'two'], (10, 1)))
            self.assertEqual(values, dict(file_station=False, space=space, preview=True))
            confirm.return_value = 'open'
            task.signals.completed.emit(task.identifier, task.kind, prepared)
        self.operation(0)(Event())
        self.assertEqual(self.service.download_to_folder.call_args.kwargs, {'make_space': True})
        space.needs_confirmation = False
        self.service.cache_capacity.reset_mock()
        self.downloads.preparations.clear()
        self.prepare(self.request(hit('one'), hit('two')), (None, 10, True), (None, 5, True))
        self.service.cache_capacity.assert_called_once_with(15)

    def test_result_after_cancel_or_with_a_full_list(self):
        task = self.request(hit('one'))
        prepared = self.prepare(task, (None, 10, True))
        task.cancelled.set()
        task.signals.completed.emit(task.identifier, task.kind, prepared)
        self.downloads.manager.add.assert_not_called()
        task.cancelled.clear()
        self.downloads.manager.add.side_effect = ConfigurationError('List is full')
        task.signals.completed.emit(task.identifier, task.kind, prepared)
        self.assertEqual(self.messages()[-1], 'List is full')
        self.assertFalse(self.downloads.source_hits or self.downloads.confirming)

    def test_overall_progress(self):
        texts = []
        for rows, expected in (((), (0, 100)), ((row(1, 'waiting'), row(2, 'waiting')), (None, 0)),
                               ((row(1, 'downloading', transferred=1, total=4), row(2, 'downloading', transferred=2, total=4)), (37, 100)),
                               ((row(1, 'downloading', transferred=4, total=4),), (99, 100)),
                               ((row(1, 'downloading', transferred=1, total=4), row(2, 'waiting')), (None, 0)),
                               ((row(1, 'copying', transferred=1),), (None, 0)),
                               ((row(1, 'copying', transferred=0, total=0),), (0, 100)),
                               ((row(1, 'cancelled'),), (100, 100))):
            self.rows = rows
            self.downloads.refresh()
            progress = self.downloads.progress
            with self.subTest([item.state for item in rows]):
                self.assertEqual((progress.value() if progress.maximum() else None, progress.maximum()), expected)
                self.assertEqual(self.downloads.cancel_all.isHidden(), not any(item.state in ('waiting', 'downloading', 'copying')
                                                                               for item in rows))
            texts.append(self.downloads.progress_status.text())
        self.assertEqual(texts[4], '1 running, 1 waiting')

    def test_finished_and_failed_transfers_are_reported_once(self):
        source = self.downloads.source_hits[2] = (hit('two'), self.service)
        self.downloads.source_hits[9] = (hit('nine'), self.service)
        self.rows = (row(1, 'failed', error='Example error'), row(2, 'completed', result='/target/two.bin'),
                     row(3, 'failed'))
        for _ in range(2):
            self.downloads.refresh()
        self.assertEqual([call.args[0] for call in self.window.drive.show_error.call_args_list],
                         ['Example error', 'Download failed.'])
        self.assertEqual(self.messages(), ['Saved in Downloads: two.bin'])
        self.window.files.show_folder.show.assert_called_once_with()
        self.window.files.refresh_route.assert_called_once_with(source[0], service=self.service)
        self.assertEqual(self.window.files.last_download, Path('/target/two.bin'))
        self.assertEqual(set(self.downloads.source_hits), {2})
        self.assertEqual(self.downloads.summary.text(), '2 transfer(s) failed.')
        self.assertEqual((self.downloads.button.text(), self.downloads.button.toolTip()), ('Downloads: 0', '0 active · 2 failed'))
        self.window.files.show_folder.show.reset_mock()
        self.rows = (row(4, 'completed', result='/cache/four.bin', access='app_cache'),)
        self.downloads.refresh()
        self.assertEqual(self.messages()[-1], 'Loaded into cache: four.bin')
        self.window.files.show_folder.show.assert_not_called()
        self.assertEqual((self.downloads.delivered, self.downloads.notified_errors), ({4}, set()))

    def test_table_rows(self):
        self.downloads.source_hits[1] = (hit('one'), self.service)
        self.rows = (row(1, 'waiting'), row(2, 'failed', error='Example error'),
                     row(3, 'completed', result='/target/three.bin', total=5),
                     row(4, 'completed', result='/cache/four.bin', access='app_cache', total=5), row(5, 'cancelled'))
        self.downloads.refresh()
        self.assertEqual(self.downloads.table.rowCount(), 0)
        self.downloads.show()
        self.addCleanup(self.downloads.dialog.hide)
        table = self.downloads.table
        self.assertEqual([table.item(index, 3).text() for index in range(5)],
                         ['Cancel', 'Retry', 'Show in folder', 'Open', ''])
        self.assertEqual([table.item(index, 1).text() for index in (2, 3)], ['Download folder', 'Cache'])
        self.assertEqual([table.item(index, 2).data(STATE_ROLE) for index in (0, 1)], [None, 'error'])
        first, second = table.item(0, 0), table.item(1, 0)
        self.assertEqual((first.toolTip(), first.icon().isNull()), ('Example 1.bin · Example account', False))
        self.assertEqual((second.toolTip(), second.icon().isNull()), ('Example 2.bin', True))
        self.rows = ()
        self.downloads.refresh()
        self.assertTrue(table.isHidden())
        self.assertFalse(self.downloads.empty.isHidden())

    def test_window_closes_after_the_last_transfer(self):
        self.downloads.close_timer = Mock()
        self.downloads.refresh()
        self.window.closing = True
        self.downloads.refresh()
        self.downloads.close_timer.start.assert_called_once_with(0)


if __name__ == '__main__':
    unittest.main()
