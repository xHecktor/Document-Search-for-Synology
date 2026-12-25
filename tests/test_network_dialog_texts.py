"""Network share, mapping, NAS folder and NAS check text and layout contracts."""

import os
import re
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from document_search import diagnostics, i18n
from document_search.test_run_network_dialog_texts import (
    german_reference, measured_network_dialogs, network_dialog_texts)


class NetworkDialogTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_network_dialog_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            actual = network_dialog_texts()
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
        """Synthetic errors must not count as surface errors in a test run step."""
        real = diagnostics.failure
        events = []
        recent = len(diagnostics.RECENT_ERRORS)
        diagnostics.add_listener(events.append)
        try:
            with i18n.using_language(self.app, "de"):
                network_dialog_texts()
        finally:
            diagnostics.remove_listener(events.append)
        self.assertEqual([event for event in events if event["event"] in ("failure", "ui_exception")], [])
        self.assertEqual(len(diagnostics.RECENT_ERRORS), recent)
        self.assertIs(diagnostics.failure, real)

    def test_pseudo_network_dialog_texts_come_from_catalog_and_fit(self):
        with i18n.using_language(self.app, "pseudo"):
            result = measured_network_dialogs()
        self.assertEqual(result["texts_without_brackets"], {})
        self.assertEqual(result["outside"], [])
        clipped = result["clipped_without_tooltip"]
        self.assertEqual(clipped, [], {key: result["text_geometry"].get(key) for key in clipped[:4]})

    def test_window_step_for_network_dialogs_raises_no_dialog_error(self):
        from document_search.test_run_44_43_a import window_step
        from document_search.test_run_steps import ExtendedSteps

        runner = SimpleNamespace(surface_dialogs=set(), extra={}, active=None, dialog_inspector=False,
                                 dialog_error=None)
        watcher = QTimer()
        watcher.setInterval(5)
        watcher.timeout.connect(lambda: ExtendedSteps.handle_dialog(runner))
        watcher.start()
        try:
            for action in ("language_check", "text_comparison"):
                with self.subTest(action=action):
                    try:
                        window_step(runner, {"action": action, "window": "network_dialogs"})
                    except AssertionError:
                        if action == "text_comparison":
                            raise
                    self.assertIsNone(runner.dialog_error)
                    self.assertEqual(runner.surface_dialogs, set())
        finally:
            watcher.stop()
        self.assertTrue(runner.extra["unchanged"])

    def test_without_catalog_no_german_text_remains(self):
        with i18n.using_language(self.app, None):
            states = network_dialog_texts()
        values = {text for state in states.values() for text in state.values()}
        self.assertIn("Network shares", values)
        self.assertIn("Check NAS", values)
        # "Ältere" (older) is an invented folder name of the snapshot.
        german = {text for text in values if re.search("[äöüÄÖÜß„]", text.replace("Ältere", ""))}
        self.assertEqual(german, set())


if __name__ == "__main__":
    unittest.main()
