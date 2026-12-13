"""Preview text and layout contracts in German, pseudo-language and English."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from document_search import i18n
from document_search.testlauf_preview_texts import german_reference, measured_preview, preview_texts


class PreviewTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_preview_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            actual = preview_texts()
        expected = german_reference()
        self.assertEqual(actual.keys(), expected.keys())
        for state in expected:
            with self.subTest(state=state):
                self.assertEqual(actual[state], expected[state])

    def test_pseudo_preview_texts_come_from_catalog_and_fit(self):
        with i18n.using_language(self.app, "pseudo"):
            result = measured_preview()
        self.assertEqual(result["texte_ohne_klammern"], {})
        self.assertEqual(result["text_geometrie"], {})
        self.assertEqual(result["ausserhalb"], [])
        self.assertGreater(result["ausserhalb_in_bildlaufbereichen"], 0)

    def test_preview_source_texts_are_english(self):
        with i18n.using_language(self.app, None):
            states = preview_texts()
        texts = {text for state in states.values() for text in state.values()}
        self.assertIn("Preview", texts)
        self.assertIn("File information", texts)
        self.assertIn("Show file information", texts)
        self.assertEqual({text for text in texts if any(c in "äöüÄÖÜß„" for c in text)}, set())


if __name__ == "__main__":
    unittest.main()
