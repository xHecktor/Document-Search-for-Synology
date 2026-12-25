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

    def test_stored_keys_and_old_german_values_are_shown_in_the_interface_language(self):
        """Events keep the key ``no_drive``; an invented old event file with "ohne Laufwerk" still reads."""
        import json
        import tempfile
        from pathlib import Path
        from document_search.drive import share_autoconnect
        from document_search.drive.share_probe import ShareProbe

        lines = [dict(name="share_autoconnect", verbindung="ohne Laufwerk", ergebnis="verbunden"),
                 dict(name="share_autoconnect", verbindung=share_autoconnect.NO_DRIVE, ergebnis="verbunden"),
                 dict(name="share_autoconnect", verbindung="Z:", ergebnis="verbunden")]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "events.jsonl"
            path.write_text("\n".join(json.dumps(line, ensure_ascii=False) for line in lines), encoding="utf-8")
            stored = [json.loads(line)["verbindung"] for line in path.read_text(encoding="utf-8").splitlines()]
        for language, expected in (("de", ["ohne Laufwerk", "ohne Laufwerk", "Z:"]),
                                   (None, ["without drive letter", "without drive letter", "Z:"])):
            with self.subTest(language=language), i18n.using_language(self.app, language):
                self.assertEqual([share_autoconnect.connection_label(value) for value in stored], expected)
                probe = ShareProbe("disconnected", "Z:", reason="drive_disconnected")
                self.assertEqual(probe.reason_text, "Laufwerk in Windows nicht verbunden" if language
                                 else "Drive not connected in Windows")
                self.assertEqual(probe.text, "Z: nicht verbunden" if language else "Z: not connected")
        self.assertEqual(share_autoconnect.NO_DRIVE, "no_drive")

    def test_snapshot_writes_no_failure_events(self):
        """Synthetic errors must not count as surface errors in a test run step."""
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
