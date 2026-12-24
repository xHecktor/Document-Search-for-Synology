"""Synthetic states of the remaining windows for tests and the test run.

Covers file actions (success, errors, questions), the photo map with and without places,
the photo filters, the keyboard shortcuts, the license information, closing the main
window, the deferred dialog shell, the start screen and the availability choices.

Every value is invented: no NAS, no network, no installed program and no user settings
are read. Background work runs in the GUI thread when the snapshot asks for it; message
dialogs are recorded instead of shown; programs and downloads are not started or
written. Synthetic errors do not reach the diagnostics.
"""

from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace

from PySide6.QtCore import QObject, QRect, QSettings, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QDialog, QLabel, QMainWindow, QTableWidget, QVBoxLayout, QWidget,
)

from .text_snapshot import isolated, normalized, widget_texts
from .testlauf_wait import wait_ms
from .ui.kit import Button
from .ui.theme import apply_application_style


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
BASELINE = FIXTURES / "texte_de" / "rest_b.json"
NAS = "https://nas.example:5001"
MEGABYTE = 1024 * 1024
PLACES = ("Beispielland", "Beispielland · Beispielregion", "Beispielland · Beispielregion · Beispielstadt",
          "Beispielland · Beispielregion · Beispielort", "Beispielland · Beispielregion · Beispielstraße",
          "Musterland", "Musterland · Musterregion", "Musterland · Musterregion · Musterstadt",
          "Musterland · Musterregion · Musterhausen")


def german_reference():
    return json.loads(BASELINE.read_text(encoding="utf-8"))


@contextmanager
def _swap(target, name, value):
    """Replace one attribute for the duration of a capture (no unittest in the Windows build)."""
    previous = getattr(target, name)
    setattr(target, name, value)
    try:
        yield
    finally:
        setattr(target, name, previous)


@contextmanager
def _owned(own, window):
    """Register a window with the current test-run step while it is shown (see testlauf_ocr_texts)."""
    release = own(window) if own is not None else None
    try:
        yield window
    finally:
        if release is not None:
            release()


@contextmanager
def _quiet_failures():
    """Keep synthetic errors out of the real diagnostics (log, RECENT_ERRORS)."""
    from . import diagnostics
    from .ui import workers

    def ignore(kind, exc, **values):
        return None

    with _swap(diagnostics, "failure", ignore), _swap(workers, "failure", ignore):
        yield


def _segment(value):
    return re.sub(r"[/%.~\[\]]", lambda match: f"%{ord(match[0]):03d}", str(value))


def _table_items(root, texts):
    """Cells of visible tables are visible text the widget collector leaves out."""
    for table in root.findChildren(QTableWidget):
        if not table.isVisibleTo(root):
            continue
        name = _segment(table.objectName() or type(table).__name__)
        for row in range(table.rowCount()):
            for column in range(table.columnCount()):
                item = table.item(row, column)
                if item is not None and item.text().strip():
                    texts[f"{name}.item[{row}][{column}]"] = normalized(item.text())


# ----- file actions ---------------------------------------------------------------------------


class _Drive:
    """Queue file tasks like the drive controller; ``flush`` runs them in the GUI thread."""

    def __init__(self, window):
        self.window = window
        self.jobs = []
        self.running = False
        self.opened = []

    def action(self, kind, operation, ready, *, pool=None, finished=None):
        task = SimpleNamespace(identifier=len(self.jobs) + 100, cancelled=threading.Event(), kind=kind)
        self.jobs.append((task, operation, ready, finished))
        return task

    def flush(self, rounds=6):
        from .errors import SearchError

        for _ in range(rounds):
            jobs, self.jobs = self.jobs, []
            for task, operation, ready, finished in jobs:
                try:
                    value = operation(task.cancelled)
                except SearchError as error:
                    # As ui.workers.Task: the controller shows the error text.
                    self.show_error(str(error))
                else:
                    ready(value)
                finally:
                    if finished is not None:
                        finished()

    def show_error(self, text):
        self.window.status.setText(text)
        self.window.status.show()

    def file_station(self, hit):
        self.opened.append(("file_station", hit.share_path))

    def folder(self, hit):
        self.opened.append(("folder", hit.share_path))


