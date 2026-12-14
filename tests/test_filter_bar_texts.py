"""Filter-bar text and layout contracts."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from document_search import i18n
from document_search.testlauf_filter_bar_texts import filter_bar_texts, german_reference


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
        # The Testlauf step registers no window: the snapshot must not open a modal one.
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


if __name__ == "__main__":
    unittest.main()
