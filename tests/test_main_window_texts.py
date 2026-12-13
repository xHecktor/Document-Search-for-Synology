"""German text reference for the main window on the pre-conversion revision."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QSettings
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from document_search import i18n
from document_search.config.settings import Config, SettingsStore
from document_search.errors import SearchError, UserCancelled
from document_search.search.models import SearchHit, SearchPage
from document_search.search.service import SearchResults
from document_search.testlauf_wait import wait_ms
from document_search.ui.demo import DemoService
from document_search.ui.main_window import MainWindow
from document_search.ui.theme import apply_application_style
from tests.fakes import FakeToolCatalog
from tests.text_snapshot import widget_texts


BASELINE = Path(__file__).with_name("fixtures") / "texte_de" / "hauptfenster.json"


class SnapshotService(DemoService):
    """Provide deterministic local responses to the application's search worker."""

    def __init__(self, config):
        super().__init__(config)
        self.started = Event()
        self.release = Event()

    def search(self, keyword, mode, offset, cancelled, *, size=None, **options):
        if keyword == "hold":
            self.started.set()
            if not self.release.wait(15) or cancelled.is_set():
                raise UserCancelled()
        if keyword == "error":
            raise SearchError("Synthetischer Fehler.")
        if keyword == "absent":
            rows = ()
        else:
            rows = (
                SearchHit("synthetic.pdf", "/synthetic/synthetic.pdf", "", False, "pdf", 1024),
                SearchHit("synthetic", "/synthetic", "", True),
            )
        total = len(rows)
        size = self.config.page_size if size is None else size
        rows = rows[offset:offset + size]
        return SearchResults(SearchPage(rows, total, offset, size), (None,) * len(rows), keyword, mode)


def _wait_for(check, state):
    deadline = monotonic() + 10
    while not check() and monotonic() < deadline:
        wait_ms(10)
    if not check():
        raise AssertionError(f"Main window did not settle: {state}")


def main_window_texts():
    """Capture the normal UI using the demo service, temporary settings and no NAS."""
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    states = {}
    with TemporaryDirectory() as directory, patch.dict(os.environ, {"SDS_WORDLISTS_OFFLINE": "1"}):
        folder = Path(directory)
        config = Config(dsm_url="https://nas.example.invalid", username="tester",
                        history_enabled=False, spelling_enabled=False, page_size=10)
        layout = QSettings(str(folder / "layout.ini"), QSettings.Format.IniFormat)
        layout.setValue("preview_visible", False)
        service = SnapshotService(config)
        window = MainWindow(config, SettingsStore(folder / "settings.json"), service=service,
                            demo=True, layout_settings=layout, tool_catalog=FakeToolCatalog())
        window.setFont(QFont("Sans Serif", 10))
        related = window.search_flow_part.related

        def capture(name, root=window):
            wait_ms(0)
            texts = widget_texts(root, replacements=((directory, "[path]"),))
            if not texts:
                raise AssertionError(f"No visible text captured: {name}")
            states[name] = texts

        def connection(text, expected):
            # The demo service stays in place. Allow the real connection presenter
            # to render these simulated session states without its demo override.
            with patch.object(window._runtime, "demo", False):
                window.set_connection_status(text)
            if window.connection.presentation.state != expected:
                raise AssertionError(f"Unexpected connection state: {expected}")

        def search(word, *, wait=True):
            window.search_input.setText(word)
            window.start_search()
            if wait:
                _wait_for(lambda: not window.jobs and not window.search_running()
                          and not related.spellings_pending(), word)

        try:
            window.setFixedSize(1400, 850)
            window.show()
            window.filter_button.setChecked(False)
            window.transfers.refresh()
            capture("demo")

            connection("Anmeldung erforderlich", "signed_out")
            capture("signed_out")
            connection("Verbunden", "connected")
            capture("signed_in")

            search("")
            if not window.status.isVisible():
                raise AssertionError("The empty search did not display guidance")
            capture("empty_search")

            search("hold", wait=False)
            _wait_for(service.started.is_set, "search_running")
            if not window.search_running():
                raise AssertionError("The worker is not running")
            capture("search_running")
            window.search_button.click()
            service.release.set()
            _wait_for(lambda: not window.jobs and window.search_aborted, "search_aborted")
            capture("search_aborted")

            search("synthetic")
            if window.model.rowCount() != 2 or not window.loaded_completely():
                raise AssertionError("The demo search did not load both results")
            capture("results")
            window.table.setCurrentIndex(window.proxy.index(0, 0))
            hit, route = window.selected()
            menu = window.result_context_menu(hit, route)
            try:
                capture("result_context_menu", menu)
            finally:
                menu.deleteLater()
            capture("sort_menu", window.sort_menu.menu)

            connection("DSM nicht erreichbar", "error")
            if not window.search_flow_part.offline or not window.model.rows:
                raise AssertionError("The offline state did not retain the results")
            capture("offline")
            connection("Verbunden", "connected")

            search("absent")
            if window.model.rowCount() or not window.loaded_completely():
                raise AssertionError("The empty response was not applied")
            capture("no_results")

            search("error")
            if not window.search_flow_part.search_progress.universal_error:
                raise AssertionError("The search failure was not presented")
            capture("search_error")

            window.expand_check.setChecked(False)
            window.search_input.setText("Rechung")
            related.meant_state()["candidates"]["rechung"] = ("Rechnung",)
            related.replace_in_field(0, len("Rechung"), "Rechnung", "Rechung")
            if not window.search_input.changed_marks():
                raise AssertionError("The spelling correction was not marked")
            capture("spelling_correction")
            menu = related.field_word_menu(0, len("Rechnung"))
            menu.popup(window.search_input.mapToGlobal(QPoint(0, window.search_input.height())))
            try:
                # QWidgetAction captions become visible only when the menu opens.
                capture("spelling_menu", menu)
            finally:
                menu.hide()
        finally:
            service.release.set()
            window.close()
            _wait_for(lambda: getattr(window, "_close_ready", False), "close")
            window.deleteLater()
            wait_ms(0)
    return states


class MainWindowTextTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_german_main_window_texts_are_unchanged(self):
        with i18n.using_language(self.app, "de"):
            actual = main_window_texts()
        expected = json.loads(BASELINE.read_text(encoding="utf-8"))
        self.assertEqual(actual.keys(), expected.keys())
        for state, reference in expected.items():
            with self.subTest(state=state):
                observed = actual[state]
                differences = {key: (reference.get(key), observed.get(key))
                               for key in sorted(reference.keys() | observed.keys())
                               if reference.get(key) != observed.get(key)}
                self.assertEqual(differences, {})


if __name__ == "__main__":
    unittest.main()
