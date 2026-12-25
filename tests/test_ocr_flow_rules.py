"""OCR of one file: every way out, the order of the steps, and what stays on the drive afterwards."""
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from document_search.errors import ConfigurationError, UserCancelled
from document_search.ocr import engine, replacement
from document_search.ocr.discovery import OcrToolchain
from document_search.pdf_audit.cache import signature
from tests.ocr_flow_double import GOOD, READY, OcrFlow


class FlowTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.number = 0

    def flow(self, **options):
        self.number += 1
        folder = self.root / str(self.number)
        folder.mkdir()
        return OcrFlow(folder, **options)

    def assert_unchanged(self, flow):
        self.assertEqual((flow.files(), flow.source.read_bytes()), (['example.pdf'], b'original'))


class RefusalTests(FlowTestCase):
    def check(self, options, run, status, message, **values):
        flow = self.flow(**options)
        result = flow.run(**run)
        self.assertEqual((result.status, result.message), (status, message))
        self.assertEqual({key: getattr(result, key) for key in values}, values)
        self.assertEqual(flow.commands(), [])
        self.assert_unchanged(flow)

    def test_skipped_files_name_the_reason(self):
        protected = 'Skipped: protected, not approved'
        no_layer = replace(READY, textonly_pdf=False)
        scant = dict(no_text=(), scant_scan=(1,), status='text')
        for checked, run, message, values in (
            (dict(status='uncheckable', protection='certificate'), {}, 'Skipped: certificate encryption not supported',
             dict(reason='certificate')),
            (dict(restricted=True), dict(request_password=lambda path: None), protected, dict(reason='protected')),
            (dict(signed=True), {}, protected, dict(reason='protected')),
            (dict(protection='password'), dict(allow_unprotected_output=True, request_password=lambda path: None), protected,
             dict(reason='protected')),
            (dict(status='text'), {}, 'Skipped: already searchable', dict(reason='searchable', pages=2)),
            (dict(attachments=True), dict(replace_source=True), 'Skipped: original with attachments not approved', {}),
            (dict(no_text=()), {}, 'No confirmed image-based pages without text.', dict(pages=2)),
            ({}, dict(mismatch_pages=(1,), compared_identity='other'),
             'The file was changed since the text comparison. Check it again.', {}),
        ):
            with self.subTest(message=message, checked=checked):
                self.check(dict(checked=checked), run, 'skipped', message, **values)
        self.check(dict(checked=scant, tools=no_layer), {}, 'skipped',
                   'Skipped: a scan with little text needs Tesseract with textonly_pdf.')
        self.check(dict(tools=OcrToolchain('ocr_missing', 'not there')), {}, 'skipped', 'not there')

    def test_places_that_are_not_touched(self):
        smb = 'SMB processing is not explicitly enabled.'
        for answers, message in (([True], smb), ([False, True], smb), ([False, False, True], smb)):
            with self.subTest(answers), patch.object(engine, 'network_path', side_effect=answers):
                self.check({}, {}, 'skipped', message)
        flow = self.flow()
        link = flow.folder / 'link.pdf'
        link.symlink_to(flow.source)
        flow.source = link
        self.assertEqual(flow.run().message, 'File links are not followed automatically.')
        flow = self.flow()
        info = os.stat(flow.source)
        with patch.object(engine.Path, 'stat', lambda path, **options: type('Info', (), dict(
                st_file_attributes=engine.PLACEHOLDER, st_mode=info.st_mode, st_size=1))()):
            self.assertEqual(flow.run().message, 'Online placeholder; it is not downloaded.')

    def test_errors_before_the_recognition(self):
        for checked, options, run, message in (
            ({}, {}, dict(mode='other'), 'Unknown OCR mode.'),
            ({}, dict(tools=replace(READY, redo=())), dict(mode='redo'), 'This OCRmyPDF version does not support safely redoing OCR.'),
            (dict(restricted=True), {}, {}, 'Editing/copying restrictions: file-specific approval missing.'),
            (dict(signed=True), dict(tools=replace(READY, invalidate_signatures=False)), dict(allow_signed=True),
             'This OCRmyPDF version does not support the confirmed removal of signatures.'),
            (dict(encrypted=True), {}, {},
             'Output protection unresolved. Without explicit approval, no unencrypted output is created.'),
            (dict(status='partial', no_text=(1,)), {}, dict(mode='missing'), 'Mixed document: choose “Add missing text”.'),
            (dict(writable=False), {}, dict(replace_source=True), 'The source file is read-only; create an OCR copy.'),
            (dict(unreadable=(1,), no_text=()), dict(tools=replace(READY, textonly_pdf=False)), dict(unreadable_action='overlay'),
             'Tesseract does not support the confirmed text layer. Start OCR again.'),
            ({}, dict(config=dict(ocr_max_mb=0)), {}, 'The PDF exceeds the OCR size limit (at most 128 MiB).'),
        ):
            with self.subTest(message):
                self.check(dict(checked=checked, **options), run, 'error', message)
        flow = self.flow(checked=dict(attachments=True))
        flow.manifests = [()]
        self.assertEqual(flow.run().message, 'Embedded attachments could not be checked.')
        flow = self.flow(checked=dict(form_pages=(1,)))
        with patch('builtins.sorted', side_effect=lambda values, **options: ['fails'] if values == {1} else list(values)):
            self.assertEqual(flow.run(flatten_forms=True).message, 'The PDF could not be prepared with authorization.')
        flow = self.flow()
        with patch.object(engine, 'copy_bounded', side_effect=lambda *args: flow.source.write_bytes(b'changed content')):
            self.assertEqual(flow.run().message, 'The source file was changed during preparation.')
        flow = self.flow()
        with patch.object(engine, 'signature', side_effect=RuntimeError('unexpected')):
            self.assertIn('OCR failed.', flow.run().message)
        self.assertEqual(flow.steps('ocr'), [("RuntimeError('unexpected')",)])

    def test_destination(self):
        flow = self.flow()
        for destination in ('missing', 'example.pdf'):
            result = engine.process_pdf(flow.source, flow.folder / destination, flow.config, flow.tools, flow.event)
            self.assertEqual(result.status, 'error')
        other = self.root / 'other'
        other.symlink_to(flow.folder)
        result = engine.process_pdf(flow.source, other, flow.config, flow.tools, flow.event)
        self.assertEqual(result.message, 'The destination folder is not available locally or is a link.')
        self.assert_unchanged(flow)

    def test_password_is_asked_until_it_fits(self):
        flow = self.flow(checked=dict(encrypted=True, protection='permissions'))
        flow.analyses = [dict(status='uncheckable', protection='password'), dict(status='uncheckable', protection='password')]
        answers = iter(['wrong', 'right'])
        result = flow.run(allow_unprotected_output=True, request_password=lambda path: next(answers))
        self.assertEqual(result.status, 'created')
        self.assertEqual(flow.steps('check'), [(None,), ('wrong',), ('right',)])
        self.assertEqual(flow.steps('prepare'), [('right', dict(allow_restricted=False, allow_signed=False))])


