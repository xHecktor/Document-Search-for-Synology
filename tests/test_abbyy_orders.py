"""Canceling one external order, the hints about ABBYY Hot Folder and opening the exchange folders."""
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from document_search.errors import ConfigurationError
from document_search.ocr.abbyy_tasks import TaskFile, program_running
from document_search.ocr.exchange import ExchangeStore, ReturnRow
from document_search.pdf_audit.analyzer import analyze
from tests.test_pdf_audit import fixture
from tests.waiting import wait_for


def check(path, event):
    return analyze(path)


class WithdrawTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.event = threading.Event()
        self.store = ExchangeStore(self.root / 'app' / 'external.sqlite')
        self.addCleanup(self.store.close)
        self.sources = [fixture(self.root / name, 'scan') for name in ('One.pdf', 'Two.pdf')]
        self.job = self.store.export([analyze(path) for path in self.sources], self.root / 'in', self.event,
                                     structure='flat', analyzer=check)
        self.inbox = Path(self.job['root'])

    def names(self):
        return [entry['name'] for entry in self.store.job(self.job['id'])[1]['entries']]

    def test_one_order_is_forgotten_and_the_others_stay(self):
        before = [path.read_bytes() for path in self.sources]
        self.store.withdraw(self.job['id'], 'One.pdf', self.event)
        self.assertFalse((self.inbox / 'One.pdf').exists())
        self.assertTrue((self.inbox / 'Two.pdf').exists())
        self.assertEqual(self.names(), ['Two.pdf'])
        self.store.withdraw(self.job['id'], 'Two.pdf', self.event)
        self.assertEqual(self.store.jobs(), ())
        self.assertEqual(list(self.inbox.glob('*.pdf')), [])
        self.assertEqual([path.read_bytes() for path in self.sources], before)

    def test_a_result_in_place_of_the_copy_is_not_deleted(self):
        fixture(self.inbox / 'One.pdf', 'text')
        self.store.withdraw(self.job['id'], 'One.pdf', self.event)
        self.assertTrue((self.inbox / 'One.pdf').exists())
        self.assertEqual(self.names(), ['Two.pdf'])

    def test_the_job_ends_when_only_filed_results_remain(self):
        fixture(self.inbox / 'One_OCR.pdf', 'text')
        self.store.import_results(self.job['id'], self.event, analyzer=check)
        self.assertEqual(len(self.store.jobs()), 1)
        self.store.withdraw(self.job['id'], 'Two.pdf', self.event)
        self.assertEqual(self.store.jobs(), ())

    def test_a_file_in_use_keeps_the_order(self):
        with patch.object(Path, 'unlink', side_effect=PermissionError()), self.assertRaises(ConfigurationError):
            self.store.withdraw(self.job['id'], 'One.pdf', self.event)
        self.assertEqual(self.names(), ['One.pdf', 'Two.pdf'])

    def test_an_order_whose_folder_was_replaced_can_be_closed_without_touching_files(self):
        self.inbox.rename(self.root / 'old')
        self.inbox.mkdir()
        (self.inbox / 'One.pdf').write_bytes(b'foreign')
        self.store.withdraw(self.job['id'], '', self.event)
        self.assertEqual(self.store.jobs(), ())
        self.assertTrue((self.inbox / 'One.pdf').exists())
        self.assertTrue((self.root / 'old' / 'One.pdf').exists())


