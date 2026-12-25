"""Rules of the PDF check: saved results, documents it cannot inspect, and the comparison with the page image."""
from dataclasses import replace
import io
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject,
                           TextStringObject)

from document_search.config.settings import Config
from document_search.errors import ConfigurationError, UserCancelled
from document_search.ocr import discovery, engine
from document_search.pdf_audit import analyzer, comparison
from document_search.pdf_audit.analyzer import PdfResult, analyze, has_image
from document_search.pdf_audit.cache import signature
from document_search.self_test import portable_pdf


def name(value):
    return NameObject('/' + value)


def dictionary(**values):
    return DictionaryObject({name(key): value for key, value in values.items()})


class SavedResultTests(unittest.TestCase):
    def setUp(self):
        self.saved = PdfResult('file.pdf', 'text', 3, no_text=(1,), text_page=2).to_dict()

    def test_a_saved_result_is_read_back(self):
        self.assertEqual(PdfResult.from_dict(self.saved).to_dict(), self.saved)

    def test_unknown_and_impossible_values_are_refused(self):
        for changes, message in (
                ({'other': 1}, 'Invalid PDF result'),
                ({'status': 'other'}, 'Invalid PDF status'), ({'pages': -1}, 'Invalid PDF status'),
                ({'pages': True}, 'Invalid PDF status'), ({'pages': analyzer.MAX_PAGES + 1}, 'Invalid PDF status'),
                ({'no_text': (4,)}, 'Invalid PDF pages'), ({'mismatch': (0,)}, 'Invalid PDF pages'),
                ({'sparse': '1'}, 'Invalid PDF pages'), ({'image_text': (True,)}, 'Invalid PDF pages'),
                ({'path': 1}, 'Invalid PDF metadata'), ({'reason': 'x' * 513}, 'Invalid PDF metadata'),
                ({'identity': 'x' * 161}, 'Invalid PDF metadata'), ({'comparison_note': 'x' * 513}, 'Invalid PDF metadata'),
                ({'text_page': 4}, 'Invalid PDF metadata'), ({'suspicious_page': -1}, 'Invalid PDF metadata'),
                ({'protection': 'other'}, 'Invalid PDF protection'), ({'unsupported': 'other'}, 'Invalid PDF protection'),
                ({'signed': 1}, 'Invalid PDF protection'), ({'compared': None}, 'Invalid PDF protection')):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                PdfResult.from_dict(self.saved | changes)
        with self.assertRaisesRegex(ValueError, 'Invalid PDF result'):
            PdfResult.from_dict([])


class DocumentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'document.pdf'

    def write(self, **root):
        writer = PdfWriter(clone_from=io.BytesIO(portable_pdf()))
        for key, value in root.items():
            writer.root_object[name(key)] = value
        writer.write(self.path)

    def test_documents_that_cannot_be_inspected(self):
        fields = ArrayObject()
        for root, reason in (({'AcroForm': dictionary(Fields=fields, XFA=TextStringObject('form'))}, 'xfa'),
                             ({'Collection': dictionary()}, 'collection')):
            self.write(**root)
            result = analyze(self.path)
            self.assertEqual((result.status, result.reason, result.unsupported), ('uncheckable', reason, reason))
        self.path.write_bytes(b'text')
        self.assertEqual(analyze(self.path).reason, 'invalid')
        self.path.write_bytes(b'%PDF-damaged')
        self.assertEqual((analyze(self.path).reason, analyze(self.path).protection), ('damaged', 'unknown'))
        self.assertEqual(analyze(self.path.with_name('missing.pdf')).reason, 'damaged')

    def test_limits_of_size_pages_and_text(self):
        self.write()
        with patch.object(analyzer, 'MAX_BYTES', 10):
            self.assertEqual(analyze(self.path).reason, 'too_large')
        with patch.object(analyzer, 'MAX_PAGES', 0):
            self.assertEqual(analyze(self.path).reason, 'pages')
        with patch('pypdf.PageObject.extract_text', return_value='x' * 1000001):
            self.assertEqual(analyze(self.path).reason, 'text_limit')

    def test_a_signature_is_found_below_other_fields(self):
        signature_field = dictionary(FT=name('Sig'))
        self.write(AcroForm=dictionary(Fields=ArrayObject([dictionary(Kids=ArrayObject([signature_field]))])))
        self.assertEqual((analyze(self.path).signed, analyze(self.path).protection), (True, 'signature'))
        self.write(Perms=dictionary(DocMDP=NumberObject(1)))
        self.assertTrue(analyze(self.path).signed)
        self.write(AcroForm=dictionary(Fields=ArrayObject([dictionary(FT=name('Tx'))])))
        self.assertFalse(analyze(self.path).signed)

    def test_a_protected_document(self):
        writer = PdfWriter(clone_from=io.BytesIO(portable_pdf()))
        writer.encrypt('open', 'own')
        writer.write(self.path)
        self.assertEqual((analyze(self.path).reason, analyze(self.path).encrypted), ('password', True))
        self.assertEqual(analyze(self.path, 'open').protection, 'encrypted')

    def test_images_are_found_in_nested_forms(self):
        def resources(**objects):
            return dictionary(XObject=DictionaryObject({name(key): value for key, value in objects.items()}))

        def form(inner):
            stream = DecodedStreamObject()
            stream.update(dictionary(Subtype=name('Form'), Resources=inner))
            return stream
        image = DecodedStreamObject()
        image.update(dictionary(Subtype=name('Image')))
        self.assertTrue(has_image(resources(A=form(resources(B=image)))))
        self.assertFalse(has_image(resources(A=form(resources()))))
        self.assertFalse(has_image(None))
        nested = resources(B=image)
        for _ in range(10):
            nested = resources(A=form(nested))
        self.assertFalse(has_image(nested))


