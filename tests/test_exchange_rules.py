"""Rules for handing PDFs over to another OCR program and taking its results back."""
from dataclasses import replace
import json
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

from document_search.config.settings import Config
from document_search.errors import ConfigurationError, UserCancelled
from document_search.ocr import exchange
from document_search.ocr.exchange import ExchangeStore, abbyy_errors
from document_search.ocr.replacement import ReplacementUnconfirmed
from document_search.pdf_audit.analyzer import PdfResult

SCAN, TEXT = b'%PDF-scan ', b'%PDF-text '


def check(path, event):
    """A double for the PDF check: the content names the kind and the number of pages."""
    data = Path(path).read_bytes()
    pages = int(data.split()[1]) if len(data.split()) > 1 else 1
    if data.startswith(TEXT):
        return PdfResult(str(path), 'text', pages)
    if data.startswith(SCAN):
        return PdfResult(str(path), 'none', pages, no_text=(1,), image_pages=(1,))
    return PdfResult(str(path), 'uncheckable')


class ExchangeCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.documents, self.out = self.root / 'documents', self.root / 'out'
        self.documents.mkdir()
        self.out.mkdir()
        self.event = threading.Event()
        self.store = ExchangeStore(self.root / 'app' / 'external.sqlite')
        self.addCleanup(self.store.close)
        self.manifests = {}
        changed = patch('document_search.pdf_audit.special.attachment_manifest',
                        side_effect=lambda path: self.manifests.get(Path(path).name))
        changed.start()
        self.addCleanup(changed.stop)

    def document(self, name='file.pdf', data=SCAN + b'1'):
        path = self.documents / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def export(self, *paths, analyzer=check, features=None, **options):
        results = tuple(replace(PdfResult(str(path), 'none', 1), **(features or {})) for path in paths)

        def analyze(path, event):
            return replace(analyzer(path, event), **(features or {}))
        return self.store.export(results, self.out, self.event, analyzer=analyze, **options)['id']

    def exported(self):
        return sorted(path.relative_to(self.out).as_posix() for path in self.out.rglob('*.pdf'))


class ExportTests(ExchangeCase):
    def test_the_folder_structure_follows_the_nearest_chosen_folder(self):
        first, second = self.document('a/b/one.pdf'), self.document('a/two.pdf')
        self.export(first, second, roots=(str(self.documents), str(self.documents / 'a')))
        self.assertEqual(self.exported(), ['a/b/one.pdf', 'a/two.pdf'])

    def test_without_chosen_folders_the_common_folder_counts(self):
        self.export(self.document('a/b/one.pdf'), self.document('a/c/one.pdf'))
        self.assertEqual(self.exported(), ['b/one.pdf', 'c/one.pdf'])

    def test_equal_names_get_a_mark_in_a_flat_folder(self):
        paths = [self.document(f'{folder}/one.pdf') for folder in 'abc']
        job = self.export(*paths, structure='flat')
        mark = f'(SDS {job[:8]}'
        self.assertEqual(self.exported(), sorted([f'one {mark}).pdf', f'one {mark}-2).pdf', 'one.pdf']))

    def test_the_hot_folder_is_always_flat(self):
        self.export(self.document('a/one.pdf'), self.document('b/two.pdf'), abbyy=True)
        self.assertEqual(self.exported(), ['one.pdf', 'two.pdf'])

    def refused(self, *paths, **options):
        with self.assertRaises((ConfigurationError, UserCancelled)) as caught:
            self.export(*paths, **options)
        self.assertEqual((self.exported(), self.store.jobs()), ([], ()))
        return str(caught.exception)

    def test_an_export_that_fails_leaves_no_copies(self):
        good, bad = self.document('good.pdf'), self.document('second.pdf', b'%PDF-other')
        self.assertIn('cannot be checked completely', self.refused(good, bad))
        self.assertIn('valid folder structure', self.refused(good, structure='other'))
        self.assertIn('valid folder structure', self.refused())

    def test_a_source_changed_during_the_export_is_refused(self):
        def copy(source, target, event):
            shutil.copyfile(source, target)
            Path(source).write_bytes(TEXT)
        with patch.object(exchange, 'copy_pdf', copy):
            self.assertIn('changed during the export', self.refused(self.document()))

    def test_cancelling_between_two_files_removes_the_first_copy(self):
        def analyzer(path, event):
            self.event.set()
            return check(path, event)
        self.refused(self.document('one.pdf'), self.document('two.pdf'), analyzer=analyzer)

    def test_a_copy_that_is_not_finished_does_not_stay(self):
        for error in (UserCancelled(), OSError('read failed')):
            def copy(incoming, outgoing, maximum, event, error=error):
                outgoing.write(incoming.read(4))
                raise error
            with self.subTest(error), patch.object(exchange, 'copy_bounded', copy):
                with self.assertRaises(type(error)):
                    self.export(self.document())
                self.assertEqual(self.exported(), [])

    def test_a_file_of_another_program_stays(self):
        target = self.out / 'taken.pdf'
        target.write_bytes(b'other')
        with self.assertRaises(FileExistsError):
            exchange.copy_pdf(self.document(), target, self.event)
        self.assertEqual(target.read_bytes(), b'other')

    def test_the_right_to_write_is_asked_for_each_folder(self):
        asked = []
        path = self.document('a/one.pdf')
        self.export(path, check_write=lambda *values: asked.append(values), origins={str(path): {'account_id': 'one'}})
        self.assertEqual(asked, [(str(path), self.out, self.event, {'account_id': 'one'})])

        def refuse(*values):
            raise ConfigurationError('refused')
        self.out = self.root / 'other'
        self.out.mkdir()
        with self.assertRaisesRegex(ConfigurationError, 'refused'):
            self.export(path, check_write=refuse)
        self.assertEqual(self.exported(), [])