class _Preview(QLabel):
    """Preview stand-in: messages are shown as its text."""

    storage_hit = None

    def show_message(self, text, state=None):
        self.setText(text)

    def set_online(self, *args, **kwargs):
        pass

    def set_state(self, state):
        pass

    def show_details(self, *args):
        pass

    def show_preview(self, *args):
        pass

    def update_availability(self, route):
        pass


class _Model(QObject):
    dataChanged = Signal(object, object)

    def __init__(self):
        super().__init__()
        self.rows = []

    def columnCount(self):
        return 1


class _Service:
    """An invented NAS: routes, sizes and program starts are answered locally."""

    def __init__(self, config, folder):
        from .drive.paths import Availability, ResolvedPath

        self.config = config
        self.folder = folder
        self.transfer_manager = None
        self.network_home = False
        self.space = None
        self.confirmed = False
        self.local_folder = True
        cached = folder / "synthetic-cache.pdf"
        cached.write_bytes(b"%PDF-1.4 synthetic")
        self.routes = {
            "/synthetic/cached.pdf": ResolvedPath(str(cached), True, Availability.CACHED),
            "/synthetic/share.pdf": ResolvedPath(r"\\nas.example\synthetic\share.pdf", False, None),
        }
        self.obtained = None
        self.sizes = {}

    def route(self, hit, cancelled=None):
        route = self.routes.get(hit.share_path)
        from .drive.paths import Availability
        return route if route is not None and route.availability == Availability.CACHED else None

    def file_route(self, hit):
        from .errors import ConfigurationError

        route = self.routes.get(hit.share_path)
        if route is None:
            raise ConfigurationError("synthetic")
        return route

    def cached_file(self, hit, cancelled):
        return None

    def file_station(self, cancelled):
        return SimpleNamespace(info=lambda path: SimpleNamespace(size=self.sizes.get(path)))

    def preview_confirmed(self, hit):
        return self.confirmed

    def cache_capacity(self, size):
        return self.space

    def obtain_file(self, hit, cancelled, **options):
        return self.obtained if self.obtained is not None else self.routes.get(hit.share_path)

    def open(self, hit, containing_folder=False):
        from .errors import ConfigurationError

        if not self.local_folder:
            raise ConfigurationError("synthetic")

    def startfile(self, path):
        pass

    def reveal_files(self, paths):
        pass

    resolver = SimpleNamespace(local=(), smb=(), invalidate_metadata=lambda: None)


class _FileHost(QMainWindow):
    """Main-window stand-in with the attributes file actions use."""

    def __init__(self, config, service):
        super().__init__()
        self.setObjectName("fileActions")
        self.config = config
        self.service = service
        self.demo = False
        self.closing = False
        self.query_generation = 0
        self.preview_id = None
        self.action_id = None
        self.jobs = {}
        self.current = None
        central = QWidget(self)
        layout = QVBoxLayout(central)
        self.status = QLabel(central)
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.preview = _Preview(central)
        self.preview.setObjectName("preview")
        self.preview.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addWidget(self.preview)
        layout.addStretch(1)
        self.setCentralWidget(central)
        self.preview_button = Button('', parent=self)
        self.preview_button.setCheckable(True)
        self.preview_button.hide()
        self.cancel_button = Button('', parent=self)
        self.cancel_button.hide()
        self.preview_timer = QTimer(self)
        self.drive = _Drive(self)
        self.transfers = SimpleNamespace(manager=SimpleNamespace(maximum=3), request=lambda hits: None)
        self.activity = SimpleNamespace(record=lambda *args, **values: None)
        self.open_preview = SimpleNamespace(hit=None, opened=lambda identifier: None,
                                            remember=lambda identifier, hit: None)
        self.model = _Model()
        self.search_input = SimpleNamespace(text=lambda: "synthetic")

    def selected(self):
        return self.current, None

    def update_load_controls(self):
        pass

    def refresh_facets(self):
        pass

    def reset(self):
        # The status line stays shown as in the main window; an empty text is not captured.
        self.status.clear()
        self.status.show()
        self.preview.clear()


