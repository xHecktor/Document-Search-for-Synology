"""Auftrag 44, Nacharbeit Runde 4: Springen zu einem Wort im Begriffe-Fenster ohne Hänger; ``haenger_ms``."""
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

WORDS = 100000


class JumpTests(unittest.TestCase):
    """Punkt 1: ``show_word`` zu einem Wort in den letzten 10 % von 100.000 Wörtern."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, folder):
        from document_search.search.related_terms import TermsStore, Thesaurus
        from document_search.ui.terms_dialog import TermsDialog

        dictionary = Thesaurus(Path(folder) / 'dict.txt')
        dictionary.lookup = {f'wort{index:06}': ['Begriff', 'Quittung'] for index in range(WORDS)}
        dialog = TermsDialog(TermsStore(Path(folder) / 'terms.json'), dictionary)
        self.addCleanup(dialog.close)
        dialog.resize(900, 700)
        dialog.show()
        QTest.qWait(50)
        return dialog

    def test_jump_to_a_word_in_the_last_tenth_is_fast(self):
        from document_search.ui.terms_dialog import DictionaryModel

        with tempfile.TemporaryDirectory() as folder:
            dialog = self.dialog(folder)
            for word in ('wort095000', 'wort099990'):
                with mock.patch.object(DictionaryModel, 'rowCount', autospec=True,
                                       side_effect=DictionaryModel.rowCount) as counted:
                    started = time.perf_counter()
                    dialog.show_word(word)
                    QApplication.processEvents()
                    elapsed = (time.perf_counter() - started) * 1000
                self.assertEqual(dialog.list.currentIndex().data(Qt.ItemDataRole.UserRole), word)
                self.assertEqual(dialog.current_word, word)
                # Vorher fragte die Liste beim Auslegen je Zeile mehrmals ``rowCount`` (381.074 Aufrufe, 350 ms).
                self.assertLess(counted.call_count, 1000, word)
                self.assertLess(elapsed, 200, word)

    def test_rows_and_painting_go_through_the_proxy(self):
        with tempfile.TemporaryDirectory() as folder:
            dialog = self.dialog(folder)
            self.assertIs(dialog.list.model(), dialog.rows_view)
            dialog.show_word('wort099000')
            row = dialog.list.currentIndex().row()
            self.assertEqual(dialog.model.rows[row], 'wort099000')
            self.assertTrue(dialog.list.visualRect(dialog.list.currentIndex()).intersects(dialog.list.viewport().rect()))
            self.assertFalse(dialog.list.grab().isNull())


class StallValueTests(unittest.TestCase):
    """Testlauf ``b_begriffe_echt``: ``haenger_ms`` und ``haenger_hoechstens_ms``."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_stall_meter_reports_the_longest_gap_without_pauses(self):
        from document_search.testlauf_44_b import _Stalls

        with _Stalls() as stalls:
            QTest.qWait(30)
            with stalls.pause():
                time.sleep(.3)
            QTest.qWait(30)
        self.assertLess(stalls.value(), 250)
        with _Stalls() as stalls:
            QTest.qWait(20)
            time.sleep(.15)
            QTest.qWait(20)
        self.assertGreaterEqual(stalls.value(), 150)

    def test_parameter_is_validated(self):
        from document_search.testlauf import validate_plan

        plan = validate_plan([{'aktion': 'b_begriffe_echt', 'wort': 'Rechnung', 'haenger_hoechstens_ms': 1000}])
        self.assertEqual(plan['schritte'][0]['haenger_hoechstens_ms'], 1000)
        for wrong in (0, 1.5, '1000'):
            with self.assertRaises(Exception):
                validate_plan([{'aktion': 'b_begriffe_echt', 'haenger_hoechstens_ms': wrong}])

    def test_real_step_reports_and_checks_the_stall(self):
        from document_search.testlauf_44_b import SyntheticDictionary, run_step
        from tests.test_nachtrag_42_n import window_runner

        with tempfile.TemporaryDirectory() as folder:
            window = window_runner(self).window
            runtime = window.search_flow_part.runtime
            saved = runtime.dictionary
            self.addCleanup(setattr, runtime, 'dictionary', saved)
            dictionary = SyntheticDictionary(Path(folder) / 'synthetisch')
            dictionary.wikdict.needs_reimport = lambda code: False  # gestellte Paare, nichts neu einzulesen
            runtime.dictionary = dictionary
            runner = SimpleNamespace(window=window, directory=Path(folder))
            values = run_step(runner, 'b_begriffe_echt', {'wort': 'Spülmaschine'})['begriffe_echt']
            self.assertIsInstance(values['haenger_ms'], float)
            self.assertLess(values['haenger_ms'], 1000)
            self.assertEqual(values['haenger_hoechstens_ms'], 1000)
            with self.assertRaisesRegex(AssertionError, 'Hänger .* über 1 ms'):
                run_step(runner, 'b_begriffe_echt', {'wort': 'Spülmaschine', 'haenger_hoechstens_ms': 1})


if __name__ == '__main__':
    unittest.main()
