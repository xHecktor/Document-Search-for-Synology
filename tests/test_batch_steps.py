"""Questions before a job for several files: incomplete results, empty plans and File Station."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from document_search.preview.batch import BatchItem, BatchPlan
from document_search.ui.message_dialog import StandardButton
from tests import test_batch_actions_ui as fixture


class BatchStepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = fixture.BatchActionsUiTests.setUp
    tearDown = fixture.BatchActionsUiTests.tearDown
    wait = fixture.BatchActionsUiTests.wait
    select = fixture.BatchActionsUiTests.select

    def test_question_names_the_reasons_for_missing_results(self):
        w = self.window
        batch = w.batch
        w.end_state = 'observed'
        asked = []

        class Question:
            def __init__(self, parent, title, text, *_args, **_values):
                asked.append(text)
                self.chosen = StandardButton.Cancel

            def exec(self):
                pass

            def deleteLater(self):
                pass

        original = w.drive
        drive = SimpleNamespace(enabled=True, running=False, incomplete=True)
        with patch('document_search.ui.message_dialog.MessageDialog', Question), \
                patch.object(batch, 'complete_search', return_value=False), patch.object(batch, 'run') as run:
            for waiting, end, source in ((True, 'observed', drive), (False, 'observed', None), (True, 'not_observed', None)):
                w.expansion_waiting, w.end_state = waiting, end
                w.drive = source
                batch.start('preview', all_results=True)
            w.drive = original
            run.assert_not_called()
            batch.start('preview', all_results=False)
            run.assert_called_once()
        self.assertEqual(asked, ['Drive results are incomplete. Related terms are still loading.',
                                 'Loading more results is still pending.',
                                 'Related terms are still loading. Loading more results is still pending.'])
        self.assertTrue(batch.active)
        batch.start('open')
        self.assertEqual(batch.token, 1)

    def prepared(self, operation, *requests, space=None):
        """The finished check of the first files; ``requests`` says how each file is reached."""
        batch = self.window.batch
        self.select(range(len(requests) or 1))
        with patch.object(batch, 'run'):
            batch.start(operation)
        batch.identifier = 99
        items = tuple(BatchItem(hit, request) for hit, request in zip(self.hits, requests))
        batch.next_item = Mock()
        batch.completed(99, 'batch_prepare', BatchPlan(operation, items, 0, 0, 0, 1, 0, space))
        return batch

    def test_empty_plan_ends_the_job(self):
        with patch.object(self.window, 'queue_preview') as preview:
            batch = self.prepared('preview')
        preview.assert_called_once_with()
        self.assertFalse(batch.active)
        batch.next_item.assert_not_called()
        self.assertIn('1 skipped', batch.message.text())

    def test_files_opened_through_the_network_are_confirmed(self):
        with patch('document_search.ui.open_confirmation.confirm_remote_open', return_value='open') as confirm:
            batch = self.prepared('open', 'online-open', 'smb-open', 'browser')
        batch.next_item.assert_called_once_with()
        args, values = confirm.call_args
        self.assertEqual(([hit.name for hit in args[1]], args[2:]), (['A.txt', 'B.txt'], (200, 0)))
        self.assertEqual(values, dict(groups={'online': (100, 0), 'smb': (100, 0)}, space=None, preview=False, file_station=False))

    def test_full_cache_is_confirmed_for_previews(self):
        space = SimpleNamespace(needs_confirmation=True)
        with patch('document_search.ui.open_confirmation.confirm_remote_open', return_value='cancel') as confirm:
            batch = self.prepared('preview', 'api-copy', None, space=space)
        args, values = confirm.call_args
        self.assertEqual(([hit.name for hit in args[1]], values),
                         (['A.txt'], dict(groups=None, space=space, preview=True, file_station=False)))
        self.assertFalse(batch.active)
        self.assertEqual((batch.message.text(), self.window.status.text()), ('File action canceled.', 'File action canceled.'))

    def test_file_station_instead_of_opening(self):
        original = self.window.drive
        self.window.drive = Mock()
        with patch('document_search.ui.open_confirmation.confirm_remote_open', return_value='file_station') as confirm:
            batch = self.prepared('open', 'online-open')
            self.assertTrue(confirm.call_args.kwargs['file_station'])
            self.assertEqual(batch.message.text(), 'Selected files opened in File Station.')
            self.window.drive.file_station.assert_called_once_with(self.hits[0])
            self.window.drive.file_station.side_effect = OSError('Example error')
            batch = self.prepared('open', 'online-open')
        shown, self.window.drive = self.window.drive.show_error, original
        self.assertEqual(batch.message.text(), 'Example error')
        shown.assert_called_once_with('Example error')
        batch.next_item.assert_not_called()

    def test_error_or_change_during_the_question(self):
        with patch('document_search.ui.open_confirmation.confirm_remote_open', side_effect=RuntimeError('Example error')):
            with self.assertRaises(RuntimeError):
                self.prepared('open', 'online-open')
        self.assertFalse(self.window.batch.active)

        def search(*_args, **_values):
            self.window.query_generation += 1
            return 'open'
        with patch('document_search.ui.open_confirmation.confirm_remote_open', side_effect=search):
            batch = self.prepared('open', 'online-open')
        batch.next_item.assert_not_called()


if __name__ == '__main__':
    unittest.main()