class _Prompts:
    """Message dialogs: texts recorded, answers given."""

    def __init__(self, capture):
        self.capture = capture
        self.answers = []
        self.count = 0

    def message(self, dialog):
        from .ui.message_dialog import StandardButton

        self.count += 1
        self.capture(f"file_prompt_{self.count}", dialog, show=True)
        answer = self.answers.pop(0) if self.answers else None
        dialog.chosen = answer if answer is not None else StandardButton.Cancel
        return QDialog.DialogCode.Accepted if answer is not None else QDialog.DialogCode.Rejected


def _file_action_states(capture, directory):
    from . import downloads, external
    from .config.settings import Config
    from .drive.paths import Availability, ResolvedPath
    from .search.models import SearchHit
    from .ui import message_dialog
    from .ui.file_actions import FileActions
    from .ui.message_dialog import StandardButton

    folder = Path(directory)
    config = Config(dsm_url=NAS, username="synthetic", open_online_external_mb=1, open_smb_external_mb=1)
    service = _Service(config, folder)
    host = _FileHost(config, service)
    actions = FileActions(host)
    prompts = _Prompts(capture)
    big = 5 * MEGABYTE

    def hit(path, *, size=big, is_dir=False, readable=True):
        return SearchHit(path.rsplit("/", 1)[-1], path, "/volume1" + path, is_dir, "" if is_dir else "pdf",
                         None if is_dir else size, readable=readable)

    online = hit("/synthetic/online.pdf")
    share = hit("/synthetic/share.pdf")
    cached = hit("/synthetic/cached.pdf", size=18)
    folder_hit = hit("/synthetic/Ordner", is_dir=True)

    def state(name):
        capture(name, host)
        host.reset()

    with ExitStack() as stack:
        stack.enter_context(_swap(message_dialog.MessageDialog, "exec", lambda dialog: prompts.message(dialog)))
        stack.enter_context(_swap(external, "open_file", lambda path, starter=None: None))
        stack.enter_context(_swap(external, "reveal", lambda paths, starter=None: None))
        target = folder / "Downloads"
        stack.enter_context(_swap(downloads, "destination_folder", lambda config: target))
        stack.enter_context(_swap(downloads, "copy_to_downloads",
                                  lambda path, destination, name, cancelled: str(destination / name)))
        host.resize(900, 420)
        host.show()
        wait_ms(0)

        # Not readable; already pending; too many tasks.
        actions.act(hit("/synthetic/locked.pdf", readable=False))
        state("file_not_readable")
        host.current = online
        actions.act(online)
        state("file_checking")
        actions.act(online)
        state("file_already_pending")
        actions.pending_actions.update({("synthetic", index): object() for index in range(3)})
        actions.act(cached)
        state("file_too_many")
        actions.pending_actions.clear()
        host.drive.jobs.clear()

        # Download over the network: question with File Station, then File Station or cancel.
        prompts.answers = [StandardButton.No]
        actions.act(online)
        host.drive.flush()
        state("file_file_station")
        prompts.answers = [None]
        actions.act(online)
        host.drive.flush()
        state("file_cancelled")

        # Network share: question; opening succeeds.
        prompts.answers = [StandardButton.Yes]
        actions.act(share)
        host.drive.flush()
        state("file_opened")

        # Copy in the app cache: no question, opened with the copy notice.
        actions.act(cached)
        host.drive.flush()
        state("file_opened_copy")

        # Preview with a full cache: question, cancelled.
        service.space = SimpleNamespace(needs_confirmation=True, incoming=big, used=90 * MEGABYTE,
                                        maximum=100 * MEGABYTE, removable=12 * MEGABYTE)
        prompts.answers = [None]
        actions.act(online, "preview")
        host.drive.flush()
        state("file_preview_cancelled")
        service.space = SimpleNamespace(needs_confirmation=True, incoming=None, used=90 * MEGABYTE,
                                        maximum=100 * MEGABYTE, removable=12 * MEGABYTE)
        prompts.answers = [None]
        host.current = hit("/synthetic/unknown.pdf", size=None)
        actions.act(host.current, "preview")
        host.drive.flush()
        state("file_preview_unknown_size")
        service.space = None

        # Limits: preview limit and download limit.
        service.sizes["/synthetic/large.pdf"] = 4096 * MEGABYTE
        host.current = hit("/synthetic/large.pdf", size=4096 * MEGABYTE)
        actions.act(host.current, "preview")
        host.drive.flush()
        state("file_preview_limit")
        host.current = online
        service.confirmed = True
        service.sizes["/synthetic/huge.pdf"] = 4096 * MEGABYTE
        actions.act(hit("/synthetic/huge.pdf", size=4096 * MEGABYTE))
        host.drive.flush()
        state("file_download_limit")
        service.confirmed = False

        # No checked route when the file is obtained.
        actions.perform(share, "open", service.routes["/synthetic/share.pdf"])
        with _swap(service, "obtain_file", lambda hit, cancelled, **options: None):
            host.drive.flush()
        state("file_no_route")

        # Folder without drive letter: shown in File Station; folders opened locally or in File Station.
        actions.act(online, "folder")
        host.drive.flush()
        state("file_folder_file_station")
        actions.act(folder_hit)
        host.drive.flush()
        state("folder_opened")
        service.local_folder = False
        actions.act(folder_hit)
        host.drive.flush()
        state("folder_file_station")
        service.local_folder = True

        # Download into the downloads folder: saved, with "Show in folder".
        actions.perform(cached, "download", service.routes["/synthetic/cached.pdf"])
        host.drive.flush()
        capture("file_downloaded", host)
        host.reset()
        actions.show_folder.hide()

        # Two files at once (question text for several files with unknown sizes).
        from .ui.open_confirmation import confirm_remote_open
        prompts.answers = [None]
        confirm_remote_open(host, (online, share), big, 1)
        prompts.answers = [None]
        confirm_remote_open(host, (online,), 0, 1)
        host.close()
        host.deleteLater()
        wait_ms(0)


