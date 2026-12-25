"""Handing PDFs to another OCR program and taking the results back."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from document_search.ocr.abbyy_tasks import TaskFile
from document_search.ocr.exchange import ReturnRow
from document_search.pdf_audit.analyzer import PdfResult
from document_search.ui.pdf_audit_dialog import PdfAuditDialog


class Decision:
    """Answers the question with ``values``; None cancels it."""
    DialogCode = SimpleNamespace(Accepted=1)

    def __init__(self, values):
        self.answer = values

    def __call__(self, parent, **question):
        self.question = question
        return self

    def exec(self):
        return 0 if self.answer is None else 1

    def values(self):
        return dict(self.answer or {})

    def deleteLater(self):
        pass


class ExchangeStepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dialog = PdfAuditDialog(self.root / 'audit.sqlite',
                                     QSettings(str(self.root / 'layout.ini'), QSettings.Format.IniFormat))
        self.addCleanup(self.dialog.close)
        self.panel = self.dialog.exchange
        self.store = Mock()
        self.started = []
        self.panel.start = lambda *args, **options: self.started.append((args, options))

    def ready(self, name, original=None, status='ready', job='job'):
        path = str(self.root / name)
        return ReturnRow(name, status, source=path, job=job, original=original or PdfResult(path, 'none', 1))

    def take(self, rows, values, *, replacing):
        """Runs the started operation; returns (question, arguments of the store)."""
        self.panel.rows = rows
        self.panel.destination.blockSignals(True)
        self.panel.destination.setCurrentIndex(int(replacing))
        self.panel.destination.blockSignals(False)
        decision = Decision(values)
        with patch('document_search.ui.ocr_decision.ocr_decision', decision):
            self.panel.import_results()
        if not self.started:
            return getattr(decision, 'question', None), None
        (operation, *_), options = self.started[-1]
        self.assertEqual(options, dict(show_results=True))
        operation(self.store, Mock(), Mock())
        return getattr(decision, 'question', None), self.store.import_results.call_args_list

    def test_plain_results_need_no_question(self):
        rows = (self.ready('one.pdf'), self.ready('two.pdf', job='other'), self.ready('three.pdf', job='other'),
                self.ready('late.pdf', status='unchanged', job='late'))
        question, calls = self.take(rows, {}, replacing=False)
        self.assertIsNone(question)
        self.assertEqual([call.args[0] for call in calls], ['job', 'other'])
        for call in calls:
            self.assertEqual((call.kwargs['replace_source'], call.kwargs['recycle_original'], call.kwargs['permissions']),
                             (False, True, {}))

    def test_nothing_ready(self):
        self.take((self.ready('late.pdf', status='unchanged'),), {}, replacing=False)
        self.assertEqual(self.started, [])

    def test_replacing_asks_and_passes_the_permissions(self):
        signed = PdfResult(str(self.root / 'signed.pdf'), 'none', 1, signed=True)
        attached = PdfResult(str(self.root / 'attached.pdf'), 'none', 1, attachments=True)
        rows = (self.ready('signed.pdf', signed), self.ready('attached.pdf', attached), self.ready('plain.pdf'))
        question, calls = self.take(rows, {'allow_signed': True, 'allow_attachment_replace': True}, replacing=True)
        self.assertEqual((question['protected'], question['attachment_files'], question['replacing']), ((signed,), 1, True))
        self.assertTrue(question['confirmation'].startswith('Replace 3 original'), question['confirmation'])
        self.assertEqual(calls[0].kwargs['permissions'], {
            signed.path: dict(allow_signed=True, allow_restricted=False, allow_unprotected_output=False),
            attached.path: dict(allow_attachment_replace=True)})
        self.assertTrue(calls[0].kwargs['replace_source'])

    def test_protected_copies_ask_without_the_text_about_replacing(self):
        signed = PdfResult(str(self.root / 'signed.pdf'), 'none', 1, signed=True, attachments=True)
        question, calls = self.take((self.ready('signed.pdf', signed),), {}, replacing=False)
        self.assertEqual((question['confirmation'], question['replacing']), ('', False))
        self.assertEqual(calls[0].kwargs['permissions'], {signed.path: dict(skip_reason='protected')})

    def test_cancelled_question_starts_nothing(self):
        self.take((self.ready('one.pdf'),), None, replacing=True)
        self.assertEqual(self.started, [])

    def test_taken_results_stay_in_the_list(self):
        rows = (self.ready('one.pdf'), self.ready('two.pdf'))
        self.take(rows, {}, replacing=False)
        done = self.started[0][0][2]
        done(([SimpleNamespace(status='created', source=rows[0].source, output='new.pdf'),
               SimpleNamespace(status='replaced', source='unknown', output='x'),
               SimpleNamespace(status='error', source=rows[1].source, output='')], ()))
        self.assertEqual(self.panel.completed_rows,
                         [replace(rows[0], status='imported', message='new.pdf', result='new.pdf')])

    def choose_task(self, **values):
        task = TaskFile(self.root / 'task.hft', 'Example task', valid=True, incoming='in', outgoing='out', digest='one', **values)
        self.panel.tasks = {task.name: task}
        self.panel.method.addItem(task.name, task.name)
        self.panel.method.setCurrentIndex(self.panel.method.findData(task.name))
        self.started.clear()
        return task

    def mark(self, *results):
        for result in results:
            self.dialog.model.add(result)
        self.dialog.model.change_marks(tuple(result.path for result in results), True)

    def test_hot_folder_gets_only_readable_files_and_reserves_pages(self):
        task = self.choose_task()
        good, bad = PdfResult(str(self.root / 'a.pdf'), 'none', 4), PdfResult(str(self.root / 'b.pdf'), 'unreadable', 2, unreadable=(1,))
        self.mark(good, bad)
        with patch.object(self.dialog, 'receive_ocr') as skipped:
            self.panel.export()
        self.assertEqual([(call.args[:2], call.args[2].source) for call in skipped.call_args_list], [((1, 2), bad.path)])
        operation = self.started[0][0][0]
        event = Mock()
        with patch('document_search.ocr.abbyy_tasks.read_task', return_value=task), \
                patch('document_search.ocr.abbyy_usage.Usage') as usage:
            operation(self.store, event, None)
            usage.return_value.reserve.assert_called_once_with(4, self.dialog.config.abbyy_page_reserve, event)
            usage.return_value.settle.assert_not_called()
            self.assertEqual([row.path for row in self.store.export.call_args.args[0]], [good.path])
            self.assertEqual(self.store.export.call_args.args[1], 'in')
            options = self.store.export.call_args.kwargs
            self.assertEqual((options['structure'], options['result_directory'], options['abbyy']), ('flat', 'out', True))
            self.store.export.side_effect = OSError
            self.assertRaises(OSError, operation, self.store, event, None)
            usage.return_value.settle.assert_called_once_with(usage.return_value.reserve.return_value, 0)
        with patch('document_search.ocr.abbyy_tasks.read_task', return_value=replace(task, digest='two')), \
                patch('document_search.ocr.abbyy_usage.Usage') as usage:
            with self.assertRaises(Exception) as raised:
                operation(self.store, event, None)
            self.assertEqual(type(raised.exception).__name__, 'AuditConfigurationError')
            usage.assert_not_called()

    def test_hot_folder_with_only_unreadable_files(self):
        self.choose_task()
        self.mark(PdfResult(str(self.root / 'b.pdf'), 'unreadable', 2, unreadable=(1,)))
        with patch.object(self.dialog, 'receive_ocr') as skipped:
            self.panel.export()
        skipped.assert_called_once()
        self.assertEqual(self.started, [])

    def test_words_of_the_list(self):
        states = ('unchanged', 'found', 'ready', 'conflict', 'error')
        rows = tuple(ReturnRow(f'{state}.pdf', state, 'reason', source=state, job='job') for state in states)
        def words():
            self.panel.show_rows(rows)
            return [self.panel.table.item(index, 2).text() for index in range(self.panel.table.rowCount())]
        self.assertEqual(words(), ['at the program', 'being checked', 'done, checked', 'Problem', 'Problem'])
        self.choose_task()
        self.assertEqual(words(), ['waiting in the inbox', 'being checked', 'returned', 'Error', 'Error'])
        self.assertEqual([self.panel.table.item(index, 3).text() for index in range(5)],
                         ['', '', 'waiting for “File results”', 'reason', 'reason'])


if __name__ == '__main__':
    unittest.main()