class ComparisonTests(unittest.TestCase):
    """The recognition is a double that writes the words given in ``seen``."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'document.pdf'
        writer = PdfWriter()
        page = writer.add_blank_page(300, 100)
        content = DecodedStreamObject()
        content.set_data(b'BT /F1 9 Tf 10 50 Td (green yellow orange purple silver golden) Tj ET')
        font = dictionary(Type=name('Font'), Subtype=name('Type1'), BaseFont=name('Helvetica'))
        page[name('Resources')] = dictionary(Font=dictionary(F1=font))
        page[name('Contents')] = writer._add_object(content)
        page[name('UserUnit')] = FloatObject(1)
        writer.write(self.path)
        self.seen, self.languages, self.runs = 'green yellow orange purple silver golden', 'deu\neng', 0
        self.cancelled = threading.Event()
        self.config = Config(ocr_languages='deu+eng')
        self.row = replace(analyze(self.path), identity=signature(self.path.stat(), self.path), suspicious_page=1)
        for target, replacement in ((discovery, dict(find_tool=lambda *args: 'tesseract', capture=self.capture)),
                                    (engine, dict(run_process=self.recognize))):
            changed = patch.multiple(target, **replacement)
            changed.start()
            self.addCleanup(changed.stop)

    def capture(self, command, env, cancelled):
        if isinstance(self.languages, Exception):
            raise self.languages
        return self.languages

    def recognize(self, command, *args, **options):
        self.runs += 1
        if isinstance(self.seen, Exception):
            raise self.seen
        Path(command[2]).with_suffix('.txt').write_text(self.seen, encoding='utf-8')

    def compare(self, *rows, **options):
        results, self.changes, self.steps = list(rows or (self.row,)), [], []
        comparison.compare_results(results, self.config, self.cancelled, lambda index, row: self.changes.append(index),
                                   lambda *step: self.steps.append(step), **options)
        return results[0]

    def test_the_same_words_confirm_the_text_layer(self):
        result = self.compare()
        self.assertEqual((result.compared, result.status, result.mismatch), (True, 'text', ()))
        self.assertEqual((self.changes, self.steps), ([0], [(1, 1)]))
        self.compare(result)
        self.assertEqual((self.changes, self.steps, self.runs), ([], [], 1))

    def test_other_words_are_a_mismatch(self):
        self.seen = 'seven other words stand here instead'
        result = self.compare()
        self.assertEqual((result.status, result.mismatch, result.image_text), ('mismatch', (1,), ()))
        result = self.compare(replace(self.row, unreadable=(1,), status='unreadable'))
        self.assertEqual((result.status, result.mismatch), ('unreadable', (1,)))

    def test_many_more_words_in_the_image_are_a_hint(self):
        self.seen += ' window garden summer winter spring autumn'
        result = self.compare()
        self.assertEqual((result.status, result.image_text), ('text', (1,)))

    def test_too_few_words_prove_nothing(self):
        self.seen = 'one word'
        self.assertEqual(self.compare().status, 'text')

    def test_missing_tools_leave_a_note(self):
        self.languages = 'eng'
        self.assertEqual(self.compare().comparison_note, 'languages_missing')
        self.languages = ValueError()
        self.assertEqual(self.compare().comparison_note, 'tesseract_missing')
        with patch.object(discovery, 'find_tool', return_value=None):
            self.assertEqual(self.compare().comparison_note, 'tesseract_missing')
        self.assertEqual(self.runs, 0)

    def test_a_failed_recognition_leaves_a_note(self):
        for error in (ConfigurationError('failed'), OSError(), ValueError()):
            self.seen = error
            result = self.compare()
            self.assertEqual((result.comparison_note, result.compared), ('incomplete', False))

    def test_a_changed_file_is_left_alone(self):
        self.path.write_bytes(self.path.read_bytes() + b'\n')
        self.assertEqual(self.compare(), self.row)
        self.assertEqual((self.changes, self.runs), ([], 0))

    def test_a_file_changed_during_the_recognition_is_left_alone(self):
        def recognize(command, *args, **options):
            self.recognize(command)
            self.path.write_bytes(self.path.read_bytes() + b'\n')
        with patch.object(engine, 'run_process', recognize):
            self.assertEqual(self.compare(), self.row)
        self.assertEqual(self.changes, [])

    def test_only_suspicious_pages_are_compared_unless_thorough(self):
        row = replace(self.row, suspicious_page=0, text_page=1)
        self.assertFalse(self.compare(row).compared)
        self.assertTrue(self.compare(row, thorough=True).compared)
        self.assertFalse(self.compare(replace(row, status='uncheckable'), thorough=True).compared)

    def test_cancelling_ends_the_comparison(self):
        self.cancelled.set()
        with self.assertRaises(UserCancelled):
            self.compare()
        self.cancelled.clear()
        self.seen = UserCancelled()
        with self.assertRaises(UserCancelled):
            self.compare()


if __name__ == '__main__':
    unittest.main()
