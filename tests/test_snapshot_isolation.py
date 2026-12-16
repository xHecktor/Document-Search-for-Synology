"""Every text snapshot of the test run gives the same result with an empty and with a full profile.

Each snapshot is captured twice in German: once with the empty profile of a CI
computer, once with the invented full profile of ``tests/snapshot_profile.py``
(saved layout values, small saved sizes, installed programs and dictionaries).
Both must equal the German reference. The pseudo language is checked with the
full profile. No snapshot may write a diagnosis event or a recent error, and
the profile itself is never written.
"""

from importlib import import_module
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from document_search import diagnostics, i18n
from tests.snapshot_profile import full_profile, recorded_layout_values

# Window of the Testlauf step: module, capture function, pseudo measurement.
SNAPSHOTS = {
    "testlauf_zustimmung": ("testlauf_44_43_a", "consent_texts", "measured_consent"),
    "ueber": ("testlauf_44_43_a", "about_texts", "measured_about"),
    "vorschau": ("testlauf_preview_texts", "preview_texts", "measured_preview"),
    "hauptfenster": ("testlauf_main_window_texts", "main_window_texts", "measured_main_window"),
    "filterleiste": ("testlauf_filter_bar_texts", "filter_bar_texts", "measured_filter_bar"),
    "suchbedingungen": ("testlauf_search_condition_texts", "search_condition_texts", "measured_search_conditions"),
    "pdfpruefung": ("testlauf_pdf_audit_texts", "pdf_audit_texts", "measured_pdf_audit"),
    "netzdialoge": ("testlauf_network_dialog_texts", "network_dialog_texts", "measured_network_dialogs"),
    "einrichtung": ("testlauf_setup_tool_texts", "setup_tool_texts", "measured_setup_tools"),
    "einstellungen": ("testlauf_settings_texts", "settings_texts", "measured_settings"),
    "einstellungen_konten": ("testlauf_settings_account_texts", "settings_account_texts", "measured_settings_accounts"),
    "ocr": ("testlauf_ocr_texts", "ocr_texts", "measured_ocr"),
}
PSEUDO_DEFECTS = ("texte_ohne_klammern", "abgeschnitten_ohne_tooltip", "ausserhalb")


def _functions(window):
    module_name, capture, measure = SNAPSHOTS[window]
    module = import_module(f"document_search.{module_name}")
    return module, getattr(module, capture), getattr(module, measure)


def _differences(expected, actual):
    """Changed, missing and added keys per state, short enough for a failure message."""
    result = {}
    for state in sorted(set(expected) | set(actual)):
        before, after = expected.get(state), actual.get(state)
        if before == after:
            continue
        if not isinstance(before, dict) or not isinstance(after, dict):
            result[state] = dict(expected=before, actual=after)
            continue
        changed = {key: (before.get(key), after.get(key)) for key in set(before) | set(after)
                   if before.get(key) != after.get(key)}
        result[state] = dict(sorted(changed.items())[:6], count=len(changed))
    return result


class _Events:
    """Diagnosis events and recent errors written while a snapshot runs."""

    def __enter__(self):
        self.events = []
        self.recent = list(diagnostics.RECENT_ERRORS)
        diagnostics.add_listener(self.events.append)
        return self

    def __exit__(self, *exc):
        diagnostics.remove_listener(self.events.append)
        self.written = [event for event in self.events if event.get("event") in {"failure", "ui_exception"}]
        self.new_errors = list(diagnostics.RECENT_ERRORS)[len(self.recent):]
        diagnostics.RECENT_ERRORS.clear()
        diagnostics.RECENT_ERRORS.extend(self.recent)
        return False


class SnapshotIsolationTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def check_window(self, window):
        module, capture, measure = _functions(window)
        expected = module.german_reference(window) if window in {"testlauf_zustimmung", "ueber"} \
            else module.german_reference()
        with self.subTest(profile="empty"):
            with _Events() as events, recorded_layout_values() as saved, i18n.using_language(self.app, "de"):
                empty = capture()
            self.assertEqual(_differences(expected, empty), {})
            self.assertEqual((events.written, events.new_errors), ([], []))
        with full_profile(saved) as profile:
            logs = sorted(profile.rglob("diagnostics.log*"))
            with self.subTest(profile="full"):
                with _Events() as events, i18n.using_language(self.app, "de"):
                    full = capture()
                self.assertEqual(_differences(expected, full), {})
                self.assertEqual((events.written, events.new_errors), ([], []))
            with self.subTest(profile="full", language="pseudo"):
                with _Events() as events, i18n.using_language(self.app, "pseudo"):
                    result = measure()
                self.assertEqual({key: result[key] for key in PSEUDO_DEFECTS if result[key]}, {})
                self.assertEqual((events.written, events.new_errors), ([], []))
            with self.subTest("the profile is not written"):
                self.assertEqual(sorted(profile.rglob("diagnostics.log*")), logs)

def _add(window):
    def test(self):
        self.check_window(window)

    test.__name__ = f"test_{window}_is_independent_of_the_profile"
    test.__doc__ = f"Window {window}: empty and full profile give the reference; pseudo fits."
    setattr(SnapshotIsolationTests, test.__name__, test)


for _window in SNAPSHOTS:
    _add(_window)


if __name__ == "__main__":
    unittest.main()
