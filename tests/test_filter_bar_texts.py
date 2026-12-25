"""Filter-bar text and layout contracts in German, pseudo-language and English."""

import os
import re
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from document_search import i18n
from document_search.testlauf_filter_bar_texts import (
    filter_bar_texts, foreign_texts, german_reference, measured_filter_bar,
)


class FilterBarTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_filter_bar_texts_are_unchanged(self):
        seen = []
        timer = QTimer()
        timer.setInterval(5)
        timer.timeout.connect(lambda: seen.append(QApplication.activeModalWidget()))
        timer.start()
        try:
            with i18n.using_language(self.app, "de"):
                actual = filter_bar_texts()
        finally:
            timer.stop()
        # The test run step registers no window: the snapshot must not open a modal one.
        self.assertEqual([widget for widget in seen if widget is not None], [])
        expected = german_reference()
        self.assertEqual(actual.keys(), expected.keys())
        for state, reference in expected.items():
            with self.subTest(state=state):
                observed = actual[state]
                differences = {key: (reference.get(key), observed.get(key))
                               for key in sorted(reference.keys() | observed.keys())
                               if reference.get(key) != observed.get(key)}
                self.assertEqual(differences, {})

    def test_pseudo_filter_bar_texts_come_from_catalog_and_fit(self):
        with i18n.using_language(self.app, "pseudo"):
            result = measured_filter_bar()
        self.assertEqual(result["texte_ohne_klammern"], {})
        clipped = result["abgeschnitten_ohne_tooltip"]
        # The geometry of the first entries tells a platform font problem from a text problem.
        self.assertEqual(clipped, [], {key: result["text_geometrie"].get(key) for key in clipped[:4]})
        self.assertEqual(result["text_geometrie"], {})
        self.assertEqual(result["ausserhalb"], [])

    def test_filter_bar_source_texts_are_english(self):
        with i18n.using_language(self.app, None):
            states = filter_bar_texts()
            foreign = foreign_texts()
        values = {text for state in states.values() for text in state.values()}
        for text in ("Result filters", "+ Search filter", "Show more filters ([n] hidden)", "2 marked:",
                     "Join as OR group (2 marked)", "File type: Spreadsheets, PDF", "Reset (4)",
                     "1 result(s) from the recycle bin hidden", "No filter found", "21 of 22"):
            self.assertIn(text, values)
        german = set()
        for text in values:
            for fragment in foreign:
                text = text.replace(fragment, "")
            if re.search("[äöüÄÖÜß„‚]", text):
                german.add(text)
        self.assertEqual(german, set())

    def test_window_step_compares_and_checks_the_filter_bar(self):
        from document_search.testlauf_44_43_a import window_step
        from document_search.testlauf_steps import ExtendedSteps

        runner = SimpleNamespace(surface_dialogs=set(), extra={}, active=None, dialog_inspector=False,
                                 dialog_error=None, window=None)
        watcher = QTimer()
        watcher.setInterval(5)
        watcher.timeout.connect(lambda: ExtendedSteps.handle_dialog(runner))
        watcher.start()
        try:
            for action in ("textvergleich", "sprachpruefung"):
                with self.subTest(action=action):
                    window_step(runner, {"aktion": action, "fenster": "filterleiste"})
                    self.assertIsNone(runner.dialog_error)
                    self.assertEqual(runner.surface_dialogs, set())
        finally:
            watcher.stop()
        self.assertTrue(runner.extra["unveraendert"])
        self.assertEqual(runner.extra["texte_ohne_klammern"], {})


if __name__ == "__main__":
    unittest.main()