class RecognitionTests(FlowTestCase):
    def test_command_of_a_plain_scan(self):
        flow = self.flow(config=dict(ocr_rotate_pages=False))
        result = flow.run()
        self.assertEqual(flow.commands(), [[
            'ocr', '-l', 'deu+eng', '--mode', 'skip', '--output-type', 'pdf', '--sidecar', '/output.txt', '--optimize', '0',
            '--jobs', '1', '--verbose', '1', '/input.pdf', '/output.pdf']])
        self.assertEqual((result.status, result.mode, result.processed_pages, result.engine, result.pages),
                         ('created', 'missing', (1, 2), 'tesseract', 2))
        self.assertEqual(result.message, 'synthetic tools.  Text layer: missing. OCR created. Please check the quality. '
                                         'Full-text search on the NAS may find the new text only after the next indexing.')
        self.assertEqual(flow.files(), ['example.pdf', 'example_OCR.pdf'])
        self.assertEqual(flow.steps('tesseract'), [('ocr', 2)])

    def test_environment_of_the_tools(self):
        tools = replace(READY, engine='paddleocr', engine_environment=(('A', 'b'),), ghostscript='gs', extra_args=('--plugin',))
        flow = self.flow(tools=tools, config=dict(ocr_tessdata='models'))
        flow.run()
        self.assertEqual(flow.steps('run')[0][2], dict(engine_environment=(('A', 'b'),), ghostscript='gs', page_total=2))
        self.assertIn('--quiet', flow.commands()[0])
        flow = self.flow(tools=replace(READY, ghostscript='gs'), config=dict(ocr_tessdata='models'))
        flow.run()
        self.assertEqual(flow.steps('run')[0][2], dict(tessdata='models', ghostscript='gs'))

    def test_selected_pages(self):
        flow = self.flow(checked=dict(no_text=(1, 2, 3), image_pages=(1, 2), graphics=(3,)), pages=3)
        result = flow.run(pages=(2, 3))
        command = flow.commands()[0]
        self.assertEqual(command[command.index('--pages') + 1], '2-3')
        self.assertEqual(result.processed_pages, (2, 3))

    def test_pages_without_readable_text(self):
        checked = dict(no_text=(1,), unreadable=(2,), status='partial')
        flow = self.flow(checked=checked)
        result = flow.run()
        self.assertEqual([command[-1] for command in flow.commands()], ['/base.pdf', 'tessedit_create_pdf=1'])
        self.assertEqual(flow.steps('compose'), [('base.pdf', [2], True)])
        self.assertEqual((result.overlay_pages, result.processed_pages, result.engine), ((2,), (1, 2), 'tesseract'))
        self.assertIn('Unreadable text overlaid (1 page(s))', result.message)
        flow = self.flow(checked=checked)
        result = flow.run(unreadable_action='force')
        self.assertEqual([(command[3:5], command[-2:]) for command in flow.commands()],
                         [(['--mode', 'force'], ['/input.pdf', '/rebuilt.pdf']), (['--mode', 'skip'], ['/rebuilt.pdf', '/output.pdf'])])
        self.assertEqual((result.rebuilt_pages, result.processed_pages), ((2,), (1, 2)))
        self.assertIn('Pages rebuilt (1 page(s))', result.message)
        flow = self.flow(checked=dict(checked, no_text=()), tools=replace(READY, skip=('--skip-text',)))
        flow.run(unreadable_action='force')
        self.assertEqual(flow.commands()[0][3], '--force-ocr')
        self.assertEqual(flow.commands()[0][-1], '/output.pdf')

    def test_other_engine_borrows_the_text_layer(self):
        paddle = replace(READY, engine='paddleocr', textonly_pdf=False, message='paddle')
        checked = dict(no_text=(1,), unreadable=(2,), status='partial')
        flow = self.flow(checked=checked, tools=paddle)
        flow.tesseract = READY
        self.assertEqual(flow.run().engine, 'paddleocr+tesseract')
        flow = self.flow(checked=checked, tools=paddle)
        self.assertEqual((flow.run().rebuilt_pages, flow.commands()[0][4]), ((2,), 'force'))
        flow = self.flow(checked=dict(no_text=(), scant_scan=(1, 2), status='text'), tools=paddle)
        flow.tesseract = READY
        self.assertEqual(flow.run().processed_pages, (1, 2))

    def test_several_pages_at_once(self):
        flow = self.flow(checked=dict(no_text=(), unreadable=(1, 2, 3), status='partial'), pages=3, workers=2, dpi=100,
                         config=dict(ocr_tessdata='models', ocr_rotate_pages=False))
        result = flow.run()
        self.assertEqual(flow.steps('progress'), [('Text layer: page 2 of 3 in progress',), ('Text layer: page 3 of 3 in progress',)])
        self.assertEqual([entry[2] for entry in flow.steps('run')],
                         [dict(tessdata='models', engine_environment=(('OMP_THREAD_LIMIT', '1'),))] * 3)
        self.assertEqual(result.reduced_pages, (1, 2, 3))

        def fail(command):
            raise engine.OcrTimeout()
        flow = self.flow(checked=dict(no_text=(), unreadable=(1, 2), status='partial'))
        flow.on_run = fail
        self.assertEqual(flow.run().message, 'OCR time limit reached at page 1.')
        flow = self.flow(config=dict(ocr_timeout_seconds=0))
        self.assertEqual(flow.run().message, 'OCR time limit reached.')

    def test_large_pages(self):
        large = dict(large_pages=(1,))
        flow = self.flow(checked=large)
        flow.run()
        self.assertEqual((flow.steps('reduce'), flow.steps('compose')), ([], [('base.pdf', [1], True)]))
        flow = self.flow(checked=large)
        self.assertEqual(flow.run(mode='redo').reduced_pages, (1,))
        self.assertEqual((flow.steps('reduce'), flow.commands()[0][-2]), ([([1],)], '/reduced-input.pdf'))

    def test_repair_of_the_character_mapping(self):
        checked = dict(no_text=(), unreadable=(1, 2), status='partial')
        words = self.root / 'words.sqlite'
        for repaired, composed, message in (
            ((1,), [('repaired.pdf', [2], True)], 'Character mapping repaired (1 page(s)) · Text layer added (1 page(s))'),
            ((1, 2), [], 'Character mapping repaired (2 page(s))'), ((), [('input.pdf', [1, 2], False)], 'Unreadable text overlaid'),
            (ValueError(), [('input.pdf', [1, 2], False)], 'Unreadable text overlaid'),
        ):
            with self.subTest(repaired):
                flow = self.flow(checked=checked)
                flow.repaired = repaired
                result = flow.run(unreadable_action='repair', dictionary_path=str(words))
                self.assertEqual(flow.steps('repair'), [({1: 'ocr-layer.box', 2: 'ocr-layer.box'}, words.exists())])
                self.assertEqual(flow.steps('compose'), composed)
                self.assertIn(message, result.message)
                self.assertEqual(result.engine, 'tesseract')
                words.touch()
        flow = self.flow(checked=checked)
        flow.repaired = UserCancelled()
        with self.assertRaises(UserCancelled):
            flow.run(unreadable_action='repair')
        self.assert_unchanged(flow)

    def test_forms_are_merged_into_the_page(self):
        checked = dict(status='text', no_text=(), form_pages=(1,))
        flow = self.flow(checked=checked)
        result = flow.run(flatten_forms=True)
        self.assertEqual((flow.commands(), result.flattened_pages, result.status), ([], (1,), 'created'))
        self.assertEqual((flow.folder / 'example_OCR.pdf').read_bytes(), b'prepared')
        flow = self.flow(checked=checked, config=dict(ocr_pdfa=True), tools=replace(READY, ghostscript_ready=True))
        flow.run(flatten_forms=True)
        self.assertEqual(flow.commands()[0][flow.commands()[0].index('--pages') + 1], '1')

    def test_little_recognized_text(self):
        flow = self.flow()
        flow.sidecar = {1: 'a', 2: 'b'}
        result = flow.run()
        self.assertEqual((result.status, result.weak_pages), ('skipped', (1, 2)))
        self.assertEqual(result.message, 'Hardly any text recognized (handwriting, very faint or coarse original?)')
        flow = self.flow()
        flow.sidecar = {1: 'brrr krrr trrr', 2: ''}
        self.assertIn('Check the language pack', flow.run().message)
        self.assert_unchanged(flow)
        flow = self.flow()
        flow.sidecar = {1: GOOD * 2, 2: ''}
        self.assertEqual((flow.run().weak_pages, flow.files()), ((2,), ['example.pdf', 'example_OCR.pdf']))
        flow = self.flow()
        flow.sidecar = None
        self.assertEqual(flow.run().processed_pages, (1, 2))