# ----- photo filters and places ---------------------------------------------------------------


class _Panel(QWidget):
    """Result filter panel stand-in for the Photos section."""

    def __init__(self):
        super().__init__()
        from .search.result_filters import ResultFilters

        self.current = ResultFilters()
        self.restoring = False
        self.notified = 0

    def notify(self, *args):
        self.notified += 1

    def sync_photo_facets(self):
        pass

    def choose_photo_group(self, key):
        pass


def _photo_filter_states(capture):
    from .ui.photo_filters import add_local_photos_section, photo_filter_form
    from .ui.photo_places import PhotoPlaceChoices

    values = SimpleNamespace(photo_tag="Urlaub", photo_place="Beispielstadt", photo_person="Erika")
    host = QWidget()
    host.setObjectName("photoFilters")
    layout = QVBoxLayout(host)
    form, fields = photo_filter_form(values, label_width=90)
    layout.addWidget(form)
    form_places, _ = photo_filter_form(values, label_width=90, place_options=("Beispielstadt", "Musterstadt"))
    layout.addWidget(form_places)
    panel = _Panel()
    add_local_photos_section(panel, layout)
    panel.photos_section.show()
    host.resize(420, 760)
    host.show()
    wait_ms(0)
    capture("photo_filters_collapsed", host)
    panel.photos_section.set_expanded(True)
    wait_ms(0)
    capture("photo_filters_expanded", host)
    host.close()
    host.deleteLater()

    choices = PhotoPlaceChoices()
    choices.setObjectName("photoPlaces")
    choices.resize(320, 420)
    choices.show()
    choices.sync({PLACES[0]: 2, PLACES[5]: 1}, ())
    while choices._pending:
        choices.add_rows()
    capture("photo_places_few", choices)
    choices.sync({place: index + 1 for index, place in enumerate(PLACES)}, (PLACES[2],))
    while choices._pending:
        choices.add_rows()
    choices._row_timer.stop()
    capture("photo_places_many", choices)
    choices.close()
    choices.deleteLater()


# ----- photo map and closing the main window --------------------------------------------------


