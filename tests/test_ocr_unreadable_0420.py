from contextlib import ExitStack
from pathlib import Path
from dataclasses import replace
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
from unittest import TestCase
from unittest.mock import Mock

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings

from document_search.errors import ConfigurationError
from pypdf import PdfReader, PdfWriter

from document_search.config.settings import Config
from document_search.ocr.discovery import probe
from document_search.ocr.engine import file_timeout, process_pdf
from document_search.pdf_audit.analyzer import PdfResult, analyze
from document_search.pdf_audit.readability import (MIN_TEXT_CHARACTERS, UNREADABLE_FRACTION, unusable_character,
                                                    unusable_fraction)
from document_search.test_run_pdf_fixtures import add_invoice_attachment, graphics_examples, special_examples, unreadable_pdf
from document_search.ui.pdf_audit_marks import default_pages
from document_search.ui.ocr_decision import ocr_decision, permissions_for
from tests.ocr_fixtures import pdf
from tests.waiting import COMPLETION_TIMEOUT, wait_for


def audit_state(dialog):
    worker = dialog.worker
    modal = QApplication.activeModalWidget()
    pending = dialog.run_results.pending
    return (f'worker={type(worker).__name__}, running={worker is not None and worker.isRunning()}, '
            f'modal={type(modal).__name__}, preparing={dialog.auditOcr.preparing}, '
            f'pending results={None if pending is None else len(pending)}, '
            f'results active={dialog.run_results.active()}, rows={len(dialog.run_results.rows)}, '
            f'status={dialog.status.text()}')


def is_unreadable(text):
    """The rule of the PDF check for a page."""
    count, fraction = unusable_fraction(text)
    return count >= MIN_TEXT_CHARACTERS and fraction > UNREADABLE_FRACTION


class ReadabilityTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_boundary_and_supported_characters(self):
        self.assertFalse(is_unreadable('\x01' * 19 + ' \t\n\r'))
        self.assertFalse(is_unreadable('\x01' * 10 + 'A' * 10))
        self.assertTrue(is_unreadable('\x01' * 11 + 'A' * 9))
        for character in '\x00\ue000\u0378\ufffd':
            self.assertTrue(unusable_character(character))
        for character in '\t\r\nß中':
            self.assertFalse(unusable_character(character))

    def test_pdf_without_tounicode_and_mixed_scan(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            broken = unreadable_pdf(root / 'broken.pdf')
            result = analyze(broken)
            self.assertEqual(result.status, 'unreadable')
            self.assertEqual(result.unreadable, (1,))
            self.assertEqual(default_pages(result, 'auto'), (1,))

            mixed = root / 'mixed.pdf'
            writer = PdfWriter()
            writer.append(broken)
            writer.append(pdf(root / 'scan.pdf', scan=True))
            writer.write(mixed)
            result = analyze(mixed)
            self.assertEqual(result.status, 'partial')
            self.assertEqual(default_pages(result, 'auto'), (1, 2))

    def test_both_tesseract_routes_and_invisible_original_stream(self):
        from document_search import diagnostics

        config = replace(Config(), ocr_engine='tesseract', ocr_languages='eng', ocr_pdfa=False,
                         ocr_rotate_pages=False, ocr_deskew=False)
        cancelled = Event()
        tools = probe(config, cancelled)
        if not tools.ready or not tools.textonly_pdf:
            self.skipTest(tools.message)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = unreadable_pdf(root / 'broken.pdf')
            original = PdfReader(source).pages[0]
            for action in ('overlay', 'force'):
                with self.subTest(action=action):
                    records = []
                    diagnostics.add_listener(records.append)
                    started = monotonic()
                    try:
                        result = process_pdf(source, root, config, tools, cancelled, unreadable_action=action)
                    finally:
                        diagnostics.remove_listener(records.append)
                    durations = [event['elapsed_ms'] for event in records if event['event'] == 'ocr_finished']
                    self.assertEqual(len(durations), 1)
                    self.assertGreaterEqual(durations[0], 0)
                    self.assertLessEqual(durations[0], (monotonic() - started) * 1000 + 1)
                    self.assertEqual(result.status, 'created', result.message)
                    reader = PdfReader(result.output)
                    self.assertEqual(len(reader.pages), 1)
                    page = reader.pages[0]
                    self.assertEqual(page.mediabox, original.mediabox)
                    self.assertIn('SYNTHETIC DOCUMENT TEST', ' '.join(page.extract_text().split()))
                    if action == 'overlay':
                        self.assertIn(original.get_contents().get_data(), page.get_contents().get_data())
                        self.assertEqual(result.overlay_pages, (1,))
                    else:
                        self.assertFalse(any(unusable_character(c) for c in page.extract_text()))
                        self.assertEqual(result.rebuilt_pages, (1,))

    def test_shared_dialog_has_one_default_and_individual_protected_options(self):
        restricted = PdfResult('restricted.pdf', 'none', encrypted=True, restricted=True, protection='permissions')
        password = PdfResult('password.pdf', 'uncheckable', encrypted=True, protection='password')
        signed = PdfResult('signed.pdf', 'none', signed=True, protection='signature')
        dialog = ocr_decision(None, protected=(restricted, password, signed), unreadable=(1, 1))
        self.assertEqual(dialog.values()['unreadable_action'], 'overlay')
        self.assertIn('skip_reason', permissions_for(restricted, dialog.values()))
        values = {'allow_unprotected_output': True, 'allow_restricted': True, 'password': 'example'}
        self.assertTrue(permissions_for(restricted, values)['allow_restricted'])
        self.assertEqual(permissions_for(password, values)['password'], 'example')
        self.assertIn('skip_reason', permissions_for(signed, values))
        dialog.deleteLater()

    def test_wrong_shared_password_retries_only_the_locked_file(self):
        from tests.test_ocr import READY

        with TemporaryDirectory() as folder:
            root = Path(folder)
            scan = pdf(root / 'scan.pdf', scan=True)
            locked = root / 'locked.pdf'
            writer = PdfWriter(clone_from=scan)
            writer.encrypt('synthetic-test')
            writer.write(locked)
            enter_password = Mock(return_value='synthetic-test')
            result = process_pdf(
                locked, root, Config(), READY, Event(), password='wrong-example',
                request_password=enter_password, allow_unprotected_output=True,
                runner=lambda command, work, *_: pdf(work / 'output.pdf', text=True),
            )
            self.assertEqual(result.status, 'created', result.message)
            enter_password.assert_called_once_with(str(locked))
            self.assertNotIn('synthetic-test', str(result))

    def test_single_release_applies_to_three_protected_pdfs_without_persisting_password(self):
        from unittest.mock import patch
        from shiboken6 import delete, isValid
        from document_search.ui.pdf_audit_dialog import PdfAuditDialog
        from tests.test_ocr import READY

        with TemporaryDirectory() as folder, ExitStack() as patches:
            root = Path(folder)
            unrestricted = pdf(root / 'scan.pdf', scan=True)
            restricted = root / 'restricted.pdf'
            locked = root / 'locked.pdf'
            password = 'example-session-secret'
            for path, secret, permissions in ((restricted, '', 4), (locked, password, 2147483644)):
                writer = PdfWriter(clone_from=unrestricted)
                writer.encrypt(secret, owner_password='example-owner', permissions_flag=permissions)
                writer.write(path)
            signed = pdf(root / 'signed.pdf', scan=True, signed=True)
            config = replace(Config(), ocr_engine='tesseract')
            dialog = PdfAuditDialog(root / 'audit.sqlite', QSettings(str(root / 'layout.ini'), QSettings.Format.IniFormat),
                                    config=config)
            dialog.show()
            try:
                dialog.accept_files(tuple(map(str, (restricted, locked, signed))))
                wait_for(lambda: dialog.worker is None, state=lambda: audit_state(dialog))
                options = dict(allow_restricted=True, allow_signed=True, allow_unprotected_output=True, password=password)
                def run(*args, **kwargs):
                    return process_pdf(*args, **kwargs, runner=lambda command, *_: pdf(Path(command[-1]), text=True))

                def unexpected_password(_):
                    dialog.worker.answer_password(None)

                probe_tools = patches.enter_context(patch(
                    'document_search.ocr.discovery.probe', return_value=replace(READY, invalidate_signatures=True)))
                recognize = patches.enter_context(patch('document_search.ocr.engine.process_pdf', side_effect=run))
                decision = patches.enter_context(patch.object(dialog.auditOcr, 'read_decision', return_value=options))
                retry = patches.enter_context(patch.object(dialog, 'request_ocr_password', side_effect=unexpected_password))
                def state():
                    return (f'{audit_state(dialog)}, confirmations={decision.call_count}, probes={probe_tools.call_count}, '
                            f'recognizer calls={recognize.call_count}, password retries={retry.call_count}')

                dialog.begin_ocr()
                wait_for(lambda: dialog.run_results.pending is not None or dialog.run_results.active(), state=state)
                decision.assert_called_once()
                self.assertEqual(len(decision.call_args.args[0]), 3)
                wait_for(lambda: dialog.worker is None and dialog.run_results.active(), state=state)
                retry.assert_not_called()
                self.assertEqual(recognize.call_count, 3)
                self.assertEqual([result.status for result in dialog.run_results.rows], ['created'] * 3)
                for file in root.glob('*.sqlite*'):
                    self.assertNotIn(password.encode(), file.read_bytes())
            finally:
                worker = dialog.worker
                dialog.close()
                preview = dialog.page_preview
                wait_for(lambda: dialog.worker is None and not dialog.isVisible()
                         and not preview.tasks and not preview.viewer.position_jobs,
                         state=lambda: (f'{audit_state(dialog)}, preview tasks={len(preview.tasks)}, '
                                        f'text position tasks={len(preview.viewer.position_jobs)}'))
                if worker is not None and isValid(worker):
                    self.assertTrue(worker.wait(COMPLETION_TIMEOUT * 1000))
                lock = dialog.auditOcr.queue.try_lock()
                self.assertIsNotNone(lock, 'OCR worker did not release its queue lock')
                lock.unlock()
                delete(dialog)

    def test_scan_without_recognition_never_publishes_an_output(self):
        from tests.test_ocr import READY

        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = pdf(root / 'scan.pdf', scan=True)

            def skip_all(command, temporary, *_):
                output = Path(command[-1])
                output.write_bytes(source.read_bytes())
                output.with_suffix('.txt').write_text('[OCR skipped on page(s) 1]', encoding='utf-8')

            result = process_pdf(source, root, Config(), READY, Event(), runner=skip_all)
            self.assertEqual(result.status, 'skipped')
            self.assertEqual(list(root.glob('*.pdf')), [source])

    def test_short_header_scan_inline_image_and_graphic_are_distinct(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            scan, graph = root / 'inline.pdf', root / 'path.pdf'
            header = root / 'scan-with-header.pdf'
            graphics_examples(scan, graph, header)
            scanned = analyze(scan)
            self.assertEqual(scanned.image_pages, (1,))
            self.assertEqual(default_pages(scanned, 'auto'), (1,))
            drawing = analyze(graph)
            self.assertEqual(drawing.graphics, (1,))
            self.assertEqual(default_pages(drawing, 'auto'), ())

            result = analyze(header)
            self.assertEqual(result.scant_scan, (1,))
            self.assertEqual(default_pages(result, 'auto'), (1,))
            self.assertEqual(result.status, 'text')

    def test_file_timeout_grows_by_page_up_to_cap(self):
        self.assertEqual(file_timeout(3600, 1), 920)
        self.assertEqual(file_timeout(3600, 10), 1100)
        self.assertEqual(file_timeout(1000, 100), 1000)

    def test_timeout_uses_current_ocrmypdf_page(self):
        import os
        from sys import executable
        from document_search import diagnostics
        from document_search.ocr.engine import run_process

        with TemporaryDirectory() as folder:
            command = [executable, '-c',
                       "import time; handle = open('synthetic.txt', 'w'); "
                       "print('    3 OCR', flush=True); time.sleep(20)", '--sidecar']
            events = []
            def record(event):
                if event['event'] == 'ocr_process_tree':
                    events.append(event)

            diagnostics.add_listener(record)
            try:
                with self.assertRaisesRegex(ConfigurationError, 'time limit reached at page 3'):
                    run_process(command, Path(folder), '', Event(), 3)
                (Path(folder) / 'synthetic.txt').unlink()
                if os.name == 'nt':
                    self.assertEqual(len(events), 1)
                    self.assertTrue(events[0]['worker_joined'])
                    self.assertEqual(events[0]['active_processes'], 0)
                    self.assertGreaterEqual(events[0]['total_processes'], 2)
            except Exception as error:
                error.add_note(f'OCR process tree: {events}')
                raise
            finally:
                diagnostics.remove_listener(record)

    def test_attachments_protected_by_manifest_and_replacement_permission(self):
        from document_search.pdf_audit.special import attachment_manifest
        from tests.test_ocr import READY

        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = add_invoice_attachment(pdf(root / 'invoice.pdf', scan=True))
            self.assertTrue(analyze(source).attachments)
            baseline = attachment_manifest(source)
            text_page = PdfReader(pdf(root / 'text.pdf', text=True)).pages[0]

            def keep(command, work, *_):
                writer = PdfWriter(clone_from=source)
                writer.pages[0].merge_page(text_page)
                writer.write(Path(command[-1]))

            result = process_pdf(source, root, Config(), READY, Event(), runner=keep)
            self.assertEqual(result.status, 'created', result.message)
            self.assertEqual(attachment_manifest(result.output), baseline)
            result = process_pdf(source, root, Config(), READY, Event(), replace_source=True, runner=keep)
            self.assertEqual(result.status, 'skipped')
            with self.subTest('missing'):
                def drop(command, work, *_):
                    pdf(Path(command[-1]), text=True)
                result = process_pdf(source, root, Config(), READY, Event(), runner=drop)
                self.assertEqual(result.status, 'error')
                self.assertIn('attachments are missing', result.message)
                self.assertFalse(result.output)

    def test_filled_form_can_be_flattened_and_xfa_and_portfolios_are_uncheckable(self):
        from tests.test_ocr import READY

        with TemporaryDirectory() as folder:
            root = Path(folder)
            form, xfa, collection = (root / x for x in ('form.pdf', 'xfa.pdf', 'collection.pdf'))
            special_examples(form, xfa, collection)
            self.assertEqual(analyze(form).form_pages, (1,))
            self.assertEqual(analyze(xfa).unsupported, 'xfa')
            self.assertEqual(analyze(collection).unsupported, 'collection')
            before = form.read_bytes()
            result = process_pdf(form, root, Config(), READY, Event(), mode='auto', flatten_forms=True)
            self.assertEqual(result.status, 'created', result.message)
            self.assertEqual(result.flattened_pages, (1,))
            self.assertIn('Formularwert 123', PdfReader(result.output).pages[0].extract_text())
            self.assertEqual(form.read_bytes(), before)

    def test_long_destination_and_windows_prefixes(self):
        from document_search.ocr.long_paths import native_path, path_length
        from tests.test_ocr import READY

        slug = 'synthetic' * 25
        self.assertEqual(native_path('C:\\' + slug + '\\' + slug, windows=True),
                         '\\\\?\\C:\\' + slug + '\\' + slug)
        self.assertTrue(native_path('\\\\test.example\\share\\' + slug + '\\' + slug, windows=True).startswith(r'\\?\UNC\test.example\share' + '\\'))
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = pdf(root / 'scan.pdf', scan=True)
            target = root / slug / slug
            config = replace(Config(), ocr_placement='folder', ocr_destination_directory=str(target))
            result = process_pdf(source, root, config, READY, Event(),
                                 runner=lambda command, *_: pdf(Path(command[-1]), text=True))
            self.assertEqual(result.status, 'created', result.message)
            self.assertGreater(path_length(result.output), 260)
            self.assertTrue(Path(result.output).is_file())

    def test_low_yield_uses_sidecar_and_flags_possible_fraktur(self):
        from tests.test_ocr import READY

        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = pdf(root / 'faint.pdf', scan=True)

            def little_text(command, *_):
                target = Path(command[-1])
                pdf(target, text=True)
                target.with_suffix('.txt').write_text('Prtt Schk Nrnz', encoding='utf-8')

            result = process_pdf(source, root, Config(), READY, Event(), runner=little_text)
            self.assertEqual(result.status, 'skipped')
            self.assertIn('Hardly any text recognized', result.message)
            self.assertIn('German (Fraktur)', result.message)
            self.assertFalse(result.output)

    def test_a1_is_recognized_at_reduced_resolution(self):
        config = replace(Config(), ocr_engine='tesseract', ocr_languages='eng',
                         ocr_pdfa=False, ocr_rotate_pages=False, ocr_deskew=False)
        tools = probe(config, Event())
        if not tools.ready or not tools.textonly_pdf:
            self.skipTest(tools.message)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = unreadable_pdf(root / 'a1.pdf')
            writer = PdfWriter(clone_from=source)
            writer.pages[0].mediabox.upper_right = 1684, 2384
            writer.pages[0].cropbox.upper_right = 1684, 2384
            writer.write(source)
            self.assertEqual(analyze(source).large_pages, (1,))
            result = process_pdf(source, root, config, tools, Event(), mode='auto')
            self.assertEqual(result.status, 'created', result.message)
            self.assertEqual(result.reduced_pages, (1,))

    def test_comparison_ignores_ordinary_text_and_reports_missing_tesseract(self):
        from unittest.mock import patch
        from document_search.pdf_audit.comparison import compare_results
        from document_search.test_run_pdf_fixtures import mismatched_pdf

        with TemporaryDirectory() as folder:
            root = Path(folder)
            ordinary = analyze(pdf(root / 'plain.pdf', text=True))
            candidate = analyze(mismatched_pdf(root / 'mismatch.pdf'))
            self.assertEqual(ordinary.suspicious_page, 0)
            self.assertEqual(candidate.suspicious_page, 1)
            with patch('document_search.ocr.discovery.find_tool', return_value=None) as available:
                compare_results([ordinary], Config(), Event(), Mock(), Mock())
                available.assert_not_called()
                rows = [candidate]
                compare_results(rows, Config(), Event(), Mock(), Mock())
                self.assertEqual(rows[0].comparison_note, 'tesseract_missing')
                self.assertFalse(rows[0].compared)

    def test_automatic_comparison_marks_mismatch_and_keeps_additional_image_text_as_hint(self):
        from document_search.pdf_audit.cache import AuditCache
        from document_search.test_run_pdf_fixtures import mismatched_pdf, partial_image_text_pdf
        from document_search.ui.pdf_audit_workers import FileAuditThread

        config = replace(Config(), ocr_engine='tesseract', ocr_languages='eng',
                         ocr_pdfa=False, ocr_rotate_pages=False, ocr_deskew=False)
        tools = probe(config, Event())
        if not tools.ready or not tools.textonly_pdf:
            self.skipTest(tools.message)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            wrong = mismatched_pdf(root / 'wrong.pdf')
            more = partial_image_text_pdf(root / 'more.pdf')
            cache_path = root / 'checking.sqlite'
            worker = FileAuditThread(cache_path, (str(wrong), str(more)), (), config=config)
            changed = []
            worker.comparison_updated.connect(lambda _, result: changed.append(result))
            worker.start()
            try:
                wait_for(lambda: not worker.isRunning() and len(changed) >= 2,
                         timeout=60, state=lambda: f'worker running={worker.isRunning()}, comparisons={len(changed)}')
            finally:
                if worker.isRunning():
                    worker.cancelled.set()
                    self.assertTrue(worker.wait(COMPLETION_TIMEOUT * 1000))
            self.assertEqual(len(changed), 2)
            mismatch, image_text = changed
            self.assertTrue(mismatch.compared, mismatch.comparison_note)
            self.assertTrue(image_text.compared, image_text.comparison_note)
            self.assertEqual(mismatch.status, 'mismatch')
            self.assertEqual(default_pages(mismatch, 'auto'), (1,))
            self.assertEqual(image_text.image_text, (1,))
            self.assertEqual(default_pages(image_text, 'auto'), ())
            cache = AuditCache(cache_path)
            try:
                self.assertTrue(cache.get(wrong, mismatch.identity).compared)
            finally:
                cache.close()
            result = process_pdf(wrong, root, config, tools, Event(), mode='auto',
                                 mismatch_pages=mismatch.mismatch, compared_identity=mismatch.identity)
            self.assertEqual(result.status, 'created', result.message)
            self.assertEqual(result.overlay_pages, (1,))

    def test_unreadable_pages_use_tesseract_when_paddle_is_chosen(self):
        """Windows check of 0.42.0: “Automatic” chose PaddleOCR, unreadable pages were skipped."""
        config = replace(Config(), ocr_engine='tesseract', ocr_languages='eng', ocr_pdfa=False,
                         ocr_rotate_pages=False, ocr_deskew=False)
        tools = probe(config, Event())
        if not tools.ready or not tools.textonly_pdf:
            self.skipTest(tools.message)
        paddle = replace(tools, engine='paddleocr', tesseract='', textonly_pdf=False)
        with TemporaryDirectory() as folder:
            source = unreadable_pdf(Path(folder) / 'broken.pdf')
            result = process_pdf(source, Path(folder), replace(config, ocr_engine='paddleocr'), paddle, Event(),
                                 unreadable_action='overlay')
        self.assertEqual(result.status, 'created', result.message)
        self.assertEqual(result.overlay_pages, (1,))
        self.assertFalse(result.skipped_unreadable)

    def test_rebuilt_pages_use_the_chosen_engine(self):
        """Rebuilt pages are recognized by the selected engine, not always by Tesseract."""
        config = replace(Config(), ocr_engine='tesseract', ocr_languages='eng', ocr_pdfa=False,
                         ocr_rotate_pages=False, ocr_deskew=False)
        tools = probe(config, Event())
        if not tools.ready:
            self.skipTest(tools.message)
        paddle = replace(tools, engine='paddleocr', executable='paddle-ocrmypdf', tesseract='', textonly_pdf=False)
        commands = []

        def runner(command, *args, **kwargs):
            commands.append(command)
            raise ConfigurationError('canceled')
        with TemporaryDirectory() as folder:
            source = unreadable_pdf(Path(folder) / 'broken.pdf')
            process_pdf(source, Path(folder), replace(config, ocr_engine='paddleocr'), paddle, Event(),
                        unreadable_action='force', runner=runner)
        self.assertEqual(commands[0][0], 'paddle-ocrmypdf')
        self.assertTrue({'--force-ocr'} & set(commands[0]) or 'force' in commands[0])

    def test_overlay_word_position_on_rotated_and_cropped_pages(self):
        from PySide6.QtCore import QModelIndex
        from PySide6.QtPdf import QPdfSearchModel
        from document_search.ocr.text_overlay import render_document
        from document_search.ui.preview.position_text import positioned_words

        config = replace(Config(), ocr_engine='tesseract', ocr_languages='eng',
                         ocr_pdfa=False, ocr_rotate_pages=False, ocr_deskew=False)
        tools = probe(config, Event())
        if not tools.ready or not tools.textonly_pdf:
            self.skipTest(tools.message)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            fixture = unreadable_pdf(root / 'fixture.pdf', keep_unicode=True)
            readable = root / 'readable.pdf'
            writer = PdfWriter()
            for angle in (90, 180, 270, 0):
                page = writer.add_page(PdfReader(fixture).pages[0])
                width, height = map(float, (page.mediabox.width, page.mediabox.height))
                if angle:
                    transform = {90: (0, 1, -1, 0, height, 0), 180: (-1, 0, 0, -1, width, height),
                                 270: (0, -1, 1, 0, 0, width)}[angle]
                    page.add_transformation(transform)
                    if angle in (90, 270):
                        page.mediabox.upper_right = height, width
                        page.cropbox.upper_right = height, width
                    page.rotate(angle)
                else:
                    page.cropbox.lower_left = 20, 30
                    page.cropbox.upper_right = width - 19, height - 24
            writer.write(readable)
            for page in writer.pages:
                for font in page['/Resources']['/Font'].values():
                    font.get_object().pop('/ToUnicode', None)
            source = root / 'unreadable.pdf'
            writer.write(source)
            result = process_pdf(source, root, config, tools, Event(), mode='auto')
            self.assertEqual(result.status, 'created', result.message)
            self.assertEqual(result.overlay_pages, (1, 2, 3, 4))
            with render_document(fixture) as original, render_document(result.output) as recognized:
                reference = next(word.rect for word in positioned_words(original, 0)[0] if word.text == 'SYNTHETIC')
                search = QPdfSearchModel()
                search.setDocument(recognized)
                search.setSearchString('SYNTHETIC')
                wait_for(lambda: search.rowCount(QModelIndex()) >= 4,
                         state=lambda: f'matches={search.rowCount(QModelIndex())}')
                matches = {search.resultAtIndex(i).page(): search.resultAtIndex(i).rectangles()[0].normalized()
                           for i in range(search.rowCount(QModelIndex()))}
                self.assertEqual(set(matches), set(range(4)))
                for index, angle in enumerate((90, 180, 270, 0)):
                    with self.subTest(angle=angle):
                        x, y, width, height = reference
                        before = (x, y, width, height) if angle else (x - 20, y - 24, width, height)
                        after = next(word.rect for word in positioned_words(recognized, index)[0] if word.text == 'SYNTHETIC')
                        match = matches[index]
                        # Position exact to 10 pt; width and height of words depend on the Tesseract version (5.3.4: 121
                        # instead of 135 pt), hence 20 pt.
                        for expected, actual, delta in zip(before, after, (10, 10, 20, 20)):
                            self.assertAlmostEqual(expected, actual, delta=delta)
                        for expected, actual, delta in zip(before, (match.x(), match.y(), match.width(), match.height()),
                                                           (10, 10, 20, 20)):
                            self.assertAlmostEqual(expected, actual, delta=delta)

    def test_ocr_results_open_in_text_mode_and_searchable_input_is_disabled(self):
        from document_search.ui.pdf_audit_dialog import PdfAuditDialog
        from unittest.mock import patch

        config = replace(Config(), ocr_engine='tesseract', ocr_languages='eng',
                         ocr_pdfa=False, ocr_rotate_pages=False, ocr_deskew=False)
        tools = probe(config, Event())
        if not tools.ready or not tools.textonly_pdf:
            self.skipTest(tools.message)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dialog = PdfAuditDialog(root / 'audit.sqlite', QSettings(str(root / 'layout.ini'), QSettings.Format.IniFormat),
                                    config=config)
            dialog.show()
            try:
                source = pdf(root / 'text.pdf', text=True)
                self.assertTrue(dialog.accept_files((str(source),)))
                wait_for(lambda: dialog.worker is None, state=lambda: audit_state(dialog))
                self.assertFalse(dialog.ocr_button.isEnabled())
                self.assertEqual(dialog.ocr_button.toolTip(), 'All marked PDFs are already searchable')
                dialog.ocr_mode.setCurrentIndex(dialog.ocr_mode.findData('redo'))
                self.assertEqual(dialog.ocr_button.text(), 'Start OCR (1 PDF(s), 1 page(s))')
                self.assertTrue(dialog.ocr_button.isEnabled())
                dialog.ocr_mode.setCurrentIndex(dialog.ocr_mode.findData('auto'))

                broken = unreadable_pdf(root / 'broken.pdf')
                self.assertTrue(dialog.accept_files((str(broken),)))
                wait_for(lambda: dialog.worker is None, state=lambda: audit_state(dialog))
                dialog.sections[1].set_expanded(False)
                with patch.object(dialog.auditOcr, 'read_decision', return_value={'unreadable_action': 'overlay'}) as decision:
                    dialog.begin_ocr()
                    wait_for(lambda: dialog.worker is None and dialog.run_results.active(),
                             timeout=60, state=lambda: audit_state(dialog))
                    decision.assert_called_once()
                selected = dialog.run_results.selected()
                self.assertIsNotNone(selected)
                self.assertEqual(dialog.run_results.table.item(0, 1).text(), 'Unreadable text overlaid (1 page(s)) · Tesseract')
                self.assertTrue(dialog.sections[1].expanded)
                preview = dialog.page_preview
                self.assertEqual(preview.path, selected.output)
                self.assertEqual(preview.viewer.display_mode, 1)
                wait_for(lambda: 0 in preview.viewer.position_words)
                self.assertIn(0, preview.viewer.hidden_text_pages)
                shown = ' '.join(word.text for word in preview.viewer.position_words[0])
                self.assertIn('SYNTHETIC DOCUMENT TEST', shown)
                self.assertFalse(any(unusable_character(character) for character in shown))
                self.assertEqual(preview.pages.source.selected, {1})
                dialog.run_results.toggle_original()
                self.assertEqual(preview.path, str(broken))
                dialog.run_results.toggle_original()
                self.assertEqual(preview.path, selected.output)
            finally:
                dialog.close()
                wait_for(lambda: dialog.worker is None and not dialog.isVisible(),
                         state=lambda: audit_state(dialog))