class PublicationTests(FlowTestCase):
    def test_unusable_outputs_are_not_published(self):
        unreadable = 'OCR output is not completely readable or has a different page count.'
        for checked, result, run, message in (
            ({}, dict(pages=3), {}, unreadable), ({}, dict(status='uncheckable'), {}, unreadable),
            ({}, dict(encrypted=True), {}, unreadable), ({}, dict(signed=True), {}, unreadable),
            ({}, dict(no_text=(1,)), {},
             'OCR output still contains no extractable text on the affected image pages. No copy published.'),
            ({}, dict(no_text=(1,)), dict(mode='redo'),
             'OCR output still contains no extractable text on the affected image pages. No copy published.'),
            (dict(no_text=(), unreadable=(1,), status='partial'), dict(unreadable=(1,)), dict(unreadable_action='force'),
             'Rebuilt pages still contain unreadable text.'),
            (dict(form_pages=(1,)), dict(form_pages=(1,)), dict(flatten_forms=True),
             'Form values could not be merged completely into the page.'),
        ):
            for replacing in ({}, dict(replace_source=True)):
                if replacing and 'flatten_forms' in run:
                    continue
                with self.subTest(message=message, result=result, replacing=replacing):
                    flow = self.flow(checked=checked, result=result)
                    self.assertEqual(flow.run(**run, **replacing).message, message)
                    self.assert_unchanged(flow)
        flow = self.flow(checked=dict(attachments=True))
        flow.manifests = [('one',), ('other',)]
        self.assertEqual(flow.run().message, 'Embedded attachments are missing or were changed. No result file saved.')
        flow = self.flow()
        with patch.object(OcrFlow, 'runner', lambda flow, command, *args, **options: None):
            flow.sidecar = None
            self.assertEqual(flow.run().message, 'OCR output is missing or exceeds the size limit.')
        self.assert_unchanged(flow)

    def test_a_change_of_the_original_blocks_the_result(self):
        for content, keep_time, message in (
            (b'changed by hand', False, 'The original was changed during OCR; the result is not published.'),
            (b'ORIGINAL', True, 'Original content changed during OCR; nothing published.'),
        ):
            for replacing in (False, True):
                flow = self.flow()
                before = signature(flow.source.stat())
                flow.on_run = lambda command, flow=flow: flow.source.write_bytes(content)
                with self.subTest(message), patch.object(engine, 'signature', side_effect=lambda info, *args: before
                                                         if keep_time else signature(info, *args)):
                    self.assertEqual(flow.run(replace_source=replacing).message, message)
                self.assertEqual((flow.files(), flow.source.read_bytes()), (['example.pdf'], content))

    def test_cancelling_leaves_nothing_behind(self):
        for number in range(3):
            flow = self.flow(checked=dict(no_text=(1,), unreadable=(2,), status='partial'))
            calls = []

            def cancel(command, flow=flow, number=number):
                calls.append(command)
                if len(calls) == number:
                    flow.event.set()
            flow.on_run = cancel
            if not number:
                flow.event.set()
            with self.subTest(number), self.assertRaises(UserCancelled):
                flow.run(replace_source=True)
            self.assertEqual(len(calls), number)
            self.assert_unchanged(flow)

    def test_replacing_keeps_the_original_in_the_trash_or_beside_it(self):
        asked = []
        flow = self.flow()
        result = flow.run(replace_source=True, before_publish=lambda target, value: asked.append(target),
                          authorize_write=asked.append, write_origin='account')
        self.assertEqual((result.status, result.placement, result.journal), ('replaced', 'replace', ''))
        self.assertEqual((flow.source.read_bytes(), Path(result.backup).read_bytes()), (b'recognized', b'original'))
        self.assertEqual((flow.files(), asked[:2]), (['example.pdf', 'trash.bak'], [flow.source, flow.folder]))
        self.assertIn('Original replaced. ', result.message)
        flow = self.flow()
        result = flow.run(replace_source=True, recycle_original=False)
        self.assertRegex(Path(result.backup).name, r'^example\.pdf\.pre-ocr-[0-9a-f]{32}\.bak$')
        self.assertEqual(Path(result.backup).read_bytes(), b'original')

    def test_failures_of_the_program_and_of_the_exchange(self):
        def fail(command):
            raise engine.EngineProcessError('failed', name)
        for name, failed in (('tesseract', True), ('paddleocr', False)):
            flow = self.flow()
            flow.on_run = fail
            result = flow.run()
            self.assertEqual((result.message, result.engine, result.engine_failed), ('failed', name, failed))
            self.assert_unchanged(flow)
        flow = self.flow()
        with patch.object(replacement, 'atomic_replace', side_effect=OSError):
            result = flow.run(replace_source=True)
        self.assertEqual((result.status, flow.source.read_bytes()), ('error', b'original'))
        self.assertEqual(Path(result.backup).read_bytes(), b'original')
        self.assertEqual(json.loads(Path(result.journal).read_text(encoding='utf-8'))['phase'], 'prepared')