def _map_and_close_states(capture, own, capture_values):
    from .config.settings import Config, SettingsStore
    from .testlauf_main_window_texts import SnapshotService, SnapshotToolCatalog, _wait_for
    from .ui import photo_map
    from .ui.main_window import MainWindow
    from .ui.result_paint_metrics import unmeasured_views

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
        try:
            window.setFixedSize(1400, 850)
            window.show()
            window.search_input.setText("synthetic")
            window.start_search()
            _wait_for(lambda: not window.jobs and not window.search_running()
                      and not related.spellings_pending(), "synthetic")

            class FailingService:
                def __init__(self):
                    capture("map_loading", window.tiles.photo_map)
                    raise OSError("synthetic")

            # Texts of the map page (map.js), with sample numbers and a sample photo name.
            samples = {"place_guessed": ("synthetic.jpg",), "group_guessed": (3, 12), "loading_total": (3, 12)}
            texts = {}
            for key, value in photo_map.web_texts().items():
                if key == "lang":
                    continue
                for index, sample in enumerate(samples.get(key, (3,)), 1):
                    value = value.replace(f"%{index}", str(sample))
                texts[f"map.{key}"] = normalized(value)
            texts["map.without_location_count"] = normalized(photo_map.without_location_text(3))
            capture_values("map_texts", texts)
            # Without WebView2 (every system but Windows): a notice instead of the map.
            with _swap(photo_map, "embedded_map_available", lambda: False):
                window.set_result_view("map")
                wait_ms(0)
                pm = window.tiles.photo_map
                capture("map_unavailable", pm)
                pm.empty_list.show()
                pm.empty_list.raise_()
                capture("map_no_results", pm.empty_list)
                pm.empty_list.hide()
            # Windows without the Qt Quick module; loading; loading failed.
            pm.service = pm.webview = None
            with _swap(photo_map, "embedded_map_available", lambda: True):
                saved = sys.modules.get("PySide6.QtQuick")
                sys.modules["PySide6.QtQuick"] = None
                try:
                    pm.start()
                finally:
                    if saved is None:
                        sys.modules.pop("PySide6.QtQuick", None)
                    else:
                        sys.modules["PySide6.QtQuick"] = saved
                capture("map_without_quick", pm)
                try:
                    import PySide6.QtQuick  # noqa: F401
                except ImportError:
                    pass
                else:
                    with _swap(photo_map, "PhotoMapService", FailingService):
                        pm.start()
                    capture("map_failed", pm)
            pm.load_timer.stop()
            with _swap(photo_map, "embedded_map_available", lambda: False):
                pm.toggle_detached()
                wait_ms(0)
                detached = pm.detached
                if detached is not None:
                    with _owned(own, detached):
                        capture("map_detached", detached)
                        detached.close()
                        wait_ms(0)
                window.set_result_view("compact")
            wait_ms(0)
        finally:
            window.close()
            capture("closing", window.status)
            window.close()
            capture("closing_again", window.status)
            _wait_for(lambda: getattr(window, "_close_ready", False), "close")
            window.deleteLater()
            wait_ms(0)


# ----- single windows -------------------------------------------------------------------------


class _Dictionary:
    """An installed dictionary with invented license data."""

    def __init__(self, folder):
        self.base_path = folder / "openthesaurus" / "openthesaurus.sqlite"
        self.license_path = folder / "openthesaurus" / "LICENSE.txt"
        self.license_path.parent.mkdir(parents=True, exist_ok=True)
        self.license_path.write_text("Synthetic license", encoding="utf-8")
        self.wikdict = SimpleNamespace(metadata=lambda code: ("2026-03-05", "CC BY-SA 4.0", "wikdict.example"))
        self.mythes = [SimpleNamespace(language="de-CH", license_text=lambda: "")]

    def translation_languages(self):
        return ("en",)


