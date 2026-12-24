"""Settings window text and layout contracts in German, pseudo-language and English."""

import os
import re
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from document_search import diagnostics, i18n
from document_search.testlauf_settings_texts import (
    SAMPLE_VALUES, foreign_key, german_reference, measured_settings, settings_texts,
)


class SettingsTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_settings_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            actual = settings_texts()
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
        """Synthetic errors must not count as a surface error in a test run step."""
        real = diagnostics.failure, diagnostics.event
        events = []
        recent = len(diagnostics.RECENT_ERRORS)
        diagnostics.add_listener(events.append)
        try:
            with i18n.using_language(self.app, "de"):
                settings_texts()
        finally:
            diagnostics.remove_listener(events.append)
        self.assertEqual([event for event in events if event["event"] in ("failure", "ui_exception")], [])
        self.assertEqual(len(diagnostics.RECENT_ERRORS), recent)
        self.assertEqual((diagnostics.failure, diagnostics.event), real)

    def test_pseudo_settings_texts_come_from_catalog_and_fit(self):
        with i18n.using_language(self.app, "pseudo"):
            result = measured_settings()
        self.assertEqual(result["texte_ohne_klammern"], {})
        clipped = result["abgeschnitten_ohne_tooltip"]
        # The geometry of the first entries tells a platform font problem from a text problem.
        self.assertEqual(clipped, [], {key: result["text_geometrie"].get(key) for key in clipped[:4]})
        self.assertEqual(result["text_geometrie"], {})
        self.assertEqual(result["ausserhalb"], [])

    def test_settings_source_texts_are_english(self):
        with i18n.using_language(self.app, None):
            states = settings_texts()
        values = {text for state in states.values() for key, text in state.items() if not foreign_key(key)}
        joined = " | ".join(values)
        for text in ("Search", "Document processing", "Diagnosis and development", "Text recognition", "Not loaded"):
            self.assertIn(text, joined)
        german = set()
        for text in values:
            for fragment in sorted(SAMPLE_VALUES, key=len, reverse=True):
                text = text.replace(fragment, "")
            # German search words quoted as examples, such as “kündigung”, stay German.
            text = re.sub("“[^”]*”", "", text)
            if re.search("[äöüÄÖÜß„‚]", text):
                german.add(text)
        self.assertEqual(german, set())

    def test_window_step_compares_and_checks_the_settings_window(self):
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
                    window_step(runner, {"aktion": action, "fenster": "einstellungen"})
                    self.assertIsNone(runner.dialog_error)
                    self.assertEqual(runner.surface_dialogs, set())
        finally:
            watcher.stop()
        self.assertTrue(runner.extra["unveraendert"])
        self.assertEqual(runner.extra["texte_ohne_klammern"], {})

    def test_values_stored_by_earlier_versions_are_read(self):
        self.enterContext(i18n.using_region("de_DE"))
        import json
        import tempfile
        from pathlib import Path
        from document_search.search.related_terms import date_label
        from document_search.ui.settings_diagnosis import friendly_error

        # Invented old diagnostics file: areas were stored as German display names.
        old = [{"stamp": "05.03.2026 12:00", "kind": "Synthetisch", "area": "Wörterbuch", "reason": "Synthetic reason"},
               {"stamp": "05.03.2026 12:01", "kind": "Synthetisch", "area": "Verbindung", "reason": "Synthetic reason"}]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "diagnostics.json"
            path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
            entries = json.loads(path.read_text(encoding="utf-8"))
        for language, expected in ((None, ("Dictionary", "Connection", "As of 05.03.2026")),
                                   ("de", ("Wörterbuch", "Verbindung", "Stand 05.03.2026"))):
            with self.subTest(language=language), i18n.using_language(self.app, language):
                self.assertEqual([friendly_error(entry)[1] for entry in entries], list(expected[:2]))
                # Dictionary dates were stored as "Stand dd.mm.yyyy", now as ISO dates.
                self.assertEqual(date_label("Stand 05.03.2026"), expected[2])
                self.assertEqual(date_label("2026-03-05"), expected[2])
                self.assertEqual(date_label(""), "–")


if __name__ == "__main__":
    unittest.main()