class ReplacementTests(FlowTestCase):
    """The original is never lost: at any failure it lies in its place, in the trash or in a verified backup."""

    def exchange(self, cancelled=None, **options):
        self.number += 1
        self.folder = self.root / f'exchange-{self.number}'
        self.folder.mkdir()
        self.source, output, snapshot = (self.folder / name for name in ('a.pdf', 'output', 'snapshot'))
        for path, content in ((self.source, b'original'), (output, b'new'), (snapshot, b'original')):
            path.write_bytes(content)
        return replacement.replace_original(self.source, output, snapshot, signature(self.source.stat()),
                                            cancelled or threading.Event(), **options)

    def left(self):
        return sorted(path.name for path in self.folder.iterdir() if path.name not in {'output', 'snapshot'})

    def copies(self):
        return [path.name for path in self.folder.iterdir() if path.name != 'snapshot' and path.read_bytes() == b'original']

    def test_cancelling_at_every_question(self):
        class Cancel:
            def __init__(self, after):
                self.after = after

            def is_set(self):
                self.after -= 1
                return self.after < 0
        cancelled = 0
        for after in range(12):
            try:
                self.exchange(Cancel(after), recycle=False)
            except UserCancelled:
                cancelled += 1
                self.assertEqual((self.left(), self.source.read_bytes()), (['a.pdf'], b'original'))
            else:
                self.assertEqual((len(self.copies()), self.source.read_bytes()), (1, b'new'))
        self.assertGreater(cancelled, 4)
        self.assertLess(cancelled, 12)

    def test_a_failure_at_every_copy_and_check(self):
        for name in ('copy_file', 'digest', 'sync_directory', 'atomic_replace'):
            original = getattr(replacement, name)
            for failing in range(12):
                calls = []

                def fail(*args, **options):
                    calls.append(args)
                    if len(calls) == failing + 1:
                        raise OSError('synthetic')
                    return original(*args, **options)
                with self.subTest(name, failing=failing), patch.object(replacement, name, fail):
                    try:
                        self.exchange(recycler=lambda candidate, source: str(candidate.rename(source.with_name('trash'))))
                    except (OSError, ConfigurationError):
                        pass
                    self.assertTrue(self.copies(), self.left())
                    if self.source.read_bytes() == b'original':
                        kept = [entry for entry in self.left() if entry.endswith('.bak')]
                        self.assertEqual(bool(kept), name in ('atomic_replace', 'digest') and len(self.left()) > 1)

    def test_a_recycle_bin_that_loses_the_file(self):
        def lost(candidate, source):
            candidate.unlink()
            return str(candidate)

        def altered(candidate, source):
            candidate.write_bytes(b'x')
            return str(candidate)
        for recycler in (lost, altered):
            location, journal = self.exchange(recycler=recycler)
            self.assertEqual((Path(location).read_bytes(), journal, len(self.left())), (b'original', '', 2))

    def test_refused_sources(self):
        with patch.object(replacement, 'source_lock', side_effect=ConfigurationError('locked')), \
                self.assertRaisesRegex(ConfigurationError, 'locked'):
            self.exchange()
        self.assertEqual(self.left(), ['a.pdf'])
        with self.assertRaisesRegex(ConfigurationError, 'write protection'), \
                patch.object(replacement, 'uuid', None):
            original = Path.stat
            with patch.object(Path, 'stat', lambda path, **options: type('Info', (), dict(st_mode=0o444, st_ino=1, st_dev=1,
                              st_size=1, st_mtime_ns=1, st_ctime_ns=1))() if path.name == 'a.pdf' else original(path, **options)):
                self.exchange()


