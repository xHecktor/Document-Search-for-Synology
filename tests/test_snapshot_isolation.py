"""Every text snapshot of the test run gives the same result with an empty and with a full profile.

Each snapshot is captured twice in German: once with the empty profile of a CI
computer, once with the invented full profile of ``tests/snapshot_profile.py``
(saved layout values, small saved sizes, installed programs and dictionaries).
Both must equal the German reference. The pseudo language is checked with the
full profile. No snapshot may write a diagnosis event or a recent error, and
the profile itself is never written.

Every snapshot runs next to a used application, as in the test run: an open main
window after a search with a search filter and ticked result filters, and a
stand-in of the test run runner that observes every task. With the full profile
the snapshot also runs in a slot of a running event loop like a test run step,
with the number region of a German computer. No task error of a snapshot may
reach the runner (``task_exception``, ``task_failed``).
"""

from contextlib import contextmanager
from importlib import import_module
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from document_search import diagnostics, i18n
from document_search.test_run_wait import wait_ms
from document_search.ui.main import search_preload
from tests.snapshot_desktop_probe import REGION, RunnerStandIn, bind_runner_slots, in_running_loop, used_application
from tests.snapshot_profile import full_profile, recorded_layout_values

# Window of the test run step: module, capture function, pseudo measurement.
SNAPSHOTS = {
    "test_run_consent": ("test_run_44_43_a", "consent_texts", "measured_consent"),
    "about": ("test_run_44_43_a", "about_texts", "measured_about"),
    "preview": ("test_run_preview_texts", "preview_texts", "measured_preview"),
    "main_window": ("test_run_main_window_texts", "main_window_texts", "measured_main_window"),
    "filter_bar": ("test_run_filter_bar_texts", "filter_bar_texts", "measured_filter_bar"),
    "search_conditions": ("test_run_search_condition_texts", "search_condition_texts", "measured_search_conditions"),
    "pdf_check": ("test_run_pdf_audit_texts", "pdf_audit_texts", "measured_pdf_audit"),
    "network_dialogs": ("test_run_network_dialog_texts", "network_dialog_texts", "measured_network_dialogs"),
    "setup": ("test_run_setup_tool_texts", "setup_tool_texts", "measured_setup_tools"),
    "settings": ("test_run_settings_texts", "settings_texts", "measured_settings"),
    "settings_accounts": ("test_run_settings_account_texts", "settings_account_texts", "measured_settings_accounts"),
    "ocr": ("test_run_ocr_texts", "ocr_texts", "measured_ocr"),
    "rest_b": ("test_run_rest_b_texts", "rest_b_texts", "measured_rest_b"),
}
PSEUDO_DEFECTS = ("texts_without_brackets", "clipped_without_tooltip", "outside")


def _functions(window):
    module_name, capture, measure = SNAPSHOTS[window]
    module = import_module(f"document_search.{module_name}")
    return module, getattr(module, capture), getattr(module, measure)


def _differences(expected, actual):
    """Changed, missing and added keys per state, short enough for a failure message."""
    if not isinstance(expected, dict):
        # Consent and About dialog: the visible texts, sorted with repetitions.
        return {} if expected == actual else dict(expected=expected, actual=actual)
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
        # Follow-up work of a snapshot (queued signals, scheduled fetches) may report late; it belongs here.
        wait_ms(300)
        diagnostics.remove_listener(self.events.append)
        self.written = [event for event in self.events if event.get("event") in {"failure", "ui_exception"}]
        self.new_errors = list(diagnostics.RECENT_ERRORS)[len(self.recent):]
        diagnostics.RECENT_ERRORS.clear()
        diagnostics.RECENT_ERRORS.extend(self.recent)
        return False


@contextmanager
def _region(name):
    from PySide6.QtCore import QLocale

    saved = QLocale()
    QLocale.setDefault(QLocale(name))
    try:
        yield
    finally:
        QLocale.setDefault(saved)


