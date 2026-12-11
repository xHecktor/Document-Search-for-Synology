"""Regression against anonymized measured tasks/logs, never native ABBYY or NAS."""
from pathlib import Path
import hashlib
import threading
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from document_search.ocr import abbyy_tasks as tasks
from document_search.ocr.abbyy_batch import decode_log, log_errors, log_pages
from document_search.ocr.entry import confirmation
from document_search.config.settings import Config
from document_search.pdf_audit.analyzer import PdfResult
from document_search.self_test import portable_pdf
from tests import test_abbyy_hotfolder_0350 as fixture


FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'abbyy'
SAVE = 'engineTask/saveStepsCollection/step'
PDF = SAVE + '/exportOptions/pdfOptions'
UNKNOWN_NOTICE = ('Bildkompression dieser ABBYY-Aufgabe nicht erkannt; die Seitenbilder '
                  'können verlustbehaftet neu komprimiert werden.')


def at(root, path):
    return root.find('/'.join('{*}' + part for part in path.split('/')))


class MeasuredFixtureTests(unittest.TestCase):
    setUp = fixture.AbbyyTests.setUp
    jobs = fixture.AbbyyTests.jobs
    batch = fixture.AbbyyTests.batch

    def root_xml(self):
        return ET.fromstring((FIXTURES / 'SDS-Test.hft').read_bytes())

    def read_copy(self, root):
        copy = self.root / 'measured-copy.xml'
        copy.write_bytes(ET.tostring(root, encoding='utf-16'))
        return tasks.read_task(copy)

    def test_measured_tasks_have_only_the_expected_content_problem(self):
        before = {p: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                  for p in FIXTURES.iterdir()}
        for name, problems in (
                ('SDS-Test.hft', ()),
                ('Universal_Search.hft', ())):
            with self.subTest(name=name):
                path = FIXTURES / name
                self.assertTrue(path.is_absolute())
                task = tasks.read_task(path)
                self.assertTrue(task.valid)
                self.assertEqual(task.problems, problems)
                self.assertEqual(task.compression, 'MRC an, JPEG 45')
                if name=='Universal_Search.hft':self.assertTrue(task.warnings)
                # Windows fixture paths are inspected as metadata only here.
                with patch.object(tasks, 'safe_path', side_effect=Path), patch.object(tasks, 'writable') as writable:
                    checked = tasks.check_task(task, threading.Event(), is_running=lambda event: True)
                self.assertEqual(checked.problems, problems)
                self.assertEqual(writable.call_count, 2)
        self.assertEqual(before, {p: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                                  for p in before})

    def test_only_save_step_export_mode_controls_readiness(self):
        for path, problems in ((PDF, ('PDF-Textebene: Nur Text. In der Aufgabe: Text unter dem Seitenbild.',)),
                               ('engineTask/openBatch/batchOptions/export/pdfOptions', ())):
            with self.subTest(path=path):
                root = self.root_xml()
                at(root, path).set('exportMode', 'BPEM_TextOnly')
                task = self.read_copy(root)
                self.assertTrue(task.valid)
                self.assertEqual(task.problems, problems)
                self.assertEqual(task.compression, 'MRC an, JPEG 45')

    def test_other_format_and_batch_compression_cannot_override_pdf_save_options(self):
        root = self.root_xml()
        for path in ('engineTask/openBatch/batchOptions/export/pdfOptions', SAVE + '/exportOptions/rtfOptions'):
            at(root, path).set('options', '')
            at(root, path + '/pictureOptions').set('jpegQuality', '99')
        task = self.read_copy(root)
        self.assertTrue(task.ready)
        self.assertEqual(task.compression, 'MRC an, JPEG 45')

    def test_confirmation_digest_binds_every_checked_setting(self):
        baseline = self.read_copy(self.root_xml()).digest
        fields = [('', 'name'), ('', 'startType'), ('engineTask', 'fileSplitMode'),
                  ('engineTask/addImages', 'folderType'), ('engineTask/addImages', 'folderPath'),
                  ('engineTask/addImages', 'processSubfolders'),
                  (SAVE, 'exportFormat'), (SAVE, 'exportOptionsModification'),
                  (SAVE, 'exportName'), (SAVE, 'savePath'), (PDF, 'exportMode'),
                  (PDF, 'options'), (PDF + '/pictureOptions', 'jpegQuality'),
                  ('engineTask/postProcessing', 'postProcessAction')]
        for path, key in fields:
            with self.subTest(path=path, key=key):
                root = self.root_xml()
                (at(root, path) if path else root).set(key, 'changed')
                changed = self.read_copy(root)
                self.assertTrue(changed.valid)
                self.assertNotEqual(changed.digest, baseline)
        root = self.root_xml()
        root.set('status', 'ended')
        root.set('lastRunStartTime', 'synthetic')
        at(root, 'engineTask/openBatch/batchOptions/export/pdfOptions').set('exportMode', 'BPEM_TextOnly')
        self.assertEqual(self.read_copy(root).digest, baseline)

    def test_missing_unknown_or_ambiguous_compression_stays_unknown(self):
        for path, key, value in ((PDF, 'options', None), (PDF, 'options', 'unknown'),
                                 (PDF + '/pictureOptions', 'jpegQuality', None),
                                 (PDF + '/pictureOptions', 'jpegQuality', 'unknown'),
                                 (PDF + '/pictureOptions', 'jpegQuality', '101')):
            with self.subTest(key=key, value=value):
                root = self.root_xml()
                node = at(root, path)
                if value is None:node.attrib.pop(key)
                else:node.set(key, value)
                self.assertEqual(self.read_copy(root).compression, 'unbekannt')
        root = self.root_xml()
        parent = at(root, SAVE + '/exportOptions')
        parent.append(ET.fromstring(ET.tostring(at(root, PDF))))
        task = self.read_copy(root)
        self.assertEqual(task.compression, 'unbekannt')
        self.assertTrue(any('PDF-Textebene fehlt' in problem for problem in task.problems))

    def test_comma_flags_determine_mrc_only_in_the_pdf_save_step(self):
        for flags, expected in (('', False), ('PDFEOA_KeepPictures', False),
                                 ('PDFEOA_KeepPictures, PDFEOA_UseMRC', True),
                                 ('PDFEOA_UseMRCish', False), ('PDFEOA_UseMRC|PDFEOA_KeepPictures', None)):
            with self.subTest(flags=flags):
                root = self.root_xml()
                at(root, PDF).set('options', flags)
                self.assertIs(self.read_copy(root).mrc, expected)

    def test_measured_success_and_error_logs_parse_without_summary_false_positive(self):
        success = decode_log((FIXTURES / 'Hot Folder Log.txt').read_bytes())
        error = decode_log((FIXTURES / 'Hot Folder Log_29.10.2026_10-40-11.txt').read_bytes())
        self.assertEqual(log_errors(success), ())
        self.assertEqual(log_pages(success), 1)
        causes = log_errors(error)
        self.assertEqual(len(causes), 1)
        self.assertTrue(causes[0].startswith('Fehler: Das Bilddateiformat wurde nicht erkannt:'))
        self.assertNotIn('29.10.2026', causes[0])
        self.assertEqual(log_pages(error), 2)

    def test_log_bom_and_fallback_encodings_preserve_measured_text(self):
        for name in ('Hot Folder Log.txt', 'Hot Folder Log_29.10.2026_10-40-11.txt'):
            raw = (FIXTURES / name).read_bytes()
            self.assertTrue(raw.startswith(b'\xff\xfe'))
            text = raw.decode('utf-16')
            self.assertIn('\r\n', text)
            for encoding in ('utf-16', 'utf-8', 'utf-8-sig', 'cp1252'):
                with self.subTest(name=name, encoding=encoding):
                    self.assertEqual(decode_log(text.encode(encoding)), text)

    def test_error_recognition_with_and_without_timestamp_excludes_warnings(self):
        for prefix in ('', '  ', '29.10.2026, 10:40:01    ', ' 1.2.2026, 1:02:03\t'):
            for level in ('Fehler', 'Error'):
                with self.subTest(prefix=prefix, level=level):
                    self.assertEqual(log_errors(prefix + level + ': synthetic'), (level + ': synthetic',))
            self.assertEqual(log_errors(prefix + 'Warnung: synthetic'), ())
        self.assertEqual(log_errors('Fehler/Warnungen: 0 / 1.\nErrorless: synthetic'), ())

    def test_measured_error_log_fails_immediately_with_the_attributed_cause(self):
        text = decode_log((FIXTURES / 'Hot Folder Log_29.10.2026_10-40-11.txt').read_bytes())
        fixture_path = r'C:\SDS-ABBYY-Test\Eingang\kaputt.pdf'
        def publish():
            paths = list(self.incoming.glob('sds-*.pdf'))
            if self.clock == 1 and paths:
                log = text.replace(fixture_path, str(paths[0]))
                (self.outgoing / 'Hot Folder Log_measured.txt').write_bytes(log.encode('utf-16'))
        jobs = self.jobs()
        result = self.batch(hook=publish).run(jobs)
        cause = str(result[jobs[0]['key']])
        self.assertTrue(cause.startswith('Fehler: Das Bilddateiformat wurde nicht erkannt:'))
        self.assertNotIn('29.10.2026', cause)
        self.assertLess(self.clock, 10)
        self.assertFalse(Path(jobs[0]['output']).exists())
        self.assertFalse(list(self.incoming.glob('sds-*.pdf')))

    def test_timestamped_foreign_error_blocks_summary_only_log_attribution(self):
        text = decode_log((FIXTURES / 'Hot Folder Log_29.10.2026_10-40-11.txt').read_bytes())
        log = self.outgoing / 'Hot Folder Log_measured.txt'
        def publish():
            paths = list(self.incoming.glob('sds-*.pdf'))
            if self.clock == 1 and paths:
                (self.outgoing / paths[0].name).write_bytes(portable_pdf())
                log.write_bytes(text.encode('utf-16'))
        jobs = self.jobs()
        self.assertIsNone(self.batch(hook=publish).run(jobs)[jobs[0]['key']])
        self.assertEqual(self.usage.total(), 1)  # Keep reservation, do not adopt foreign count 2.
        self.assertTrue(log.exists())
        self.assertTrue(any('nicht eindeutig bestätigt' in stage for stage in self.stages))

    def test_unknown_compression_warns_only_for_abbyy_original_replacement(self):
        rows = (PdfResult('/synthetic/scan.pdf', 'none', pages=1),)
        args = dict(engine='ABBYY', language='Deutsch', mode='missing', mode_label='Fehlender Text',
                    replace_source=True, compression_unknown=True)
        for engine, replace_source, expected in (('abbyy', True, True), ('abbyy', False, False),
                                                  ('tesseract', True, False)):
            with self.subTest(engine=engine, replace_source=replace_source):
                text = confirmation(rows, Config(ocr_engine=engine), **dict(args, replace_source=replace_source))
                self.assertEqual(UNKNOWN_NOTICE in text, expected)

