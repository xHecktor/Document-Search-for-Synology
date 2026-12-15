"""Setup, program and tool window text and layout contracts in German, pseudo-language and English."""

import os
import re
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from document_search import diagnostics, i18n
from document_search.testlauf_setup_tool_texts import (
    SAMPLE_VALUES, foreign_key, german_reference, measured_setup_tools, setup_tool_texts,
)


class SetupToolTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_setup_tool_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            actual = setup_tool_texts()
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
        """Synthetic program errors must not count as a surface error in a Testlauf step."""
        real = diagnostics.failure, diagnostics.event
        events = []
        recent = len(diagnostics.RECENT_ERRORS)
        diagnostics.add_listener(events.append)
        try:
            with i18n.using_language(self.app, "de"):
                setup_tool_texts()
        finally:
            diagnostics.remove_listener(events.append)
        self.assertEqual([event for event in events if event["event"] in ("failure", "ui_exception")], [])
        self.assertEqual(len(diagnostics.RECENT_ERRORS), recent)
        self.assertEqual((diagnostics.failure, diagnostics.event), real)

    def test_pseudo_setup_tool_texts_come_from_catalog_and_fit(self):
        with i18n.using_language(self.app, "pseudo"):
            result = measured_setup_tools()
        self.assertEqual(result["texte_ohne_klammern"], {})
        clipped = result["abgeschnitten_ohne_tooltip"]
        # The geometry of the first entries tells a platform font problem from a text problem.
        self.assertEqual(clipped, [], {key: result["text_geometrie"].get(key) for key in clipped[:4]})
        self.assertEqual(result["text_geometrie"], {})
        self.assertEqual(result["ausserhalb"], [])

    def test_setup_tool_source_texts_are_english(self):
        with i18n.using_language(self.app, None):
            states = setup_tool_texts()
        # Pages of other parts of task 43 (D2, D3) keep their German texts until those parts.
        values = {text for state in states.values() for key, text in state.items() if not foreign_key(key)}
        joined = " | ".join(values)
        for text in ("Setup guide", "Check connection", "Programs and updates", "Cache", "Install"):
            self.assertIn(text, joined)
        german = set()
        for text in values:
            for fragment in sorted(SAMPLE_VALUES, key=len, reverse=True):
                text = text.replace(fragment, "")
            if re.search("[äöüÄÖÜß„‚]", text):
                german.add(text)
        self.assertEqual(german, set())

    def test_window_step_compares_and_checks_the_setup_windows(self):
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
                    window_step(runner, {"aktion": action, "fenster": "einrichtung"})
                    self.assertIsNone(runner.dialog_error)
                    self.assertEqual(runner.surface_dialogs, set())
        finally:
            watcher.stop()
        self.assertTrue(runner.extra["unveraendert"])
        self.assertEqual(runner.extra["texte_ohne_klammern"], {})


class OldToolChecksFileTests(unittest.TestCase):
    """A tool-checks file written before task 43 D5 holds German display texts instead of keys."""

    OLD_FILE = {
        "schema": 1,
        "tools": {
            "ghostscript": {"fingerprint": "beispiel", "info": {
                "identifier": "ghostscript", "installed": True, "version": "10.05.1",
                "path": "C:/Beispiel/gs/bin/gswin64c.exe", "source": "WinGet",
                "status": "Update verfügbar", "action": "Aktualisieren",
                "message": "Erfundene Meldung aus einer alten Prüfung",
                "checks": [["Aufgabe", "PDF/A-Prüfung"], ["Einrichtung", "Beispielwert"]],
            }},
        },
    }

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def stored(self):
        import json
        import tempfile
        from pathlib import Path

        from document_search.tool_proofs import ProofStore

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tool-checks.json"
            path.write_text(json.dumps(self.OLD_FILE, ensure_ascii=False), encoding="utf-8")
            return ProofStore(path).latest()["ghostscript"]

    def test_old_values_keep_their_meaning(self):
        from document_search.tool_states import check_value, current_state, has_action, has_source, has_status

        info = self.stored()
        self.assertEqual(info.state, "")
        self.assertTrue(has_status(info, "update_available"))
        self.assertTrue(has_action(info, "upgrade"))
        self.assertTrue(has_source(info, "winget"))
        self.assertEqual(check_value(info, "purpose"), "PDF/A-Prüfung")
        self.assertIn(current_state(info), ("", "update_available"))

    def test_old_values_are_shown_in_each_language(self):
        from document_search.tool_messages import message_text
        from document_search.tool_states import action_text, check_text, source_text, status_text

        info = self.stored()
        expected = {
            "de": ("Update verfügbar", "Aktualisieren", "WinGet", ("Aufgabe", "PDF/A-Prüfung")),
            None: ("Update available", "Update", "WinGet", ("Task", "PDF/A-Prüfung")),
        }
        for language, (status, action, source, check) in expected.items():
            with self.subTest(language=language), i18n.using_language(self.app, language):
                self.assertEqual(status_text(info), status)
                self.assertEqual(action_text(info), action)
                self.assertEqual(source_text(info), source)
                self.assertEqual(check_text(*info.checks[0]), check)
                # A free message from an old file is shown as it was stored.
                self.assertEqual(message_text(info.message), "Erfundene Meldung aus einer alten Prüfung")


if __name__ == "__main__":
    unittest.main()
