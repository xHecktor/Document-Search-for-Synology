"""Windows check of 0.42.0: glyph names as unreadable text, history by mouse click."""
import io
import os
import tempfile
import unittest
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from document_search.pdf_audit.analyzer import analyze
from document_search.pdf_audit.comparison import custom_encoding
from document_search.pdf_audit.readability import MIN_TEXT_CHARACTERS, UNREADABLE_FRACTION, unusable_fraction


def glyph_name_pdf(lines):
    """Page as from mPDF/FPDI: text in a form object, font with glyph names “/Gnn” instead of a character mapping, no
    ``/ToUnicode``."""
    writer = PdfWriter()
    page = writer.add_blank_page(595, 842)
    differences = ArrayObject([NumberObject(32)] + [NameObject(f'/G{code}') for code in range(32, 127)])
    font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'),
                             NameObject('/BaseFont'): NameObject('/Helvetica'),
                             NameObject('/Encoding'): DictionaryObject({NameObject('/Type'): NameObject('/Encoding'),
                                                                        NameObject('/Differences'): differences})})
    body = 'BT /F0 11 Tf 60 780 Td 14 TL ' + ' '.join('(%s) Tj T*' % line for line in lines) + ' ET'
    form = DecodedStreamObject()
    form.set_data(body.encode('latin-1'))
    form.update({NameObject('/Type'): NameObject('/XObject'), NameObject('/Subtype'): NameObject('/Form'),
                 NameObject('/BBox'): ArrayObject([NumberObject(0), NumberObject(0), NumberObject(595), NumberObject(842)]),
                 NameObject('/Resources'): DictionaryObject({NameObject('/Font'): DictionaryObject(
                     {NameObject('/F0'): writer._add_object(font)})})})
    content = DecodedStreamObject()
    content.set_data(b'q /TPL1 Do Q')
    page[NameObject('/Resources')] = DictionaryObject({NameObject('/XObject'): DictionaryObject(
        {NameObject('/TPL1'): writer._add_object(form)})})
    page[NameObject('/Contents')] = writer._add_object(content)
    data = io.BytesIO()
    writer.write(data)
    return data.getvalue()


LINES = ['Montage- und Gebrauchsanweisung', 'Bei gleichzeitigem Betrieb von Dunstabzugshaube'] * 4


def is_unreadable(text):
    """The rule of the PDF check for a page."""
    count, fraction = unusable_fraction(text)
    return count >= MIN_TEXT_CHARACTERS and fraction > UNREADABLE_FRACTION


class GlyphNameTests(unittest.TestCase):
    def test_placeholders_count_as_unusable(self):
        self.assertTrue(is_unreadable('/G77/G111/G110/G116/G97/G103/G101/G45/G32/G117/G110/G100'))
        self.assertTrue(is_unreadable('(cid:77)(cid:111)(cid:110)(cid:116)(cid:97)(cid:103)'))
        self.assertFalse(is_unreadable('Ablage unter /A1 und /B2 im Ordner Rechnungen 2024 Heizung Wartung'))
        self.assertEqual(unusable_fraction('Ganz normaler Text ohne Besonderheiten'), (0, 0.0))

    def test_form_xobject_font_without_tounicode_is_custom_encoding(self):
        page = PdfReader(io.BytesIO(glyph_name_pdf(LINES))).pages[0]
        self.assertTrue(custom_encoding(page.get('/Resources')))

    def test_glyph_name_pdf_is_unreadable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'glyphnamen.pdf'
            path.write_bytes(glyph_name_pdf(LINES))
            result = analyze(path)
        self.assertEqual(result.status, 'unreadable')
        self.assertEqual(result.unreadable, (1,))