class _ObservedTasks:
    """The task errors a test run runner would record while the block runs.

    A fresh runner stand-in for every block: the runner wires each task identifier once, and the
    small identifiers of snapshot windows repeat from one snapshot to the next.
    """

    def __enter__(self):
        from document_search.ui.workers import TASK_EVENTS

        bind_runner_slots()
        self.runner = RunnerStandIn()
        TASK_EVENTS.created.connect(self.runner.observe_task)
        return self

    def __exit__(self, *exc):
        from document_search.ui.workers import TASK_EVENTS

        wait_ms(300)
        TASK_EVENTS.created.disconnect(self.runner.observe_task)
        self.errors = {key: [{field: value for field, value in error.items() if field != "traceback"}
                             for error in errors]
                       for key, errors in self.runner.errors().items() if errors}
        return False


class SnapshotIsolationCase(unittest.TestCase):
    """Shared frame; the windows are split over three modules (``PARTS``)."""
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.folder = TemporaryDirectory()
        cls.used = used_application(Path(cls.folder.name))
        # The preparations some seconds after the start would log while a snapshot watches the profile.
        cls.used.tools.prepare_pdf_audit_in_idle = lambda: None
        # So would its word preview, which starts anew whenever word lists finish loading.
        cls.used.search_flow_part.related.plan_in_background = lambda *planned: None
        preload = search_preload.preload_modules
        cls.preparations = patch.object(
            search_preload, "preload_modules",
            lambda tasks, kind, modules, ready=None, **options: ready and preload(tasks, kind, modules, ready, **options))
        cls.preparations.start()

    @classmethod
    def tearDownClass(cls):
        cls.preparations.stop()
        cls.used.close()
        wait_ms(200)
        cls.used.deleteLater()
        wait_ms(0)
        cls.folder.cleanup()

    def check_used_application_reports_task_errors(self):
        from document_search.ui.workers import Task

        recent = list(diagnostics.RECENT_ERRORS)
        with _ObservedTasks() as observed:
            task = Task(-90, "synthetic_check", lambda cancelled: 1 / 0)
            self.used.pool.start(task)
            self.assertTrue(task.finished_event.wait(5))
        diagnostics.RECENT_ERRORS.clear()
        diagnostics.RECENT_ERRORS.extend(recent)
        self.assertEqual([error["type"] for error in observed.errors.get("exceptions", [])], ["ZeroDivisionError"])
        self.assertEqual(len(observed.errors.get("interface_errors", [])), 1)

    def check_window(self, window):
        module, capture, measure = _functions(window)
        expected = module.dialog_reference(window) if window in {"test_run_consent", "about"} \
            else module.german_reference()
        with self.subTest(profile="empty"):
            with _ObservedTasks() as tasks, _Events() as events, recorded_layout_values() as saved, \
                    i18n.using_language(self.app, "de"):
                empty = capture()
            self.assertEqual(_differences(expected, empty), {})
            self.assertEqual((events.written, events.new_errors), ([], []))
            self.assertEqual(tasks.errors, {})
        with full_profile(saved) as profile, _region(REGION):
            logs = sorted(profile.rglob("diagnostics.log*"))
            with self.subTest(profile="full"):
                with _ObservedTasks() as tasks, _Events() as events, i18n.using_language(self.app, "de"):
                    full = in_running_loop(capture)
                self.assertEqual(_differences(expected, full), {})
                self.assertEqual((events.written, events.new_errors), ([], []))
                self.assertEqual(tasks.errors, {})
            with self.subTest(profile="full", language="pseudo"):
                with _ObservedTasks() as tasks, _Events() as events, \
                        i18n.using_language(self.app, "pseudo"):
                    result = in_running_loop(measure)
                self.assertEqual({key: result[key] for key in PSEUDO_DEFECTS if result[key]}, {})
                self.assertEqual((events.written, events.new_errors), ([], []))
                self.assertEqual(tasks.errors, {})
            with self.subTest("the profile is not written"):
                written = sorted(profile.rglob("diagnostics.log*"))
                self.assertEqual(written, logs, [path.read_text(encoding="utf-8")[-2000:] for path in written])

class SnapshotIsolationTests(SnapshotIsolationCase):
    def test_the_used_application_reports_task_errors_to_the_runner(self):
        """The runner stand-in receives errors of the running window, so a quiet snapshot means something."""
        self.check_used_application_reports_task_errors()


