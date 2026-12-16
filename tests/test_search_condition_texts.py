"""Search-condition text and layout contracts in German, pseudo-language and English."""

import os
import re
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from document_search import diagnostics, i18n
from document_search.testlauf_search_condition_texts import (
    SAMPLE_VALUES, foreign_texts, german_reference, measured_search_conditions, search_condition_texts,
)


class SearchConditionTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_search_condition_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            actual = search_condition_texts()
        expected = german_reference()
        self.assertEqual(actual.keys(), expected.keys())
        for state, reference in expected.items():
            with self.subTest(state=state):
                observed = actual[state]
                differences = {key: (reference.get(key), observed.get(key))
                               for key in sorted(reference.keys() | observed.keys())
                               if reference.get(key) != observed.get(key)}
                self.assertEqual(differences, {})

    def test_snapshot_does_not_depend_on_the_date(self):
        from datetime import date
        from unittest.mock import patch

        from document_search.search import criteria
        from document_search.ui.kit import TextArea

        def snapshot(today):
            class Today(date):
                @classmethod
                def today(cls):
                    return cls(today.year, today.month, today.day)

            requests = []

            def inspect(name, root):
                if name == "criteria_technical":
                    requests.extend(area.toPlainText() for area in root.findChildren(TextArea) if area.isVisible())

            with patch.object(criteria, "date", Today), i18n.using_language(self.app, "de"):
                return search_condition_texts(inspect=inspect), requests

        first, first_requests = snapshot(date(2026, 3, 5))
        second, second_requests = snapshot(date(2027, 8, 19))
        # Relative ranges reach the request as different epoch seconds ...
        self.assertNotEqual(first_requests, second_requests)
        # ... and the snapshot, keys included, stays the same.
        self.assertEqual(first, second)

    def test_snapshot_writes_no_failure_events(self):
        """Synthetic invalid input must not count as a surface error in a Testlauf step."""
        events = []
        recent = len(diagnostics.RECENT_ERRORS)
        diagnostics.add_listener(events.append)
        try:
            with i18n.using_language(self.app, "de"):
                search_condition_texts()
        finally:
            diagnostics.remove_listener(events.append)
        self.assertEqual([event for event in events if event["event"] in ("failure", "ui_exception")], [])
        self.assertEqual(len(diagnostics.RECENT_ERRORS), recent)

    def test_pseudo_search_condition_texts_come_from_catalog_and_fit(self):
        with i18n.using_language(self.app, "pseudo"):
            result = measured_search_conditions()
        self.assertEqual(result["texte_ohne_klammern"], {})
        clipped = result["abgeschnitten_ohne_tooltip"]
        # The geometry of the first entries tells a platform font problem from a text problem.
        self.assertEqual(clipped, [], {key: result["text_geometrie"].get(key) for key in clipped[:4]})
        self.assertEqual(result["text_geometrie"], {})
        self.assertEqual(result["ausserhalb"], [])

    def test_search_condition_source_texts_are_english(self):
        with i18n.using_language(self.app, None):
            states = search_condition_texts()
            foreign = foreign_texts()
        values = {text for state in states.values() for text in state.values()}
        for text in ("All search filters", "+ Condition", "File size", "Similar terms", "My searches",
                     "Search help"):
            self.assertIn(text, " | ".join(values))
        german = set()
        for text in values:
            for fragment in (*foreign, *sorted(SAMPLE_VALUES, key=len, reverse=True)):
                text = text.replace(fragment, "")
            if re.search("[äöüÄÖÜß„‚]", text):
                german.add(text)
        self.assertEqual(german, set())

    def test_window_step_compares_and_checks_the_search_conditions(self):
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
                    window_step(runner, {"aktion": action, "fenster": "suchbedingungen"})
                    self.assertIsNone(runner.dialog_error)
                    self.assertEqual(runner.surface_dialogs, set())
        finally:
            watcher.stop()
        self.assertTrue(runner.extra["unveraendert"])
        self.assertEqual(runner.extra["texte_ohne_klammern"], {})


if __name__ == "__main__":
    unittest.main()