class ProgramTests(unittest.TestCase):
    def test_process_list_decides_and_a_failure_is_unknown(self):
        def state(code, text, **options):
            return program_running(threading.Event(), runner=lambda *args, **kwargs: (code, text), windows=True, **options)

        self.assertTrue(state(0, '"HotFolder.exe","12","Console","1","9 K"\r\n'))
        self.assertFalse(state(0, '"explorer.exe","12","Console","1","9 K"\r\n'))
        self.assertTrue(state(0, '"Own.exe","12","Console","1","9 K"\r\n', executable='C:\\Tools\\own.exe'))
        self.assertIsNone(state(1, ''))
        self.assertIsNone(program_running(threading.Event(), windows=False))


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QSettings
        from document_search.ui.pdf_audit_dialog import PdfAuditDialog
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.dialog = PdfAuditDialog(self.root / 'app' / 'audit.sqlite',
                                     QSettings(str(self.root / 'layout.ini'), QSettings.Format.IniFormat))
        self.panel = self.dialog.exchange
        self.dialog.show()
        self.addCleanup(self.close)
        wait_for(self.idle)

    def close(self):
        self.panel.stop_polling()
        wait_for(self.idle)
        self.dialog.close()

    def idle(self):
        return self.dialog.worker is None and self.panel.poll_worker is None and not self.panel.reading

    def hand_off(self):
        source = fixture(self.root / 'One.pdf', 'scan')
        self.panel.folder.setText(str(self.root / 'in'))
        self.dialog.ocr_route.setCurrentIndex(1)
        self.dialog.model.add(analyze(source))
        self.dialog.model.change_marks((str(source),), True)
        self.panel.export()
        wait_for(lambda: self.idle() and self.panel.rows)
        return source

    def test_cancel_in_the_row_removes_the_copy_and_allows_a_new_handoff(self):
        from document_search.ui.pdf_audit_exchange import CANCEL_COLUMN
        source = self.hand_off()
        self.assertFalse(self.panel.export_button.isEnabled())
        index = self.panel.table.model().index(0, CANCEL_COLUMN)
        self.assertTrue(self.panel.cancel_action.clickable(index))
        self.panel.cancel_action.triggered.emit(index)
        wait_for(lambda: self.idle() and not self.panel.jobs)
        self.assertEqual(self.panel.table.rowCount(), 0)
        self.assertFalse((self.root / 'in' / 'One.pdf').exists())
        self.assertTrue(source.exists())
        self.assertTrue(self.panel.export_button.isEnabled())

    def test_cancel_during_a_check_happens_after_it(self):
        self.hand_off()
        self.panel.inspect_jobs()
        self.assertIsNotNone(self.panel.poll_worker)
        self.panel.withdraw(0)
        wait_for(lambda: self.idle() and not self.panel.jobs)
        self.assertFalse((self.root / 'in' / 'One.pdf').exists())

    def test_filed_rows_have_no_cancel(self):
        self.panel.stop_polling()
        self.panel.show_rows((ReturnRow('One.pdf', 'imported', source='One.pdf', job='j'),))
        self.assertEqual(self.panel.cancel_label(self.panel.table.model().index(0, 4)), '')

    def test_program_hints(self):
        self.panel.stop_polling()
        task = TaskFile(self.root / 'x.hft', 'Example', valid=True, incoming=str(self.root / 'in'), outgoing=str(self.root / 'out'))
        self.panel.tasks = {'Example': task}
        self.panel.method.insertItem(0, 'Example', 'Example')
        self.panel.method.setCurrentIndex(0)
        now = datetime.now().astimezone()
        self.assertTrue(self.panel.watch_state.isHidden())
        self.panel.rows = (ReturnRow('One.pdf', 'waiting', job='j', source='One.pdf', exported_at=(now - timedelta(minutes=9)).isoformat()),)
        self.panel.program_running = False
        self.panel.show_program()
        self.assertIn('not running', self.panel.watch_state.text())
        self.assertFalse(self.panel.start_program.isHidden())
        self.panel.program_running = True
        self.panel.show_program()
        self.assertIn('9 minute', self.panel.watch_state.text())
        # Opened just now: the task gets time for its first look.
        self.panel.program_seen = now
        self.panel.show_program()
        self.assertEqual(self.panel.watch_state.text(), 'ABBYY Hot Folder is running')
        self.assertTrue(self.panel.start_program.isHidden())
        self.panel.method.setCurrentIndex(self.panel.method.findData('other'))
        self.assertTrue(self.panel.watch_state.isHidden())

    def test_folders_open_on_a_worker(self):
        seen = []
        with patch('document_search.external.open_file', side_effect=lambda path: seen.append((path, threading.current_thread()))):
            self.panel.folder.setText(str(self.root / 'in'))
            self.panel.open_export()
            wait_for(lambda: seen)
        self.assertEqual(seen[0][0], str(self.root / 'in'))
        self.assertIsNot(seen[0][1], threading.main_thread())
        with patch('document_search.external.open_file', side_effect=OSError()):
            self.panel.open_return()
            wait_for(lambda: self.panel.status.text())

    def test_processing_opens_hot_folder_and_not_finereader(self):
        from PySide6.QtWidgets import QPushButton, QWidget
        from document_search.config.settings import Config
        from document_search.ui.processing_tasks import ProcessingTasks
        opened = []
        host = QWidget()
        self.addCleanup(host.deleteLater)
        form = ProcessingTasks(SimpleNamespace(config=Config(), parentWidget=lambda: None), parent=host)
        form.owner = SimpleNamespace(tool_updates=SimpleNamespace(start_hotfolder=lambda: opened.append(True)))
        next(button for button in form.findChildren(QPushButton) if button.text() == 'Open ABBYY Hot Folder').click()
        self.assertEqual(opened, [True])

    def test_the_test_run_step_checks_hints_and_cancel(self):
        from document_search.config.settings import Config
        from document_search.test_run_rework import abbyy_case
        runner = SimpleNamespace(window=SimpleNamespace(config=Config()), surface_dialogs=set(), extra={})
        root = self.root / 'case'
        root.mkdir()
        abbyy_case(runner, root)
        self.assertEqual(runner.extra['abbyy_canceled']['copy_removed'], True)
        self.assertEqual(len(runner.extra['abbyy_program']), 3)


if __name__ == '__main__':
    unittest.main()
