"""Hand-over to ABBYY: every way out, and that no own file stays in the watched folders."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from document_search.errors import ConfigurationError, UserCancelled
from document_search.ocr import abbyy_batch
from document_search.self_test import portable_pdf
from tests.test_abbyy_hotfolder_0350 import AbbyyTests as Folders

# The double is only the base here; its own tests run in their module.
Folders = type('Folders', (Folders,), {name: None for name in dir(Folders) if name.startswith('test_')})


class HandoverTests(Folders):
    def own_files(self):
        return [path.name for folder in (self.incoming, self.outgoing) for path in folder.rglob('sds-*')]

    def used(self):
        return self.usage.total()

    def run_with(self, action, count=1, **options):
        """``action`` runs at every wait; it sees the handed over files."""
        jobs = self.jobs(count)
        batch = self.batch(hook=lambda: action(sorted(self.incoming.glob('sds-*.pdf'))))
        result = batch.run(jobs)
        self.assertEqual(self.own_files(), [])
        return [result[job['key']] for job in jobs], jobs

    def test_cancelling_before_the_handoff_counts_no_page(self):
        copy = abbyy_batch.copy_bounded

        def cancel_after_copy(*args):
            copy(*args)
            self.event.set()
        for count in (1, 2):
            self.event.clear()
            with self.subTest(count), patch.object(abbyy_batch, 'copy_bounded', cancel_after_copy), \
                    self.assertRaises(UserCancelled):
                self.batch().run(self.jobs(count))
            self.assertEqual((self.own_files(), self.used()), ([], 0))

    def test_an_existing_name_is_not_overwritten(self):
        with patch.object(abbyy_batch, 'uuid') as names:
            names.uuid4.return_value.hex = 'taken'
            foreign = self.outgoing / 'sds-taken.pdf'
            foreign.write_bytes(b'foreign')
            with self.assertRaisesRegex(ConfigurationError, 'name collision'):
                self.batch().run(self.jobs())
        self.assertEqual(self.used(), 0)

    def test_empty_growing_and_oversized_outputs(self):
        contents = iter([b'', portable_pdf()[:50], portable_pdf()])

        def grow(files):
            for path in files:
                content = next(contents, None)
                if content is not None:
                    (self.outgoing / path.name).write_bytes(content)
        errors, jobs = self.run_with(grow)
        self.assertEqual((errors, jobs[0]['output'].read_bytes()), ([None], portable_pdf()))
        jobs[0]['output'].unlink()
        self.config = replace(self.config, ocr_max_mb=1)
        errors, _ = self.run_with(lambda files: [(self.outgoing / path.name).write_bytes(b'x' * (1024 ** 2 + 1)) for path in files])
        self.assertIn('exceeds the size limit', str(errors[0]))

    def test_a_changed_input_is_not_taken_over(self):
        errors, jobs = self.run_with(lambda files: files[0].write_bytes(b'changed'), count=2)
        self.assertIn('was changed', str(errors[0]) + str(errors[1]))
        self.assertFalse(jobs[0]['output'].exists() and jobs[1]['output'].exists())

    def test_unreadable_and_foreign_logs_count_nothing(self):
        def write(files):
            for number, content in enumerate((b'', b'\xff\xfex', b'x' * (1024 ** 2 + 1), b'Verarbeitete Seiten: 7.')):
                (self.outgoing / f'Hot Folder Log_{number}.txt').write_bytes(content)
            for path in files:
                (self.outgoing / path.name).write_bytes(portable_pdf())
        errors, _ = self.run_with(write)
        self.assertEqual((errors, self.used()), ([None], 1))
        self.assertEqual(len(list(self.outgoing.glob('Hot Folder Log*'))), 4)

    def test_cancelling_after_the_handoff_withdraws_the_files(self):
        def cancel(files):
            self.event.set()
        errors, jobs = self.run_with(cancel, count=2)
        self.assertEqual([type(error) for error in errors], [UserCancelled] * 2)
        self.assertFalse(jobs[0]['output'].exists())
        self.assertEqual(self.used(), 2)

    def test_a_failed_record_of_the_values_does_not_fail_the_job(self):
        def collect(files):
            for path in files:
                (self.outgoing / path.name).write_bytes(portable_pdf())
        with patch('document_search.ocr.abbyy_value_evidence.Evidence.confirm', side_effect=OSError):
            self.assertEqual(self.run_with(collect)[0], [None])


if __name__ == '__main__':
    unittest.main()