class FrameTests(unittest.TestCase):
    """What ``isolated()`` cuts, and that everything is as before afterwards."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_profile_programs_and_network_are_cut_and_restored(self):
        import shutil
        import socket
        from pathlib import Path

        from document_search.data_paths import data_root
        from document_search.snapshot_isolation import isolated
        from document_search.ui import layout_store
        from document_search.ui.kit import style

        with full_profile() as profile:
            before = (dict(os.environ), style._LAYOUT_SETTINGS, layout_store._REPLACEMENT,
                      list(diagnostics.LOGGER.handlers))
            office = profile / "Programs" / "LibreOffice" / "program" / "soffice.exe"
            self.assertTrue(office.is_file())
            with isolated() as root:
                with isolated() as inner:
                    self.assertIsNone(inner)
                self.assertTrue(data_root().is_relative_to(root))
                self.assertIsNone(shutil.which("tesseract"))
                self.assertFalse(office.is_file())
                self.assertFalse(Path("C:/Program Files/LibreOffice/program/soffice.exe").exists())
                with self.assertRaises(FileNotFoundError):
                    office.stat()
                with self.assertRaises(OSError):
                    socket.create_connection(("192.0.2.1", 443), timeout=1)
                self.assertEqual(layout_store.legacy_layout().allKeys(), [])
                self.assertEqual(style.layout_settings().allKeys(), [])
                diagnostics.event("app_start", version="0")
            self.assertEqual((dict(os.environ), style._LAYOUT_SETTINGS, layout_store._REPLACEMENT,
                              list(diagnostics.LOGGER.handlers)), before)
            self.assertTrue(office.is_file())
            self.assertEqual(sorted(profile.rglob("diagnostics.log*")), [])


    def test_tasks_numbers_and_search_load_of_the_running_application_are_kept_apart(self):
        from PySide6.QtCore import QLocale

        from document_search.search import search_load
        from document_search.snapshot_isolation import isolated
        from document_search.ui.workers import TASK_EVENTS, Task

        announced, events, reported = [], [], []
        TASK_EVENTS.created.connect(announced.append)
        diagnostics.add_listener(events.append)
        running = search_load.begin(emit=lambda name, **values: reported.append(name), quiet_s=60)
        try:
            with search_load.request("Seite", running):
                pass
            with i18n.using_region("en_US"):
                with isolated():
                    self.assertEqual(QLocale().toString(1.02, "f", 2), "1,02")
                    self.assertIsNot(search_load.current(), running)
                    with search_load.request("Seite"):
                        pass
                    inside = Task(-91, "synthetic_check", lambda cancelled: None)
                    snapshot = search_load.begin()
                    with search_load.request("Seite", snapshot):
                        pass
                    self.assertIs(search_load.current(), snapshot)
                    self.assertFalse(running.closed)
                self.assertEqual(QLocale().toString(1.02, "f", 2), "1.02")
            outside = Task(-92, "synthetic_check", lambda cancelled: None)
            self.assertEqual([task.identifier for task in announced], [-92])
            self.assertEqual((inside.observed, outside.observed), (False, True))
            self.assertIs(search_load.current(), running)
            self.assertEqual(running.kinds["Seite"][0], 1)
            self.assertTrue(snapshot.closed)
            self.assertFalse(running.closed)
            self.assertEqual([event for event in events if event.get("event") == "search_load"], [])
            self.assertEqual(reported, [])
        finally:
            TASK_EVENTS.created.disconnect(announced.append)
            diagnostics.remove_listener(events.append)
            running.emit = lambda *args, **values: None
            running.close()
            with search_load._LOCK:
                if search_load._CURRENT is running:
                    search_load._CURRENT = None


# Three modules share the windows to stay within the time limit of a test module:
# this one, tests/test_snapshot_isolation_2.py and tests/test_snapshot_isolation_3.py.
PARTS = (
    ("test_run_consent", "about", "preview", "main_window", "filter_bar", "ocr", "network_dialogs"),
    ("search_conditions", "pdf_check", "rest_b"),
    ("settings_accounts", "setup", "settings"),
)
assert sorted(window for part in PARTS for window in part) == sorted(SNAPSHOTS)


def add_window_tests(case, windows):
    for window in windows:
        def test(self, window=window):
            self.check_window(window)

        test.__name__ = f"test_{window}_is_independent_of_the_profile"
        test.__doc__ = f"Window {window}: empty and full profile give the reference; pseudo fits."
        setattr(case, test.__name__, test)


add_window_tests(SnapshotIsolationTests, PARTS[0])


if __name__ == "__main__":
    unittest.main()