def _single_window_states(capture, own, directory):
    from .ui import keyboard_help
    from .ui.availability_choices import AvailabilityChoices
    from .ui.deferred_dialog import DeferredContents
    from .ui.license_information import LicenseInformation
    from .ui.splitter import KeyboardSplitter

    dialog = keyboard_help.dialog()
    with _owned(own, dialog):
        dialog.show()
        wait_ms(0)
        capture("keyboard_help", dialog)
        dialog.reject()
    dialog.deleteLater()

    for name, dictionary in (("licenses", None), ("licenses_dictionary", _Dictionary(Path(directory)))):
        dialog = LicenseInformation(None, dictionary=dictionary)
        with _owned(own, dialog):
            dialog.show()
            # The texts of license files are not part of the snapshot: show the tabs the app writes itself,
            # found by their contents in every language.
            tabs = {}
            for index in range(dialog.tabs.count()):
                content = dialog.tabs.widget(index).toPlainText()
                if "ghostpdl-downloads" in content:
                    tabs[name] = index
                elif "wikdict.example" in content:
                    tabs[f"{name}_wikdict"] = index
                elif dictionary is not None and "de-CH" in dialog.tabs.tabText(index):
                    tabs[f"{name}_libreoffice"] = index
            for state, index in sorted(tabs.items()):
                dialog.tabs.setCurrentIndex(index)
                wait_ms(0)
                capture(state, dialog)
            dialog.close()
        dialog.deleteLater()

    class Deferred(DeferredContents, QDialog):
        def __init__(self, fail):
            super().__init__()
            self.setObjectName("deferred")
            self.setWindowTitle("Synthetic")
            QVBoxLayout(self)
            self.fail = fail
            self.start_contents(self.steps())
            # Contents are built when the snapshot asks, not by the paint timer.
            self._contents_scheduled = True
            self.resize(420, 200)

        def steps(self):
            yield
            if self.fail:
                raise OSError("synthetic")
            self.layout().addWidget(QLabel("Synthetic", self))

    for fail in (False, True):
        dialog = Deferred(fail)
        with _owned(own, dialog):
            dialog.show()
            wait_ms(0)
            if not fail:
                capture("deferred_loading", dialog)
            dialog.advance_contents()
            if fail:
                try:
                    dialog.advance_contents()
                except OSError:
                    pass
                capture("deferred_failed", dialog)
            dialog.close()
        dialog.deleteLater()

    host = QWidget()
    host.setObjectName("availability")
    layout = QVBoxLayout(host)
    choices = AvailabilityChoices(host)
    layout.addWidget(choices)
    splitter = KeyboardSplitter(host)
    splitter.addWidget(QWidget())
    splitter.addWidget(QWidget())
    layout.addWidget(splitter)
    host.resize(380, 420)
    host.show()
    choices.set_values(("synology_pinned", "local_available"))
    choices.set_stale_counts({"synology_pinned": 3})
    wait_ms(0)
    capture("availability", host)
    host.close()
    host.deleteLater()


def _start_screen_states(capture, own):
    from . import __version__
    from .ui.splash_window import SplashWindow

    app = QApplication.instance()
    icon = app.windowIcon()
    with _swap(app, "quit", lambda: None):
        screen = SplashWindow(app, None, version=__version__)
    app.setWindowIcon(icon)
    screen.screen._now = lambda: 100.0
    with _owned(own, screen.screen):
        screen.screen.show()
        wait_ms(0)
        capture("start_screen", screen.screen)
        for key, state in (("load", "laden"), ("settings", "einstellungen"), ("window", "fenster")):
            screen.line(f"step {key}")
            capture(f"start_screen_{state}", screen.screen)  # names of the German reference texts
        screen.times = {"version": "0.0.1"}
        screen.line(f"version {__version__}")
        capture("start_screen_updated", screen.screen)
        screen.screen.close()
    screen.screen.deleteLater()
    # Settings of an earlier version are taken over: the settings step has its own text.
    with _swap(app, "quit", lambda: None):
        screen = SplashWindow(app, None, version=__version__)
    app.setWindowIcon(icon)
    screen.screen._now = lambda: 100.0
    with _owned(own, screen.screen):
        screen.screen.show()
        screen.line("step settings take_over")
        capture("start_screen_migration", screen.screen)
        screen.screen.close()
    screen.screen.deleteLater()