class WorkerTests(unittest.TestCase):
    def test_recommendation_from_cores_and_installed_memory(self):
        from document_search.ocr.capacity import recommended, physical_cores, total_memory_mb
        gb = 1024
        self.assertEqual([recommended(cores, 64 * gb) for cores in (1, 2, 4, 8, 16, 32)], [1, 1, 3, 7, 8, 8])
        self.assertEqual(recommended(16, 8 * gb), 5)
        self.assertEqual(recommended(16, 4 * gb), 1)
        self.assertEqual(recommended(6, 0), 5)
        self.assertGreaterEqual(physical_cores(), 1)
        self.assertGreater(total_memory_mb(), 0)

    def test_setting_wins_and_memory_brake_only_reduces(self):
        from dataclasses import replace
        from document_search.config.settings import Config
        from document_search.ocr.capacity import chosen, for_run
        from unittest.mock import patch
        config = Config()
        with patch('document_search.ocr.capacity.specs', return_value=(8, 32 * 1024)):
            self.assertEqual(chosen(config), 7)
            self.assertEqual(chosen(replace(config, ocr_parallel=3)), 3)
            self.assertEqual(for_run(config, available_mb=20 * 1024), (7, 7))
            self.assertEqual(for_run(config, available_mb=3 * 1024), (2, 7))
            self.assertEqual(for_run(config, available_mb=100), (1, 7))
        self.assertEqual(Config.from_settings(replace(config, ocr_parallel=3).to_settings()).ocr_parallel, 3)

    def test_specs_are_detected_once_and_stored(self):
        from unittest.mock import patch
        from document_search.ocr import capacity
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'ocr-pc.json'
            with patch.object(capacity, 'detect', return_value=(6, 16000)) as detect:
                self.assertEqual(capacity.specs(target=target), (6, 16000))
                capacity._SPECS.clear()
                self.assertEqual(capacity.specs(target=target), (6, 16000))
                self.assertEqual(detect.call_count, 1)
                capacity.specs(again=True, target=target)
                self.assertEqual(detect.call_count, 2)
            capacity._SPECS.clear()

    def test_duration_is_measured_per_route_and_scaled_by_workers(self):
        from document_search.ocr import timing
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'ocr-times.json'
            self.assertEqual(timing.per_page('tesseract', 'overlay', target), (timing.DEFAULT_SECONDS, False))
            timing.record('tesseract', 'overlay', 14, 27.0, 7, target)
            seconds, measured = timing.per_page('tesseract', 'overlay', target)
            self.assertTrue(measured)
            self.assertAlmostEqual(seconds, 27.0 * 7 / 14)
            self.assertAlmostEqual(timing.estimate(14, 7, 'tesseract', 'overlay', target)[0], 27.0)
            self.assertAlmostEqual(timing.estimate(14, 1, 'paddleocr', 'overlay', target)[0], 27.0 * 7)
            timing.record('tesseract', 'overlay', 14, 54.0, 7, target)
            self.assertAlmostEqual(timing.per_page('tesseract', 'overlay', target)[0], 13.5 * 0.7 + 27.0 * 0.3)
        self.assertEqual(timing.duration_text(30), 'about 30 s')

    def test_second_record_with_the_same_file_time_is_read(self):
        """Windows often gives two quick saves the same modification time."""
        from document_search.ocr import timing
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'ocr-times.json'
            timing.record('tesseract', 'overlay', 14, 27.0, 7, target)
            first = target.stat().st_mtime_ns
            self.assertAlmostEqual(timing.per_page('tesseract', 'overlay', target)[0], 13.5)
            timing.record('tesseract', 'overlay', 14, 54.0, 7, target)
            os.utime(target, ns=(first, first))
            self.assertAlmostEqual(timing.per_page('tesseract', 'overlay', target)[0], 13.5 * 0.7 + 27.0 * 0.3)
        self.assertEqual(timing.duration_text(600), 'about 10 min')
        self.assertEqual(timing.duration_text(3 * 3600), 'about 3.0 h')

    def test_batch_runs_in_parallel_and_reports_first_error(self):
        import threading
        import time
        from document_search.errors import ConfigurationError
        from document_search.ocr.engine import run_batch
        active, peak, lock = [0], [0], threading.Lock()

        def runner(command, root, tesseract, cancelled, timeout, **options):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.05)
            with lock:
                active[0] -= 1
            if command == ['fehler']:
                raise ConfigurationError('kaputt')

        jobs = [dict(command=[str(index)], root=None, tesseract='', cancelled=None, timeout=5, options={})
                for index in range(3)]
        run_batch(runner, jobs)
        self.assertEqual(peak[0], 3)
        jobs[1]['command'] = ['fehler']
        with self.assertRaises(ConfigurationError):
            run_batch(runner, jobs)

    def test_worker_accepts_thread_limit_only(self):
        source = Path(__file__).resolve().parents[1] / 'document_search' / 'ocr' / 'worker.py'
        self.assertIn('"OMP_THREAD_LIMIT"', source.read_text(encoding='utf-8'))


class HistoryClickTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from tests import test_ui as fixture
        self.fixture = fixture
        fixture.UiTests.setUp(self)

    def wait(self, *args, **kwargs):
        return self.fixture.UiTests.wait(self, *args, **kwargs)

    def tearDown(self):
        self.fixture.UiTests.tearDown(self)

    def test_mouse_click_loads_history_entry(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from document_search.search.nas_query import NasQuery
        from document_search.search.result_filters import ResultFilters
        window = self.window
        for text in ('Erste synthetische Suche', 'Zweite synthetische Suche'):
            window.search_history.add_query(NasQuery(text=text), ResultFilters(), include_drive_shared=False)
        window.search_input.clear()
        window.show()
        self.app.processEvents()
        QTest.keyClick(window.search_input, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
        self.app.processEvents()
        popup = window.completer.popup()
        rect = popup.visualRect(window.completer.completionModel().index(1, 0))
        QTest.mouseMove(popup.viewport(), rect.center())
        self.app.processEvents()
        self.assertEqual(window.search_input.text(), '')
        QTest.mouseClick(popup.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rect.center())
        QTest.qWait(100)
        self.assertEqual(window.search_input.text(), 'Erste synthetische Suche')
        self.assertFalse(popup.isVisible())


if __name__ == '__main__':
    unittest.main()
