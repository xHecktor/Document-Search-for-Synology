"""Synthetic main-window states shared by the test suite and the test run."""

import json
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic

from PySide6.QtCore import QPoint, QRect, QSettings
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from .config.settings import Config, SettingsStore
from .errors import SearchError, UserCancelled
from .external_tools import ToolInfo
from .search.models import SearchHit, SearchPage
from .search.service import SearchResults
from .test_run_wait import wait_ms
from .text_snapshot import isolated, widget_texts
from .ui.demo import DemoService
from .ui.main_window import MainWindow
from .ui.result_paint_metrics import unmeasured_views
from .ui.theme import apply_application_style


BASELINE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "texts_de" / "main_window.json"


class SnapshotToolCatalog:
    factories = {}

    def quick_info(self, identifier):
        return ToolInfo(identifier)

    def info(self, identifier, event):
        return self.quick_info(identifier)


def german_reference():
    return json.loads(BASELINE.read_text(encoding="utf-8"))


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


@contextmanager
def _quiet_failures():
    """Keep the synthetic search error out of the real diagnostics (log, RECENT_ERRORS).

    The test run counts a ``failure`` event during a step as a surface error. The search
    worker reports through its own imported name, so both references are replaced.
    """
    from . import diagnostics
    from .ui import workers

    previous = diagnostics.failure, workers.failure

    def ignore(kind, exc, **values):
        return None

    diagnostics.failure = workers.failure = ignore
    try:
        yield
    finally:
        diagnostics.failure, workers.failure = previous


def _wait_for(check, state):
    deadline = monotonic() + 10
    while not check() and monotonic() < deadline:
        wait_ms(10)
    if not check():
        raise AssertionError(f"Main window did not settle: {state}")


def _rows_placed(menu):
    from PySide6.QtWidgets import QLabel

    return all(menu.rect().contains(label.rect().translated(label.mapTo(menu, QPoint())))
               for label in menu.findChildren(QLabel) if label.isVisibleTo(menu))


# The frame keeps saved layout values, installed programs and the network out of the snapshot.
@isolated()
def main_window_texts(*, inspect=None):
    """Capture the normal UI using the demo service, temporary settings and no NAS."""
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    states = {}
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        config = Config(dsm_url="https://nas.example.invalid", username="tester",
                        history_enabled=False, spelling_enabled=False, page_size=10)
        layout = QSettings(str(folder / "layout.ini"), QSettings.Format.IniFormat)
        layout.setValue("preview_visible", False)
        service = SnapshotService(config)
        with unmeasured_views():
            window = MainWindow(config, SettingsStore(folder / "settings.json"), service=service,
                                demo=True, layout_settings=layout, tool_catalog=SnapshotToolCatalog(),
                                initial_screen_area=QRect(0, 0, 800, 800))
        window.setFont(QFont("Sans Serif", 10))
        related = window.search_flow_part.related

        def capture(name, root=window, *, settle=True):
            if settle:
                wait_ms(0)
            if inspect is not None:
                inspect(name, root)
            texts = widget_texts(root, replacements=((directory, "[path]"),))
            if not texts:
                raise AssertionError(f"No visible text captured: {name}")
            states[name] = texts

        def connection(text, expected):
            # The demo service stays in place. Allow the real connection presenter
            # to render these simulated session states without its demo override.
            window._runtime.demo = False
            try:
                window.set_connection_status(text)
            finally:
                window._runtime.demo = True
            if window.connection.presentation.state != expected:
                raise AssertionError(f"Unexpected connection state: {expected}")

        def search(word, *, wait=True):
            window.search_input.setText(word)
            window.start_search()
            if wait:
                _wait_for(lambda: not window.jobs and not window.search_running()
                          and not related.spellings_pending(), word)

        # The synthetic search error stays out of the real diagnostics until the window is closed:
        # the failed first page schedules a follow-up fetch that can fail after the search seems settled.
        quiet = ExitStack()
        try:
            window.setFixedSize(1400, 850)
            window.show()
            window.filter_button.setChecked(False)
            window.transfers.refresh()
            capture("demo")

            connection("signed_out", "signed_out")
            capture("signed_out")
            connection("connected", "connected")
            capture("signed_in")

            search("")
            if not window.status.isVisible():
                raise AssertionError("The empty search did not display guidance")
            capture("empty_search")

            search("hold", wait=False)
            if not service.started.wait(5):
                raise AssertionError("The search worker did not start")
            if not window.search_running():
                raise AssertionError("The worker is not running")
            capture("search_running", settle=False)
            window.search_button.click()
            service.release.set()
            _wait_for(lambda: not window.jobs and window.search_aborted, "search_aborted")
            capture("search_aborted")

            search("synthetic")
            if window.model.rowCount() != 2 or not window.loaded_completely():
                raise AssertionError("The demo search did not load both results")
            window.prepare_query()
            capture("results")
            window.table.setCurrentIndex(window.proxy.index(0, 0))
            hit, route = window.selected()
            menu = window.result_context_menu(hit, route)
            try:
                capture("result_context_menu", menu)
            finally:
                menu.deleteLater()
            capture("sort_menu", window.sort_menu.menu)

            connection("offline", "error")
            if not window.search_flow_part.offline or not window.model.rows:
                raise AssertionError("The offline state did not retain the results")
            wait_ms(0)
            window.search_flow_part.show_offline()
            capture("offline", settle=False)
            connection("connected", "connected")

            search("absent")
            if window.model.rowCount() or not window.loaded_completely():
                raise AssertionError("The empty response was not applied")
            capture("no_results")

            quiet.enter_context(_quiet_failures())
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
                # QWidgetAction captions become visible only when the menu opens; Windows places them a moment later.
                with suppress(AssertionError):
                    _wait_for(lambda: _rows_placed(menu), "spelling menu")
                capture("spelling_menu", menu)
            finally:
                menu.hide()
        finally:
            service.release.set()
            with quiet:
                window.close()
                _wait_for(lambda: getattr(window, "_close_ready", False), "close")
                window.deleteLater()
                wait_ms(0)
    return states


def measured_main_window():
    from .test_run_44_43_a import measure_snapshot

    return measure_snapshot(main_window_texts, pseudo_defects)


# User input, names and the symbols embedded in the word line are data.
_SAMPLE_VALUES = {"English", "Deutsch", "tester", "hold", "error", "Rechnung", "Rechnung +1  ￼", "?"}


def pseudo_defects(states):
    from .test_run_preview_texts import pseudo_defects as check_brackets

    def text_to_check(state, key, text):
        if state == "spelling_correction" and key.endswith("/_WordLink.tooltip"):
            # The words are test input. The connector between them is interface text.
            return text.removeprefix("Rechnung").removesuffix("Rechung")
        return text.removeprefix("Rechung\t")

    return check_brackets({
        state: {key: text_to_check(state, key, text) for key, text in values.items()
                if text not in _SAMPLE_VALUES}
        for state, values in states.items()
    })