@isolated()
def rest_b_texts(*, inspect=None, own=None):
    """Exercise the remaining windows with synthetic values and isolated settings.

    ``own`` registers each shown window with a test-run runner, see ``_owned``.
    """
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    states = {}

    def capture(name, root, show=False):
        if show:
            # Recorded prompts are shown for the capture only; they belong to the test-run step.
            with _owned(own, root):
                root.show()
                wait_ms(0)
                record(name, root)
                root.hide()
            return
        record(name, root)

    def record(name, root):
        app.processEvents()
        wait_ms(0)
        if inspect is not None and root.isWindow():
            inspect(name, root)
        texts = widget_texts(root, replacements=((directory, "[path]"),))
        _table_items(root, texts)
        if not texts:
            raise AssertionError(f"No visible text captured: {name}")
        states[name] = texts

    with TemporaryDirectory() as directory, ExitStack() as stack:
        stack.enter_context(_quiet_failures())
        _file_action_states(capture, directory)
        _photo_filter_states(capture)
        _single_window_states(capture, own, directory)
        _start_screen_states(capture, own)
        _map_and_close_states(capture, own, states.__setitem__)
        app.processEvents()
    return states


# Paths, names and values of the synthetic fixtures. Everything else must come
# from the catalogue: in the pseudo-language it is enclosed in brackets.
_FIXTURE_TEXT = re.compile(
    r"(?:\[[a-z ]+\]|\\\\[\w.\\ -]+|[A-Z]:\\?[\w.\\ -]*|/[\w/ .-]+|[\w-]+\.(?:pdf|txt)|"
    r"nas(?:-alias)?\.example(?:\.invalid)?|wikdict\.example|synthetic|Synthetic|tester|Erika|Urlaub|"
    r"Beispiel\w*|Muster\w*|Ordner|[\w-]+\.jpg|Document Search for Synology|CC BY-SA 4\.0|Synthetic license|"
    r"OpenThesaurus|WikDict|LibreOffice|Ghostscript|Hunspell|FrequencyWords|Photos|Synology|DSM|"
    r"F\d+|Alt|Return|Enter|Escape|Space|Tab|Down|\b[A-Z]\b|"
    r"https?://\S+|[\d\s/%,.:·—–×()\[\]+=-]+|→|➔|…|›)"
)
_BRACKETED = re.compile(r"\[[^\[\]]*\]")


def pseudo_defects(states):
    missing = {}
    for state, texts in states.items():
        for key, text in texts.items():
            if "ScrollLeftButton" in key or "ScrollRightButton" in key:
                continue  # Qt's own tab scroll buttons, translated by the Qt catalog
            remaining = text
            while _BRACKETED.search(remaining):
                remaining = _BRACKETED.sub("", remaining)
            remaining = _FIXTURE_TEXT.sub("", remaining)
            if remaining.strip(" :.;,·|=+−\n„“\"'"):
                missing[f"{state}/{key}"] = text
    return missing


def _settle(root, rounds=20):
    """Wait until a text change has finished resizing the window."""
    def sizes():
        return tuple((widget.width(), widget.height()) for widget in (root, *root.findChildren(QWidget)))

    before = None
    for _ in range(rounds):
        wait_ms(25)
        current = sizes()
        if current == before:
            return
        before = current


def measured_rest_b(*, own=None):
    from .testlauf_44_43_a import measure_dialog

    clipped = []
    geometry = {}
    outside = []
    scroll_content = 0

    def inspect(state, root):
        nonlocal scroll_content
        _settle(root)
        result = measure_dialog(root, include_geometry=True)
        geometry.update((f"{state}/{key}", value) for key, value in result["text_geometrie"].items())
        clipped.extend(f"{state}/{key}" for key in result["abgeschnitten_ohne_tooltip"])
        outside.extend(f"{state}/{key}" for key in result["ausserhalb"])
        scroll_content += result["ausserhalb_in_bildlaufbereichen"]

    states = rest_b_texts(inspect=inspect, own=own)
    return {
        "texte": states,
        "texte_ohne_klammern": pseudo_defects(states),
        "abgeschnitten_ohne_tooltip": clipped,
        "text_geometrie": geometry,
        "ausserhalb": outside,
        "ausserhalb_in_bildlaufbereichen": scroll_content,
    }
