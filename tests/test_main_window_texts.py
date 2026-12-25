"""Main-window text and layout contracts."""

import os
import re
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QMenu, QWidget

from document_search import diagnostics, i18n
from document_search.ui import workers
from document_search.testlauf_main_window_texts import (
    german_reference, main_window_texts, measured_main_window,
)
from tests.text_snapshot import widget_texts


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

    def test_snapshot_writes_no_failure_events(self):
        """The synthetic search error must not count as a surface error in a test run step."""
        real = diagnostics.failure, workers.failure
        events = []
        recent = len(diagnostics.RECENT_ERRORS)
        diagnostics.add_listener(events.append)
        try:
            with i18n.using_language(self.app, "de"):
                actual = main_window_texts()
        finally:
            diagnostics.remove_listener(events.append)
        self.assertEqual([event for event in events if event["event"] in ("failure", "ui_exception")], [])
        self.assertEqual(len(diagnostics.RECENT_ERRORS), recent)
        self.assertEqual((diagnostics.failure, workers.failure), real)
        self.assertEqual(actual["search_error"], german_reference()["search_error"])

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
        self.assertIn("+ Search filter", values)
        self.assertEqual({text for text in values if re.search("[äöüÄÖÜß„]", text)}, set())


    def test_snapshot_keys_survive_widget_and_menu_order_changes(self):
        def labels(captions):
            root = QWidget()
            for caption in captions:
                QLabel(caption, root)
            named = QLabel("Named caption", root)
            named.setObjectName("namedCaption")
            root.show()
            try:
                return widget_texts(root)
            finally:
                root.close()

        first = labels(("First", "Second", "First"))
        self.assertEqual(list(first.values()).count("First"), 2)
        self.assertIn("root/namedCaption.text", first)
        self.assertEqual(first, labels(("Second", "First", "First")))
        menu = QMenu()
        one = menu.addAction("First")
        menu.addAction("Second")
        menu.addAction("First")
        original = widget_texts(menu)
        menu.removeAction(one)
        menu.addAction(one)
        self.assertEqual(original, widget_texts(menu))


if __name__ == "__main__":
    unittest.main()
