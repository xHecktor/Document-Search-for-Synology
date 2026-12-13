"""OCR text contracts in German, pseudo-language and English."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from document_search import diagnostics, i18n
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

    def test_snapshot_writes_no_failure_events(self):
        """The synthetic error cases must not count as surface errors in a Testlauf step."""
        real_failure = diagnostics.failure
        events = []
        recent = len(diagnostics.RECENT_ERRORS)
        diagnostics.add_listener(events.append)
        try:
            with i18n.using_language(self.app, "de"):
                actual = ocr_texts()
        finally:
            diagnostics.remove_listener(events.append)
        self.assertEqual([event for event in events if event["event"] in ("failure", "ui_exception")], [])
        self.assertEqual(len(diagnostics.RECENT_ERRORS), recent)
        self.assertIs(diagnostics.failure, real_failure)
        self.assertEqual(actual["messages_engine"]["flow[unexpected]"],
                         german_reference()["messages_engine"]["flow[unexpected]"])

    def test_every_modal_window_is_registered_with_the_testlauf_step(self):
        """The Testlauf dialog watcher rejects modal windows that are not registered."""
        registered = set()
        seen = []
        unregistered = []

        def own(window):
            registered.add(window)
            return lambda: registered.discard(window)

        def poll():
            modal = QApplication.activeModalWidget()
            if modal is not None:
                seen.append(type(modal).__name__)
                if modal not in registered:
                    unregistered.append(modal.windowTitle())

        timer = QTimer()
        timer.setInterval(5)
        timer.timeout.connect(poll)
        timer.start()
        try:
            with i18n.using_language(self.app, "de"):
                actual = ocr_texts(own=own)
            with i18n.using_language(self.app, "pseudo"):
                measured = measured_ocr(own=own)
        finally:
            timer.stop()
        self.assertEqual(unregistered, [])
        self.assertTrue({"DecisionDialog", "OcrModelsDialog"} <= set(seen), set(seen))
        self.assertEqual(registered, set())
        self.assertIsNone(QApplication.activeModalWidget())
        self.assertEqual(actual, german_reference())
        self.assertEqual(measured["texte_ohne_klammern"], {})

    def test_window_step_for_ocr_raises_no_dialog_error(self):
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
                    window_step(runner, {"aktion": action, "fenster": "ocr"})
                    self.assertIsNone(runner.dialog_error)
                    self.assertEqual(runner.surface_dialogs, set())
        finally:
            watcher.stop()
        self.assertTrue(runner.extra["unveraendert"])

    def test_pseudo_ocr_texts_come_from_catalog_and_fit(self):
        with i18n.using_language(self.app, "pseudo"):
            result = measured_ocr()
        self.assertEqual(result["texte_ohne_klammern"], {})
        self.assertEqual(result["abgeschnitten_ohne_tooltip"], [])
        self.assertEqual(result["text_geometrie"], {})
        self.assertEqual(result["ausserhalb"], [])

    def test_ocr_source_texts_are_english(self):
        with i18n.using_language(self.app, None):
            states = ocr_texts()
        texts = {text for state in states.values() for text in state.values()}
        self.assertIn("OCR language models", " ".join(texts))
        self.assertIn("The NAS index updates later.", " ".join(texts))
        self.assertEqual({text for text in texts if any(c in "äöüÄÖÜß„" for c in text)}, set())


if __name__ == "__main__":
    unittest.main()