class InspectionTests(ExchangeCase):
    def inspect(self, job, **options):
        return self.store.inspect(job, self.event, analyzer=check, **options)[0]

    def test_results_in_subfolders_are_found_on_request(self):
        for recursive, status in ((False, 'unchanged'), (True, 'ready')):
            path = self.document(f'{status}.pdf')
            job = self.export(path, recursive=recursive)
            result = self.out / 'done' / 'deep' / f'{path.stem}_OCR.pdf'
            result.parent.mkdir(parents=True, exist_ok=True)
            result.write_bytes(TEXT + b'1')
            self.assertEqual(self.inspect(job).status, status)
        ignored = self.out / '@eaDir' / 'last_OCR.pdf'
        ignored.parent.mkdir()
        ignored.write_bytes(TEXT + b'1')
        self.assertEqual(self.inspect(self.export(self.document('last.pdf'), recursive=True)).status, 'unchanged')

    def test_own_name_patterns_are_used(self):
        job = self.export(self.document(), patterns='done {name};../{name};plain')
        (self.out / 'done file.pdf').write_bytes(TEXT + b'1')
        self.assertTrue(self.inspect(job).result.endswith('done file.pdf'))

    def test_a_result_without_text_or_with_other_pages_is_an_error(self):
        job = self.export(self.document())
        for data in (SCAN + b'1 other', TEXT + b'2', b'%PDF-damaged'):
            (self.out / 'file_OCR.pdf').write_bytes(data)
            row = self.inspect(job)
            self.assertEqual((row.status, row.message[:20]), ('error', 'No complete readable'))

    def test_a_later_good_result_wins_over_an_earlier_bad_one(self):
        job = self.export(self.document())
        (self.out / 'file_OCR.pdf').write_bytes(TEXT + b'2')
        (self.out / 'file (2).pdf').write_bytes(TEXT + b'1')
        self.assertEqual((self.inspect(job).status, Path(self.inspect(job).result).name), ('ready', 'file (2).pdf'))

    def test_a_result_that_is_still_written_is_not_ready(self):
        job = self.export(self.document())
        result = self.out / 'file_OCR.pdf'
        result.write_bytes(TEXT + b'1')

        def analyzer(path, event):
            result.write_bytes(result.read_bytes() + b' more')
            return check(path, event)
        row = self.store.inspect(job, self.event, analyzer=analyzer)[0]
        self.assertEqual((row.status, row.message), ('error', 'The result is still being written.'))

    def test_a_missing_original_is_an_error_and_a_changed_one_a_conflict(self):
        path = self.document()
        job = self.export(path)
        path.write_bytes(SCAN + b'1 changed')
        self.assertEqual(self.inspect(job).status, 'conflict')
        path.unlink()
        self.assertEqual(self.inspect(job).status, 'error')

    def test_the_hot_folder_shows_whether_a_file_waits_or_is_processed(self):
        job = self.export(self.document(), abbyy=True)
        self.assertEqual(self.inspect(job).status, 'waiting')
        (self.out / 'file.pdf').unlink()
        self.assertEqual(self.inspect(job).status, 'processing')
        with patch.object(exchange, 'abbyy_errors', return_value=('Error: my-file.pdf', 'Error: file.pdf broken')):
            row = self.inspect(job)
        self.assertEqual((row.status, row.message, row.abbyy), ('error', 'Error: file.pdf broken', True))

    def test_log_entries_older_than_the_export_do_not_count(self):
        self.assertEqual(abbyy_errors(self.out, 'no date'), ())
        self.assertEqual(abbyy_errors(self.out, '2020-01-01T00:00:00+00:00'), ())

    def test_too_many_files_are_refused(self):
        job = self.export(self.document(), recursive=True)
        with patch.object(exchange.os, 'walk', return_value=[(str(self.out), [], ['x.pdf'] * 10001)]):
            self.assertEqual(self.inspect(job).status, 'error')

    def test_cancelling_ends_the_check(self):
        job = self.export(self.document())
        self.event.set()
        with self.assertRaises(UserCancelled):
            self.inspect(job)


