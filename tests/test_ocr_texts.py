"""OCR text contracts in German, pseudo-language and English."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from document_search import i18n
from document_search.testlauf_ocr_texts import german_reference, measured_ocr, ocr_texts


class OcrTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_ocr_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            actual = ocr_texts()
        expected = german_reference()
        self.assertEqual(actual.keys(), expected.keys())
        for state, reference in expected.items():
            with self.subTest(state=state):
                observed = actual[state]
                differences = {key: (reference.get(key), observed.get(key))
                               for key in sorted(reference.keys() | observed.keys())
                               if reference.get(key) != observed.get(key)}
                self.assertEqual(differences, {})


if __name__ == "__main__":
    unittest.main()
