"""Account, sign-in and storage settings: text and layout contracts in German, pseudo-language and English."""

import os
import re
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from document_search import diagnostics, i18n
from document_search.testlauf_settings_account_texts import (
    OTHER_PARTS, german_reference, measured_settings_accounts, settings_account_texts)


class SettingsAccountTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_settings_account_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            actual = settings_account_texts()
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
        real = diagnostics.failure, diagnostics.event
        events = []
        recent = len(diagnostics.RECENT_ERRORS)
        diagnostics.add_listener(events.append)
        try:
            with i18n.using_language(self.app, "de"):
                settings_account_texts()
        finally:
            diagnostics.remove_listener(events.append)
        self.assertEqual([event for event in events if event["event"] in ("failure", "ui_exception")], [])
        self.assertEqual(len(diagnostics.RECENT_ERRORS), recent)
        self.assertEqual((diagnostics.failure, diagnostics.event), real)

    def test_pseudo_settings_account_texts_come_from_catalog_and_fit(self):
        with i18n.using_language(self.app, "pseudo"):
            result = measured_settings_accounts()
        self.assertEqual(result["texte_ohne_klammern"], {})
        clipped = result["abgeschnitten_ohne_tooltip"]
        # The geometry of the first entries tells a platform font problem from a text problem.
        self.assertEqual(clipped, [], {key: result["text_geometrie"].get(key) for key in clipped[:4]})
        self.assertEqual(result["ausserhalb"], [])

    def test_without_catalog_no_german_text_remains(self):
        with i18n.using_language(self.app, None):
            states = settings_account_texts()
        values = {text for state in states.values() for text in state.values() if text not in OTHER_PARTS}
        joined = " | ".join(values)
        for text in ("NAS accounts", "Add NAS account", "Storage locations", "Windows sign-ins"):
            self.assertIn(text, joined)
        german = {text for text in values if re.search("[äöüÄÖÜß„]", text)}
        self.assertEqual(german, set())

    def test_window_step_for_settings_accounts_raises_no_dialog_error(self):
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
                    window_step(runner, {"aktion": action, "fenster": "einstellungen_konten"})
                    self.assertIsNone(runner.dialog_error)
                    self.assertEqual(runner.surface_dialogs, set())
        finally:
            watcher.stop()
        self.assertTrue(runner.extra["unveraendert"])


if __name__ == "__main__":
    unittest.main()
