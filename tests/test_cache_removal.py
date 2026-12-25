"""Which files the cache window counts as open and not deleted."""
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from document_search.config.settings import Config
from document_search.ui.download_history import DownloadHistory
from document_search.ui.message_dialog import StandardButton

DAY = 86400


def entry(key, *, used=0, generation=1):
    return dict(key=key, name=f'{key}.pdf', identity=key, source='nas', size=1, sha256='sum',
                last_used=used, loaded=used, generation=generation)


class CacheRemovalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.store = Mock()
        self.store.clock.return_value = 100 * DAY
        self.service = SimpleNamespace(storage=lambda: self.store, config=Config())
        self.jobs = []
        runtime = SimpleNamespace(service=self.service, config=Config())
        self.window = DownloadHistory(None, runtime=runtime, model=SimpleNamespace(rows=()),
                                      files=None, action=lambda name, run, ready: self.jobs.append((name, run, ready)))
        self.addCleanup(self.window.close)

    def remove(self, *args, event=None, **options):
        self.window.remove(*args, **options)
        name, run, ready = self.jobs[-1]
        self.assertEqual(name, 'downloads_remove')
        return run(event or Event()), ready

    def test_all_files_deleted(self):
        rows = [entry('a'), entry('b')]
        self.store.remove.return_value = True
        self.assertEqual(self.remove(rows, days=30)[0], 0)
        self.assertEqual([(call.args, call.kwargs) for call in self.store.remove.call_args_list],
                         [((key,), dict(expected_generation=1, unused_before=70 * DAY, verify_legacy=False)) for key in 'ab'])
        self.store.entries.assert_not_called()

    def test_only_files_that_still_belong_to_the_choice_count(self):
        rows = [entry('open'), entry('gone'), entry('newer'), entry('used')]
        self.store.remove.return_value = False
        self.store.entries.return_value = [entry('open'), entry('newer', generation=2), entry('used', used=99 * DAY)]
        self.assertEqual(self.remove(rows, days=30)[0], 1)
        self.assertEqual(self.remove(rows)[0], 2)

    def test_nothing_chosen_or_cancelled(self):
        self.assertEqual(self.remove([])[0], 0)
        cancelled = Event()
        cancelled.set()
        self.assertEqual(self.remove([entry('a')], event=cancelled)[0], 0)
        self.store.remove.assert_not_called()

    def test_emptying_asks_first(self):
        path = 'document_search.ui.download_history.MessageBox.question'
        with patch(path, return_value=StandardButton.Cancel):
            self.window.remove([], all_rows=True)
        self.assertFalse([job for job in self.jobs if job[0] == 'downloads_remove'])
        with patch(path, return_value=StandardButton.Yes), patch('document_search.preview.office.clear_cache') as clear:
            self.assertEqual(self.remove([], all_rows=True)[0], 0)
        clear.assert_called_once_with()

    def test_message_about_open_files(self):
        self.store.remove.return_value = False
        self.store.entries.return_value = []
        ready = self.remove([entry('a')])[1]
        ready(2)
        self.assertFalse(self.window.notice.isHidden())
        ready(0)
        self.assertTrue(self.window.notice.isHidden())
        self.window.runtime.service = SimpleNamespace(config=Config())
        ready(1)
        self.assertTrue(self.window.notice.isHidden())


if __name__ == '__main__':
    unittest.main()