class ImportTests(ExchangeCase):
    def ready(self, data=TEXT + b'1', **options):
        for folder in (self.documents, self.out):
            shutil.rmtree(folder)
            folder.mkdir()
        self.path = self.document()
        self.job = self.export(self.path, **options)
        self.result = self.out / 'file_OCR.pdf'
        self.result.write_bytes(data)
        self.before = self.path.read_bytes()

    def run_import(self, *, permission=None, **options):
        shown = []
        with patch('document_search.ocr.recycle.availability', return_value=(False, '')):
            outputs = self.store.import_results(
                self.job, self.event, analyzer=options.pop('analyzer', check), on_result=shown.append,
                permissions={str(self.path): permission or {}}, **options)
        self.assertEqual(shown, list(outputs))
        return outputs[0]

    def refused(self, **options):
        output = self.run_import(**options)
        self.assertEqual((self.path.read_bytes(), [path.name for path in self.documents.rglob('*.*')]),
                         (self.before, ['file.pdf']))
        self.assertTrue(self.result.exists())
        self.assertIn(self.job, [job['id'] for job in self.store.jobs()])
        return output.status, output.message

    def test_a_copy_is_saved_and_the_job_ends(self):
        self.ready()
        output = self.run_import()
        self.assertEqual((output.status, Path(output.output).read_bytes()), ('created', TEXT + b'1'))
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertEqual((self.exported(), self.store.jobs()), ([], ()))

    def test_replacing_keeps_a_backup(self):
        self.ready()
        output = self.run_import(replace_source=True)
        self.assertEqual((output.status, self.path.read_bytes()), ('replaced', TEXT + b'1'))
        self.assertEqual(Path(output.backup).read_bytes(), self.before)

    def test_a_skipped_file_stays(self):
        self.ready()
        self.assertEqual(self.refused(permission={'skip_reason': 'signed'})[0], 'skipped')

    def test_special_documents_need_their_own_approval(self):
        for features, key, text in (
                (dict(signed=True), 'allow_signed', 'remove the signature'),
                (dict(restricted=True), 'allow_restricted', 'editing restriction'),
                (dict(encrypted=True), 'allow_unprotected_output', 'unencrypted output')):
            with self.subTest(key=key):
                self.ready(features=features)
                status, message = self.refused()
                self.assertIn(text, message)
                self.assertEqual(self.run_import(permission={key: True}).status, 'created')

    def test_attachments_must_survive(self):
        self.ready(features=dict(attachments=True))
        self.assertEqual(self.refused(replace_source=True)[0], 'skipped')
        self.manifests = {'original.pdf': ['attached'], 'result.pdf': []}
        self.assertIn('attachments are missing', self.refused()[1])
        self.manifests = {}
        output = self.run_import(replace_source=True, permission={'allow_attachment_replace': True})
        self.assertEqual(output.status, 'replaced')

    def test_changes_between_check_and_import_are_refused(self):
        real = self.store.inspect
        for change, text in ((lambda: self.path.write_bytes(SCAN + b'1 new'), 'changed in the meantime'),
                             (lambda: self.result.write_bytes(TEXT + b'1 new'), 'changed since the check')):
            self.ready()

            def inspect(*args, **options):
                rows = real(*args, **options)
                change()
                return rows
            with patch.object(self.store, 'inspect', inspect):
                output = self.run_import()
            self.assertIn(text, output.message)
            self.assertEqual(sorted(path.name for path in self.documents.iterdir()), ['file.pdf'])

    def analyzer(self, act):
        """The check of the private copy, after the check of the returned file, runs ``act``."""
        def analyze(path, event):
            return check(path, event) if Path(path).parent == self.out else act(path, event)
        return analyze

    def test_the_result_is_checked_again_before_it_is_saved(self):
        self.ready()
        broken = self.analyzer(lambda path, event: PdfResult(str(path), 'uncheckable'))
        self.assertIn('no longer completely readable', self.refused(analyzer=broken)[1])

        def change(path, event):
            self.path.write_bytes(SCAN + b'1 new')
            return check(path, event)
        self.assertIn('changed during preparation', self.run_import(analyzer=self.analyzer(change)).message)
        self.assertEqual(self.path.read_bytes(), SCAN + b'1 new')

    def test_failures_are_reported_without_ending_the_import(self):
        self.ready()
        with patch.object(exchange, 'publish', side_effect=OSError('private detail')):
            self.assertIn('Import not possible', self.refused()[1])
        error = ReplacementUnconfirmed(self.root / 'backup', self.root / 'journal')
        with patch.object(exchange, 'replace_original', side_effect=error):
            output = self.run_import(replace_source=True)
        self.assertEqual((output.message, output.backup, output.journal),
                         (str(error), str(self.root / 'backup'), str(self.root / 'journal')))
        with patch.object(exchange, 'publish', side_effect=UserCancelled()), self.assertRaises(UserCancelled):
            self.run_import()

    def test_the_right_to_write_is_checked_for_every_way(self):
        origin = {'account_id': 'one'}
        for options in (dict(), dict(replace_source=True),
                        dict(placement=Config(ocr_placement='subfolder'))):
            with self.subTest(way=list(options)):
                asked = []
                self.ready(origins={str(self.documents / 'file.pdf'): origin})
                output = self.run_import(check_write=lambda *values: asked.append((values[0], values[3])), **options)
                self.assertEqual(output.account_id, 'one')
                self.assertEqual(set(map(json.dumps, asked)), {json.dumps((str(self.path), origin))})

                def refuse(*values):
                    raise ConfigurationError('refused')
                self.ready()
                self.assertEqual(self.refused(check_write=refuse, **options)[1], 'refused')

    def test_an_imported_file_is_not_imported_twice(self):
        self.ready()
        second = self.document('second.pdf')
        self.job = self.export(self.path, second, structure='flat')
        (self.out / 'file_OCR.pdf').write_bytes(TEXT + b'1')
        name = json.loads(self.store.db.execute('SELECT payload FROM exports WHERE id=?', (self.job,)).fetchone()[0])['entries'][0]['name']
        self.assertTrue(name.startswith('file (SDS'))
        (self.out / name).write_bytes(TEXT + b'1')
        self.assertEqual(self.run_import().status, 'created')
        rows = self.store.inspect(self.job, self.event, analyzer=check)
        self.assertEqual([row.status for row in rows], ['imported', 'unchanged'])


if __name__ == '__main__':
    unittest.main()
