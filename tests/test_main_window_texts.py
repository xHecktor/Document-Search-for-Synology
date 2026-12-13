"""Main-window text and layout contracts."""

import os
import re
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from document_search import i18n
from document_search.testlauf_main_window_texts import german_reference, main_window_texts, measured_main_window, _FILTER_CHIP_TEXTS


class MainWindowTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_main_window_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            actual = main_window_texts()
        expected = german_reference()
        self.assertEqual(actual.keys(), expected.keys())
        for state, reference in expected.items():
            with self.subTest(state=state):
                observed = actual[state]
                differences = {key: (reference.get(key), observed.get(key))
                               for key in sorted(reference.keys() | observed.keys())
                               if reference.get(key) != observed.get(key)}
                self.assertEqual(differences, {})

    def test_pseudo_main_window_texts_come_from_catalog_and_fit(self):
        with i18n.using_language(self.app, "pseudo"):
            result = measured_main_window()
        self.assertEqual(result["texte_ohne_klammern"], {})
        self.assertEqual(result["text_geometrie"], {})
        self.assertEqual(result["ausserhalb"], [])

    def test_main_window_source_texts_are_english(self):
        with i18n.using_language(self.app, None):
            states = main_window_texts()
        values = {text for state in states.values() for text in state.values()}
        self.assertIn("Search results", values)
        self.assertIn("Sign-in required", values)
        self.assertIn("Search canceled", values)
        self.assertEqual({text for text in values - _FILTER_CHIP_TEXTS if re.search("[äöüÄÖÜß„]", text)}, set())


if __name__ == "__main__":
    unittest.main()