class WorkerTests(FlowTestCase):
    """The worker process is replaced by a small program that writes the progress and the result."""

    def work(self, code, *, cancelled=None, timeout=20, before=None):
        job, result, progress = (self.root / name for name in ('job', 'result.json', 'progress.json'))
        program = f'import pathlib,time;r=pathlib.Path({str(result)!r});p=pathlib.Path({str(progress)!r})\n{code}'

        def start(executable):
            return subprocess.Popen([sys.executable, '-c', program], start_new_session=True), None
        with patch.object(engine, '_start_worker', start):
            return engine.run_worker(job, result, cancelled or threading.Event(), timeout, progress_file=progress, page_total=3)

    def test_result_and_its_checks(self):
        self.assertEqual(self.work("r.write_text('{\"code\": 3}')"), dict(code=3))
        for code in ('', "r.write_text('{}');raise SystemExit(1)", "r.write_text(' '*2000)"):
            (self.root / 'result.json').unlink(missing_ok=True)
            with self.subTest(code), self.assertRaisesRegex(ConfigurationError, 'worker process failed'):
                self.work(code)

    def test_progress_and_time_limit(self):
        from document_search.ocr.progress import observe

        seen = []
        with observe(seen.append), self.assertRaisesRegex(engine.OcrTimeout, 'at page 2'):
            self.work("p.write_text('{\"page\": 2}');time.sleep(30)", timeout=1.5)
        self.assertEqual(seen, ['Text recognition: page 2 of 3 in progress'])
        for content in ('{', '[2]', '7', '{"page": "2"}', '{"page": 0}', '[' + ' ' * 2000):
            (self.root / 'progress.json').write_text(content, encoding='utf-8')
            with observe(seen.append), self.assertRaisesRegex(engine.OcrTimeout, 'before the first'):
                self.work('time.sleep(30)', timeout=0.3)
        self.assertEqual(len(seen), 1)
        with self.assertRaises(engine.OcrTimeout):
            self.work('', timeout=0)

    def test_cancelling_ends_the_process(self):
        event = threading.Event()
        threading.Timer(0.3, event.set).start()
        with self.assertRaises(UserCancelled):
            self.work('time.sleep(30)', cancelled=event)
        with self.assertRaises(UserCancelled):
            self.work('', cancelled=event)


if __name__ == '__main__':
    unittest.main()
