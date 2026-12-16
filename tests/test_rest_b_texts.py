"""Text and layout contracts of the remaining part B windows (file actions, photo map and filters,
keyboard shortcuts, licenses, closing, deferred dialog, start screen, availability choices)."""

import os
import re
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from document_search import diagnostics, i18n
from document_search.testlauf_rest_b_texts import german_reference, measured_rest_b, rest_b_texts


class RestBTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            actual = rest_b_texts()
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
        """Synthetic errors must not count as surface errors in a Testlauf step."""
        real = diagnostics.failure
        events = []
        recent = len(diagnostics.RECENT_ERRORS)
        diagnostics.add_listener(events.append)
        try:
            with i18n.using_language(self.app, "de"):
                rest_b_texts()
        finally:
            diagnostics.remove_listener(events.append)
        self.assertEqual([event for event in events if event["event"] in ("failure", "ui_exception")], [])
        self.assertEqual(len(diagnostics.RECENT_ERRORS), recent)
        self.assertIs(diagnostics.failure, real)

    def test_pseudo_texts_come_from_catalog_and_fit(self):
        with i18n.using_language(self.app, "pseudo"):
            result = measured_rest_b()
        self.assertEqual(result["texte_ohne_klammern"], {})
        self.assertEqual(result["ausserhalb"], [])
        clipped = result["abgeschnitten_ohne_tooltip"]
        self.assertEqual(clipped, [], {key: result["text_geometrie"].get(key) for key in clipped[:4]})

    def test_window_step_raises_no_dialog_error(self):
        from document_search.testlauf_44_43_a import window_step
        from document_search.testlauf_steps import ExtendedSteps

        runner = SimpleNamespace(surface_dialogs=set(), extra={}, active=None, dialog_inspector=False,
                                 dialog_error=None)
        watcher = QTimer()
        watcher.setInterval(5)
        watcher.timeout.connect(lambda: ExtendedSteps.handle_dialog(runner))
        watcher.start()
        try:
            for action in ("sprachpruefung", "textvergleich"):
                with self.subTest(action=action):
                    try:
                        window_step(runner, {"aktion": action, "fenster": "rest_b"})
                    except AssertionError:
                        if action == "textvergleich":
                            raise
                    self.assertIsNone(runner.dialog_error)
                    self.assertEqual(runner.surface_dialogs, set())
        finally:
            watcher.stop()
        self.assertTrue(runner.extra["unveraendert"])

    def test_without_catalog_no_german_text_remains(self):
        with i18n.using_language(self.app, None):
            states = rest_b_texts()
        values = {text for state in states.values() for text in state.values()}
        self.assertIn("Keyboard shortcuts", values)
        self.assertIn("File opened. ", values)
        self.assertIn("Search places", values)
        # Invented place names of the snapshot.
        german = {text for text in values if re.search("[äöüÄÖÜß„]", text.replace("Beispielstraße", ""))}
        self.assertEqual(german, set())


if __name__ == "__main__":
    unittest.main()
