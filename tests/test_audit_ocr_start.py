"""Starting OCR from the PDF check: selection, program check, question and stored queue."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from document_search.config.settings import Config
from document_search.errors import ConfigurationError, UserCancelled
from document_search.pdf_audit.analyzer import PdfResult
from document_search.ui.pdf_audit_ocr import AuditOcr
from document_search.ui.pdf_audit_state import AuditState

READY = SimpleNamespace(engine='tesseract', ready=True, textonly_pdf=False)


class AuditOcrStartTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.controls = c = Mock()
        c.cache_path = Path(folder) / 'cache.sqlite'
        c.current_config.return_value = Config()
        c.ocr_engine.currentData.return_value = 'tesseract'
        c.ocr_engine.currentText.return_value = 'Tesseract'
        c.ocr_language.text.return_value = 'deu+eng'
        c.ocr_language.button.text.return_value = 'German, English'
        c.ocr_mode.currentData.return_value = 'missing'
        c.ocr_mode.currentText.return_value = 'Pages without text'
        c.ocr_destination.currentData.return_value = False
        c.ocr_rotate.isChecked.return_value = True
        c.ocr_deskew.isChecked.return_value = False
        c.ocr_pdfa.isChecked.return_value = False
        c.smb.isChecked.return_value = True
        c.placement.values.return_value = {}
        c.placement.error.text.return_value = ''
        c.dialog_parent.roots.count.return_value = 1
        c.dialog_parent.roots.item.return_value.text.return_value = '/example'
        c.dialog_parent.isVisible.return_value = True
        c.model.marks = {}
        c.model.pages_for.side_effect = lambda result: tuple(range(1, result.pages + 1))
        c.tool_updates.states = {'abbyy': SimpleNamespace(checks=())}
        self.state = AuditState(source_skipped=2, source_accounts={'/example/a.pdf': {'account_id': 'first'}})
        self.ocr = AuditOcr(c, self.state)
        self.ocr.start_worker = Mock()
        self.addCleanup(self.release)
        self.ocr.read_decision = Mock(return_value={})
        self.set_enabled = self.enterContext(patch('document_search.ui.pdf_audit_ocr.set_enabled'))
        self.submit = self.enterContext(patch('document_search.ui.deferred.submit'))

    def release(self):
        for call in self.ocr.start_worker.call_args_list:
            if call.args[4] is not None:
                call.args[4].unlock()

    def begin(self, *results, **values):
        self.controls.model.marked_results.return_value = results
        self.ocr.begin_ocr(**values)

    def result(self, name='a.pdf', status='none', **values):
        return PdfResult('/example/' + name, status, values.pop('pages', 3), **values)

    def started(self):
        """The arguments of the worker; closes the queue for the next start."""
        config, paths, job, options, lock = self.ocr.start_worker.call_args.args
        if lock is not None:
            self.stored = self.ocr.queue.load()
            lock.unlock()
            self.ocr.queue.path.unlink()
        return config, paths, job, options, lock

    def message(self):
        return self.controls.status.setText.call_args.args[0]

    def test_nothing_starts_without_a_free_worker_or_a_valid_choice(self):
        self.ocr.preparing = True
        self.begin(self.result())
        self.ocr.preparing, self.state.worker = False, Mock()
        self.begin(self.result())
        self.controls.status.setText.assert_not_called()
        self.state.worker = None
        self.controls.placement.error.text.return_value = 'Example error'
        self.begin(self.result())
        self.assertEqual(self.message(), 'Example error')
        self.controls.placement.error.text.return_value = ''
        self.begin()
        self.assertEqual(self.message(), 'Explicitly select PDF files in the check results.')
        self.begin(self.result(pages=0))
        self.controls.show_details.assert_called_once_with()
        self.controls.ocr_language.text.return_value = ' '
        self.begin(self.result())
        self.assertEqual(self.message(), 'Choose at least one language.')
        self.ocr.start_worker.assert_not_called()

    def test_program_check_needs_no_files(self):
        self.controls.placement.error.text.return_value = 'Example error'
        self.begin(probe_only=True)
        config, paths, job, options, lock = self.started()
        self.assertEqual((paths, options, lock), ((), {}, None))
        self.assertEqual((config.ocr_rotate_pages, config.ocr_deskew, job['roots'], job['skipped']), (True, False, ['/example'], 2))
        self.assertFalse(self.ocr.queue.path.exists())

    def test_plain_files_are_stored_and_started_without_a_question(self):
        self.controls.model.marks = {'/example/a.pdf': [1, 2]}
        self.begin(self.result(), self.result('b.pdf'))
        _, paths, job, options, _ = self.started()
        self.ocr.read_decision.assert_not_called()
        self.assertEqual(paths, ('/example/a.pdf', '/example/b.pdf'))
        self.assertEqual(options, {'/example/a.pdf': {'pages': [1, 2], 'origin': {'account_id': 'first'}},
                                   '/example/b.pdf': {'origin': None}})
        self.assertEqual({key: job[key] for key in ('allow_smb', 'mode', 'replace_source', 'unreadable_action')},
                         dict(allow_smb=True, mode='missing', replace_source=False, unreadable_action='auto'))
        stored_job, files = self.stored
        self.assertEqual(stored_job, job)
        self.assertEqual(files[0][1], dict(pages=[1, 2], protected=None, origin={'account_id': 'first'}, skip_reason=None,
                                           mismatch_pages=None, compared_identity=None, flatten_forms=False,
                                           allow_attachment_replace=False))

    def test_protected_files_forms_and_attachments(self):
        signed = self.result(signed=True)
        locked = self.result('locked.pdf', encrypted=True, protection='password', pages=0)
        form = self.result('form.pdf', form_pages=(2,), attachments=True)
        self.ocr.read_decision.return_value = dict(allow_signed=False, allow_unprotected_output=True, password='example',
                                                   flatten_forms=True)
        self.begin(signed, locked, form)
        args, values = self.ocr.read_decision.call_args
        self.assertEqual(args[0], (signed, locked))
        self.assertEqual({key: values[key] for key in ('unreadable', 'mismatch', 'engine', 'textonly_pdf', 'confirmation',
                                                       'form_files', 'attachment_files', 'replacing', 'repair_recommended')},
                         dict(unreadable=(0, 0), mismatch=(0, 0), engine='tesseract', textonly_pdf=False, confirmation='',
                              form_files=1, attachment_files=1, replacing=False, repair_recommended=False))
        _, _, job, options, _ = self.started()
        self.assertIn('skip_reason', options[signed.path])
        self.assertEqual(options[locked.path]['password'], 'example')
        self.assertEqual(options[form.path], {'flatten_forms': True, 'origin': None})
        self.assertEqual(self.ocr.read_decision.return_value, {})
        files = dict(self.stored[1])
        self.assertEqual(files[signed.path]['protected']['signed'], True)
        self.assertTrue(files[form.path]['flatten_forms'])
        self.assertNotIn('password', files[locked.path])

    def test_searchable_files_need_no_permission_in_automatic_mode(self):
        self.controls.ocr_mode.currentData.return_value = 'auto'
        self.begin(self.result(status='text', signed=True), self.result('b.pdf', status='text', signed=True, scant_scan=(1,)))
        self.assertEqual([result.path for result in self.ocr.read_decision.call_args.args[0]], ['/example/b.pdf'])
        self.started()

    def test_replacing_describes_the_job(self):
        self.controls.ocr_destination.currentData.return_value = True
        self.state.source_smb = frozenset({'/example/a.pdf'})
        self.ocr.read_decision.return_value = {'allow_attachment_replace': True, 'flatten_forms': True}
        # Settings of earlier versions may still name ABBYY; it is not an engine of this job.
        for engine, label in (('tesseract', 'Tesseract'), ('abbyy', 'Tesseract'), (None, 'Automatic (prefer checked PaddleOCR)')):
            self.controls.ocr_engine.currentData.return_value = engine
            with patch('document_search.ocr.entry.confirmation', return_value='Example question') as confirmation:
                self.begin(self.result(attachments=True, form_pages=(1,)))
            values = confirmation.call_args.kwargs
            self.assertEqual((values.get('lossy', False), values.get('compression_unknown', False), values.get('used_pages', 0),
                              values['smb'], values['skipped'], values['engine'], values['language'], values['mode'],
                              values['mode_label'], values['replace_source'], values['recycle_original']),
                             (False, False, 0, True, 2, label, 'German, English', 'missing', 'Pages without text', True, True))
            self.assertEqual(self.ocr.read_decision.call_args.kwargs['confirmation'], 'Example question')
            _, _, job, options, _ = self.started()
            self.assertEqual((job['replace_source'], options['/example/a.pdf']),
                             (True, {'allow_attachment_replace': True, 'origin': {'account_id': 'first'}}))
            self.ocr.read_decision.return_value = {'allow_attachment_replace': True}

    def test_refused_question_starts_nothing(self):
        self.ocr.read_decision.return_value = None
        self.begin(self.result(signed=True))
        self.ocr.start_worker.assert_not_called()
        self.assertFalse(self.ocr.queue.path.exists())

    def test_queue_in_use_or_not_writable(self):
        lock = self.ocr.queue.try_lock()
        self.begin(self.result())
        self.assertEqual(self.message(), 'Another OCR job is active.')
        lock.unlock()
        with patch.object(self.ocr.queue, 'save', side_effect=ConfigurationError('Example error')):
            self.begin(self.result())
        self.assertEqual(self.message(), 'The OCR queue could not be saved. Example error')
        self.ocr.start_worker.assert_not_called()
        self.assertIsNotNone(lock := self.ocr.queue.try_lock())
        lock.unlock()

    def unreadable(self):
        """A start with an unreadable and a differing file; returns the submitted worker step and its callbacks."""
        self.begin(self.result('signed.pdf', signed=True, unreadable=(1,)), self.result(unreadable=(1, 3)),
                   self.result('b.pdf', mismatch=(2,), identity='example'))
        owner, kind, operation, prepared, failed = self.submit.call_args.args
        self.assertEqual((owner, kind), (self.controls.dialog_parent, 'ocr_decision_probe'))
        return operation, prepared, failed

    def test_unreadable_text_checks_the_programs_first(self):
        _, prepared, failed = self.unreadable()
        self.assertTrue(self.ocr.preparing)
        self.assertEqual(self.message(), 'Checking OCR programs …')
        self.set_enabled.assert_called_once_with(self.controls.ocr_button, False, 'Checking OCR programs …')
        self.ocr.read_decision.assert_not_called()
        prepared((READY, True))
        self.assertFalse(self.ocr.preparing)
        self.controls.show_details.assert_called_once_with()
        values = self.ocr.read_decision.call_args.kwargs
        self.assertEqual((values['unreadable'], values['mismatch'], values['engine'], values['repair_recommended']),
                         ((2, 3), (1, 1), 'tesseract', True))
        _, _, job, options, _ = self.started()
        self.assertEqual(job['unreadable_action'], 'force')
        self.assertEqual({key: options['/example/b.pdf'][key] for key in ('mismatch_pages', 'compared_identity')},
                         dict(mismatch_pages=(2,), compared_identity='example'))
        for tools, action in ((SimpleNamespace(engine='tesseract', textonly_pdf=True), 'auto'),
                              (SimpleNamespace(engine='paddleocr', textonly_pdf=False), 'auto')):
            _, prepared, failed = self.unreadable()
            prepared((tools, False))
            self.assertEqual(self.started()[2]['unreadable_action'], action)
        self.ocr.read_decision.return_value = {'unreadable_action': 'overlay'}
        _, _, failed = self.unreadable()
        failed('Example error')
        self.assertEqual(self.started()[2]['unreadable_action'], 'overlay')

    def test_closed_dialog_ignores_the_program_check(self):
        _, prepared, _ = self.unreadable()
        self.controls.dialog_parent.isVisible.return_value = False
        prepared((READY, False))
        self.ocr.read_decision.assert_not_called()
        self.assertFalse(self.ocr.preparing)

    def test_program_check_recommends_a_repair(self):
        with patch('document_search.ocr.discovery.probe', return_value='other programs') as other:
            operation, _, _ = self.unreadable()
        cancelled = Event()
        both = SimpleNamespace(ready=True, textonly_pdf=True)
        with patch('document_search.ocr.discovery.probe_tesseract', return_value=both) as probe, \
                patch('document_search.ocr.character_mapping.recommended_for', return_value=True) as recommended:
            self.assertEqual(operation(cancelled), (both, True))
            self.assertEqual(probe.call_args.args[0].ocr_engine, 'tesseract')
            self.assertEqual(recommended.call_args.args[:2], ('/example/a.pdf', [1, 3]))
            recommended.side_effect = OSError('Example error')
            with patch('document_search.diagnostics.failure') as failure:
                self.assertEqual(operation(cancelled), (both, False))
            self.assertEqual(failure.call_args.args[0], 'ocr_font_mapping_probe')
            recommended.side_effect = UserCancelled()
            with self.assertRaises(UserCancelled):
                operation(cancelled)
            probe.return_value = READY
            self.assertEqual(operation(cancelled), (READY, False))
            probe.return_value = SimpleNamespace(ready=False)
            self.assertEqual(operation(cancelled), ('other programs', False))
            self.assertIs(other.call_args.args[1], cancelled)


if __name__ == '__main__':
    unittest.main()
