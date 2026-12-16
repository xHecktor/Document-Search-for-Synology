"""Synthetic settings window shared by the test suite and Testlauf.

The snapshot covers the settings window with its navigation (side list and
compact picker) and the general, connection, search, Photos, files,
processing, programs and diagnosis pages, each with default and changed values,
invalid input with its message, the dictionary states (not loaded, ready,
outdated, loading), every processing choice, the diagnosis with an empty and a
filled error list, and the program path forms with their draft states. The
accounts and storage pages belong to another part of task 43 (D2a): only their
navigation entries are recorded. Every value is invented: no NAS, no network
and no real program is reached. Background jobs run synchronously with invented
answers, timers are stopped, and system values (processor, memory, browsers,
clock) are fixed. Message boxes, file dialogs and modal dialogs are recorded
instead of shown; non-modal windows are registered with the current Testlauf
step through ``own``.
"""

import os
from contextlib import ExitStack, contextmanager
from datetime import datetime
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from PySide6.QtCore import QLocale, QObject
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QWidget

from .testlauf_setup_tool_texts import (
    ERROR, URL, _Recorder, _cells, _owned, _path_replacements, _quiet_failures, _record_calls, _states, _swap,
    _window,
)
from .testlauf_wait import wait_ms
from .text_snapshot import isolated, normalized as widget_texts_normalized, widget_texts
from .ui.theme import apply_application_style


BASELINE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "texte_de" / "einstellungen.json"
# Fixed clock of the diagnosis page: 2026-03-05 12:00 local time.
NOW = datetime(2026, 3, 5, 12, 0)
LAST_SEARCH = datetime(2026, 3, 5, 11, 30).timestamp()
CONFIRMED = datetime(2026, 3, 5, 11, 45).timestamp()
BLOCKED = datetime(2026, 3, 4, 9, 15).timestamp()
# Invented machine: four cores and 16 GB of memory.
SPECS = (4, 16384)
SINGLE = (1, 4096)


def german_reference():
    return json.loads(BASELINE.read_text(encoding="utf-8"))


class _Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW if tz is None else NOW.astimezone(tz)


class _FileDialogs:
    """Record file dialogs (title, folder, filter) instead of showing them; every dialog is cancelled."""

    def __init__(self):
        self.calls = []

    def folder(self, parent, title="", folder="", *args, **kwargs):
        self.calls.append(dict(title=title))
        return ""

    def file(self, parent, title="", folder="", filters="", *args, **kwargs):
        self.calls.append(dict(title=title, filter=filters))
        return "", ""

    def take(self):
        calls, self.calls = self.calls, []
        return calls


class _Jobs:
    """Run widget jobs at once in the GUI thread, as the worker pool would deliver them.

    The callbacks of every kind are kept, so a state can also take the job's failure path."""

    def __init__(self):
        self.last = {}

    def __call__(self, widget, kind, work, callback, failed=None):
        import threading

        self.last[kind] = (callback, failed)
        task = SimpleNamespace(cancelled=threading.Event())
        try:
            value = work(task.cancelled)
        except Exception as error:  # noqa: BLE001 - the job's own error path
            if failed is not None:
                failed(str(error))
            return task
        callback(value)
        return task

    def fail(self, kind):
        callback, failed = self.last[kind]
        failed(ERROR)


JOBS = _Jobs()


class _Manager:
    """Invented session manager of the connection and diagnosis pages."""

    def __init__(self, state, *, blocked=False):
        self.state = state
        self.last_verified_at = CONFIRMED
        self.keepalive_blocked = dict(timestamp=BLOCKED) if blocked else None
        self.trial_active = self.signed_out = False
        self.clock = lambda: 0
        self.last_user_activity = 0

    def keepalive_interval(self, enabled=False):
        return None if self.keepalive_blocked else 300

    def keepalive_state(self):
        from .auth.manager import SessionManager

        return SessionManager.keepalive_state(self)

    def retry_keepalive(self):
        return None


class _NasStub:
    """The NAS list of the connection page belongs to task 43 D2a."""

    def __init__(self, dialog, layout, advanced):
        self.devices = {}

    def check(self):
        return None

    def changes(self):
        return {}


class _CredentialStub(QWidget):
    """The sign-in panel of the connection page belongs to task 43 D2a."""

    def __init__(self, *args, **kwargs):
        super().__init__()
        self.loaded = True
        self.active = None

    def build_steps(self):
        return iter(())

    def reload(self):
        return None


# The frame keeps saved layout values, installed programs and the network out of the snapshot.
@isolated()
def settings_texts(*, inspect=None, own=None):
    """Capture the settings window in its main states without a NAS."""
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    states = {}
    previous_font = app.font()
    app.setFont(QFont("Sans Serif", 10))
    try:
        with TemporaryDirectory() as directory, _quiet_failures():
            _capture(states, Path(directory), inspect, own)
    finally:
        app.setFont(previous_font)
    return states


def _capture(states, folder, inspect, own):
    from . import diagnostics
    from .data_paths import acceptance, laboratory
    from .drive import browser_profiles
    from .ocr import capacity, timing
    from .ui import credential_panel, deferred, message_dialog, settings_diagnosis, settings_dictionaries
    from .ui import settings_nas
    from .ui.kit import widgets as kit_widgets
    from .updates import ROOT

    # Paths below the snapshot folder read the same on every system ("[path]/logs").
    replacements = ((str(laboratory()), "[labor]"), (str(acceptance()), "[abnahme]"),
                    *(((str(folder) + "\\" + name, "[path]/" + name) for name in ("logs", "OpenThesaurus.txt"))
                      if os.sep == "\\" else ()),
                    (str(folder), "[path]"), (str(ROOT), "[root]"), *_path_replacements())
    recorder = _Recorder(replacements, own)
    files = _FileDialogs()

    def capture(name, root, *, extra=None, keep=None):
        # Widget creation, font matching and wrapped rows settle in queued layout passes.
        wait_ms(25)
        if inspect is not None:
            inspect(name, root)
        texts = widget_texts(root, replacements=replacements)
        _cells(root, texts, replacements)
        if keep is not None:
            texts = {key: value for key, value in texts.items() if keep(key)}
        if extra:
            texts.update((key, _clean(value, replacements)) for key, value in extra.items())
        if not texts:
            raise AssertionError(f"No visible text captured: {name}")
        states[name] = texts

    window = _window(folder)
    with ExitStack() as stack:
        for name in ("warning", "question", "information"):
            stack.enter_context(_swap(message_dialog.MessageBox, name, staticmethod(recorder.ask)))
        stack.enter_context(_swap(message_dialog.MessageDialog, "exec", lambda dialog: recorder.message_dialog(dialog)))
        stack.enter_context(_swap(QDialog, "exec", lambda dialog: recorder.dialog(dialog)))
        stack.enter_context(_swap(QFileDialog, "getExistingDirectory", staticmethod(files.folder)))
        stack.enter_context(_swap(QFileDialog, "getOpenFileName", staticmethod(files.file)))
        stack.enter_context(_swap(deferred, "submit", JOBS))
        stack.enter_context(_swap(settings_dictionaries, "submit", JOBS))
        stack.enter_context(_swap(capacity, "specs", lambda **options: SPECS))
        stack.enter_context(_swap(timing, "per_page", lambda engine="", route="ocr", target=None: (6.0, False)))
        stack.enter_context(_swap(timing, "estimate", lambda pages, workers, engine="", route="ocr", target=None:
                                  (pages * 6.0 / workers, False)))
        stack.enter_context(_swap(browser_profiles, "installed_browsers", lambda: ("firefox",)))
        stack.enter_context(_swap(settings_diagnosis, "datetime", _Clock))
        stack.enter_context(_swap(diagnostics, "recent_errors", lambda: ()))
        stack.enter_context(_swap(settings_nas, "NasSettings", _NasStub))
        stack.enter_context(_swap(credential_panel, "CredentialPanel", _CredentialStub))
        # Numbers and dates follow the region; the reference uses the C locale on every system.
        stack.enter_context(_default_locale(QLocale.c()))
        # Long temporary folders (Windows) would be shortened in the middle; paths are shown whole.
        stack.enter_context(_swap(kit_widgets, "middle_path", lambda value, metrics, width: value))
        try:
            with _owned(own, window):
                window.setFixedSize(1200, 800)
                window.show()
                wait_ms(0)
                window.tool_updates.states.update(_states(window.config))
                window.config = _changed_browser(window.config)
                _dialog_states(capture, recorder, files, window, own)
        finally:
            window.close()
            deadline = 200
            while not getattr(window, "_close_ready", False) and deadline:
                wait_ms(10)
                deadline -= 1
            window.deleteLater()
            wait_ms(0)


@contextmanager
def _default_locale(locale):
    previous = QLocale()
    QLocale.setDefault(locale)
    try:
        yield
    finally:
        QLocale.setDefault(previous)


@contextmanager
def _nothing():
    yield


def _changed_browser(config):
    from dataclasses import replace

    # A browser chosen earlier that is no longer installed.
    return replace(config, dsm_browser="chrome")


def _clean(value, replacements):
    value = widget_texts_normalized(str(value))
    for original, replacement in replacements:
        value = value.replace(original, replacement)
    return value


# ------------------------------------------------------------------ dialog


def _dialog_states(capture, recorder, files, window, own):
    from .ui.dialogs import SettingsDialog
    from .ui.settings_pages import ensure_page

    window.settingsFlow.cached_dialog = None
    dictionary = _dictionary(window)
    dialog = SettingsDialog(window.config, window, defer_build=True, language_preview=True)
    with _owned(own, dialog):
        dialog.resize(950, 680)
        dialog.show()
        try:
            wait_ms(25)
            _navigation_states(capture, dialog)
            for key in ("general", "connection", "search", "photos", "files", "processing", "programs", "diagnosis"):
                ensure_page(dialog, key)
                dialog.tabs.set_page(key)
                _stop_timers(dialog)
                page = dialog._page_hosts[key]
                globals()[f"_{key}_states"](capture, recorder, files, dialog, window, page, dictionary)
            _invalid_states(capture, recorder, dialog)
        finally:
            _stop_timers(dialog)
            dialog._dirty_ready = False
            dialog.reject()
            dialog.deleteLater()
            wait_ms(0)
    calls = recorder.take() + files.take()
    if calls:
        raise AssertionError(f"Unrecorded dialogs in the settings window: {calls}")


def _stop_timers(dialog):
    from PySide6.QtCore import QTimer

    for timer in dialog.findChildren(QTimer):
        timer.stop()


def _navigation_states(capture, dialog):
    navigation = dialog.tabs
    capture("navigation", navigation.navigation, extra={"title": dialog.windowTitle()})
    navigation.picker.show()
    try:
        capture("navigation_compact", navigation.picker)
    finally:
        navigation.picker.hide()


def _page(capture, name, page, **options):
    capture(name, page.widget(), **options)


# ------------------------------------------------------------------ general and connection


def _general_states(capture, recorder, files, dialog, window, page, dictionary):
    _page(capture, "general", page)


def _connection_states(capture, recorder, files, dialog, window, page, dictionary):
    from .ui.settings_structure import refresh_connection

    advanced = [section for section in page.widget().findChildren(QWidget)
                if type(section).__name__ == "Section" and getattr(section, "collapsible", False)]
    _page(capture, "connection", page)
    for section in advanced:
        section.set_expanded(True)
    _page(capture, "connection_advanced", page)
    service = window.service
    for name, manager in (("connection_connected", _Manager("Verbunden")),
                          ("connection_blocked", _Manager("Verbunden", blocked=True)),
                          ("connection_offline", _Manager("DSM nicht erreichbar"))):
        with _swap(window, "service", SimpleNamespace(sessions=lambda manager=manager: manager)):
            refresh_connection(dialog)
            _page(capture, name, page, keep=lambda key: "session" in key.lower() or "StatusLine" in key,
                  extra={"login_status": dialog.login_status.text()})
    window.service = service
    refresh_connection(dialog)


# ------------------------------------------------------------------ search and dictionaries


def _dictionary(window):
    """The runtime's dictionary with invented, deterministic contents."""
    dictionary = window._runtime.dictionary
    _set_dictionary(dictionary, "not_loaded")
    return dictionary


def _set_dictionary(dictionary, state):
    from .search.mythes import MyThes

    dictionary.background = True
    dictionary.downloading = state == "checking"
    dictionary.last_error = ERROR if state == "error" else ""
    dictionary.lookup = {}
    dictionary.mythes = ()
    dictionary.spelling = ()
    dictionary.found_spelling = ()
    dictionary.wikdict_status = {}
    dictionary.wikdict_details = {}
    dictionary.wikdict_available = {}
    dictionary.wikdict_loading = set()
    dictionary.dictionary_updates = set()
    dictionary.open_available = ""
    dictionary.program_data = (False, "", "")
    if state in ("ready", "outdated", "loading"):
        installed = _stand("2026-02-01")
        dictionary.program_data = (True, installed, installed)
        dictionary.wikdict_status = {"en": "2026-02-01"}
        origin = "https://example.invalid/en · Datenstand 2026-02-01"
        dictionary.wikdict_details = {"en": ("2026-02-01", "", origin, 4_200_000)}
        dictionary.mythes = (MyThes("fr-FR", Path("synthetic.dat"), Path("synthetic.idx")),)
    if state == "outdated":
        dictionary.open_available = _stand("2026-03-01")
        dictionary.wikdict_available = {"en": _stand("2026-03-01")}
        dictionary.dictionary_updates = {"dictionary", "en"}
    if state == "loading":
        dictionary.wikdict_loading = {"en"}
    if state == "office":
        dictionary.mythes = (MyThes("de-DE", Path("synthetic.dat"), Path("synthetic.idx")),)


def _stand(iso):
    """A dictionary date as the dictionary records it: an ISO date."""
    return iso


def _search_states(capture, recorder, files, dialog, window, page, dictionary):
    _page(capture, "search", page)
    for section in page.widget().findChildren(QWidget):
        if type(section).__name__ == "Section" and getattr(section, "collapsible", False):
            section.set_expanded(True)
    for state in ("ready", "office", "outdated", "loading", "checking"):
        _set_dictionary(dictionary, state)
        dialog._refresh_dictionary()
        _page(capture, f"search_dictionary_{state}", page,
              keep=lambda key: "StatusLine" in key or "CheckBox" in key or "Link" in key)
    _set_dictionary(dictionary, "not_loaded")
    dialog._refresh_dictionary()
    # Changed values: own memory choice and a load step.
    dialog.result_memory_mb.set_limit(2048)
    dialog.load_step.setValue(500)
    _page(capture, "search_changed", page, keep=lambda key: "Limit" in key or "Hint" in key or "Number" in key,
          extra={"footer": dialog.changed_notice.text()})
    _dictionary_rows(capture, window, dictionary)


def _dictionary_rows(capture, window, dictionary):
    """The dictionary rows of the program table, as the programs page shows them."""
    from PySide6.QtWidgets import QVBoxLayout

    from .ui.component_table import ComponentTable

    host = QWidget()
    host.setObjectName("dictionaries")
    host.resize(1000, 700)
    layout = QVBoxLayout(host)
    table = ComponentTable(window, host, application=True, management=True, reason_line=True)
    table.development_branch = False
    layout.addWidget(table)
    host.show()
    try:
        for state in ("not_loaded", "ready", "outdated", "loading", "checking", "error"):
            _set_dictionary(dictionary, state)
            table.refresh()
            texts = {}
            for row, key in enumerate(table.keys):
                if key == "dictionary" or key.startswith("wikdict:"):
                    texts.update((f"{key}[{column}]", table.dictionary_row(key)[column]) for column in range(3))
                    texts[f"{key}.state"] = _state_text(table, key)
            capture(f"dictionary_rows_{state}", _Empty(), extra=texts)
        table.table.setCurrentCell(table.keys.index("dictionary"), 0)
        # The Hunspell row names the bundled (Windows) or the system library; it differs by platform.
        hunspell_row = f"TableWidget.cell[{table.keys.index('hunspell')}]"
        capture("dictionary_details", host,
                keep=lambda key: "/TableWidget" not in key and not key.startswith(hunspell_row))
    finally:
        _set_dictionary(dictionary, "not_loaded")
        host.close()
        host.deleteLater()
        wait_ms(0)


def _state_text(table, key):
    from .ui.component_texts import dictionary_state_text

    return dictionary_state_text(table.dictionary_row(key)[3])


class _Empty(QWidget):
    """A root without text for states that only record texts."""


# ------------------------------------------------------------------ Photos and files


def _photos_states(capture, recorder, files, dialog, window, page, dictionary):
    _page(capture, "photos", page)


def _files_states(capture, recorder, files, dialog, window, page, dictionary):
    _page(capture, "files", page)
    dialog.download_destination.setCurrentIndex(dialog.download_destination.findData("folder"))
    dialog.download_keep_days.setCurrentIndex(dialog.download_keep_days.findData(None))
    dialog.download_folder_action.click()
    _page(capture, "files_changed", page, extra=_calls(files))
    dialog.download_destination.setCurrentIndex(dialog.download_destination.findData("windows"))


def _calls(*sources):
    texts = {}
    for source in sources:
        _record_calls(texts, type(source).__name__.strip("_").lower(), source.take())
    return texts


# ------------------------------------------------------------------ processing


def _processing_states(capture, recorder, files, dialog, window, page, dictionary):
    from .ocr import capacity, timing

    _page(capture, "processing", page)
    engine = dialog.ocr_engine
    for index in range(engine.count()):
        engine.setCurrentIndex(index)
        _page(capture, f"processing_engine_{engine.itemData(index)}", page,
              keep=lambda key: "Hint" in key or "StatusLine" in key or "Choice" in key)
    engine.setCurrentIndex(max(0, engine.findData(window.config.ocr_engine)))
    mode = dialog.ocr_default_mode
    for index in range(mode.count()):
        mode.setCurrentIndex(index)
        _page(capture, f"processing_mode_{mode.itemData(index)}", page, keep=lambda key: "Hint" in key)
    mode.setCurrentIndex(max(0, mode.findData(window.config.ocr_default_mode)))
    # One page at a time on a single core, with measured durations.
    with _swap(capacity, "specs", lambda **options: SINGLE), \
            _swap(timing, "per_page", lambda engine="", route="ocr", target=None: (75.0, True)), \
            _swap(timing, "estimate", lambda pages, workers, engine="", route="ocr", target=None: (pages * 75.0, True)):
        dialog.ocr_parallel.setCurrentIndex(0)
        redetect = [button for button in page.widget().findChildren(QWidget)
                    if type(button).__name__ == "Button" and button.text() == _redetect_caption(dialog)]
        for button in redetect:
            button.click()
        _page(capture, "processing_single_core", page, keep=lambda key: "Hint" in key or "Choice" in key)
    for button in redetect:
        button.click()
    dialog.ocr_parallel.setCurrentIndex(dialog.ocr_parallel.findData(2))
    dialog.external_ocr_structure.setCurrentIndex(dialog.external_ocr_structure.findData("flat"))
    _page(capture, "processing_changed", page, keep=lambda key: "Hint" in key or "Choice" in key,
          extra={"footer": dialog.changed_notice.text()})
    # Folder choices, the cache question and the cache states.
    for button in page.widget().findChildren(QWidget):
        if type(button).__name__ == "Button" and button.text() in _folder_captions(dialog):
            button.click()
    clear = [button for button in page.widget().findChildren(QWidget)
             if type(button).__name__ == "Button" and button.text() == _clear_caption(dialog)]
    for button in clear:
        button.click()
    texts = _calls(files)
    _record_calls(texts, "dialog", recorder.take())
    from .ui.settings_processing import cache_result

    cache_result(dialog, (1234, 56_700_000))
    texts["cache"] = dialog.audit_cache_status.text()
    _failed_statistics(dialog, texts)
    capture("processing_dialogs", _Empty(), extra=texts)


def _redetect_caption(dialog):
    return _caption_of(dialog, "ocr_system_label")


def _caption_of(dialog, field):
    """The caption of the action button in the form row of a field."""
    from .ui.kit import Form

    control = getattr(dialog, field)
    for form in dialog.findChildren(Form):
        entry = form.row_of(control)
        if entry is not None and entry.action is not None:
            return entry.action.text()
    return ""


def _folder_captions(dialog):
    captions = set()
    for field in ("external_ocr_directory", "external_ocr_result_directory"):
        row = getattr(dialog, field).parentWidget()
        for child in row.findChildren(QWidget):
            if type(child).__name__ == "Button":
                captions.add(child.text())
    return captions


def _clear_caption(dialog):
    return _caption_of(dialog, "audit_cache_status")


def _failed_statistics(dialog, texts):
    """The cache statistics fail, for example with a broken cache file."""
    JOBS.fail("audit_cache_statistics")
    texts["cache_failed"] = dialog.audit_cache_status.text()


# ------------------------------------------------------------------ programs


def _programs_states(capture, recorder, files, dialog, window, page, dictionary):
    from .external_tools import ToolInfo
    from .tool_states import status

    table = dialog.components
    window._tool_state.update_state = "current"
    window._tool_state.update_message = ""
    table.development_branch = False
    table.refresh()
    settings = dialog.program_settings
    for key in ("synology", "libreoffice", "tesseract", "paddleocr", "abbyy"):
        table.table.setCurrentCell(table.keys.index(key), 0)
        _page(capture, f"programs_{key}", page,
              keep=lambda item: "/ProgramSettings" in item or "/QWidget" in item and "/ComponentDetails" not in item
              and "/TableWidget" not in item)
    # The update check of the application row.
    table.table.setCurrentCell(table.keys.index("synology"), 0)
    with _swap(window, "update_id", 7):
        dialog.refresh()
        busy = dialog.update_status.text()
    window.update_message = ""
    window.update_notes = ""
    dialog.refresh()
    texts = dict(update_busy=busy, update_idle=dialog.update_status.text(), notes=dialog.notes.toPlainText())
    # Program paths: changed, checked and failed drafts; file and folder choices.
    table.table.setCurrentCell(table.keys.index("tesseract"), 0)
    dialog.tesseract_executable.setText("C:/in/tesseract.exe")
    settings.refresh("tesseract")
    texts["draft_open"] = settings.draft_notes["tesseract"].text()
    dialog.draft_program_states["tesseract"] = (dialog.processing_config(), ToolInfo(
        "tesseract", True, "5.3.3", "C:/in/tesseract.exe", functional=True, **status("present")))
    settings.refresh("tesseract")
    texts["draft_checked"] = settings.draft_notes["tesseract"].text()
    dialog.draft_program_states["tesseract"] = (dialog.processing_config(), ToolInfo(
        "tesseract", False, "", "C:/in/tesseract.exe", message=ERROR, **status("broken")))
    settings.refresh("tesseract")
    texts["draft_failed"] = settings.draft_notes["tesseract"].text()
    texts["mode"] = settings.mode_labels["ocr_tessdata"].text()
    dialog.ocr_tessdata.setText("C:/out")
    settings.refresh("tesseract")
    texts["mode_custom"] = settings.mode_labels["ocr_tessdata"].text()
    with _swap(settings, "dialog", dialog):
        settings.choose("tesseract_executable", "tesseract", False)
        settings.choose("ocr_tessdata", "tesseract", True)
    texts.update(_calls(files))
    window.tool_updates.active["tesseract"] = 31
    settings.refresh("tesseract")
    texts["busy_tooltip"] = settings.controls["tesseract_executable"][0].toolTip()
    window.tool_updates.active.clear()
    dialog.tesseract_executable.setText(window.config.tesseract_executable)
    dialog.ocr_tessdata.setText(window.config.ocr_tessdata)
    dialog.draft_program_states.clear()
    settings.refresh("tesseract")
    _page(capture, "programs_paths", page, keep=lambda item: "/ProgramSettings" in item, extra=texts)


# ------------------------------------------------------------------ diagnosis


ERRORS = (
    dict(stamp="05.03. 11:00", kind="tool_install", exception="ConfigurationError"),
    dict(stamp="05.03. 10:00", kind="dictionary_download", exception="TransportError"),
    dict(stamp="05.03. 09:00", kind="search", exception="SearchError"),
    dict(stamp="05.03. 08:00", kind="pdf_render", exception="ValueError"),
    dict(stamp="04.03. 18:00", kind="connection", exception="TransportError"),
    dict(stamp="04.03. 17:00", kind="session_check", exception="TimeoutError"),
    dict(stamp="04.03. 16:00", kind="ghostscript_install", exception="ConfigurationError"),
    dict(stamp="04.03. 15:00", kind="synthetic", exception="ConfigurationError"),
    dict(stamp="04.03. 14:00", kind="synthetic", exception="KeyError"),
    dict(stamp="04.03. 13:00", kind="tool_install", reason="Synthetic reason", state="Release", http_status=403,
         count=3),
    dict(stamp="04.03. 12:00", kind="search", reason="Synthetic reason"),
)


def _diagnosis_states(capture, recorder, files, dialog, window, page, dictionary):
    from . import diagnostics

    progress = getattr(window.search_flow_part, "search_progress", None)
    _page(capture, "diagnosis", page)
    for section in page.widget().findChildren(QWidget):
        if type(section).__name__ == "Section" and getattr(section, "collapsible", False):
            section.set_expanded(True)
    _set_dictionary(dictionary, "ready")
    with _swap(window, "service", SimpleNamespace(sessions=lambda: _Manager("Verbunden"))), \
            _swap(diagnostics, "recent_errors", lambda: tuple(dict(entry, count=entry.get("count", 1))
                                                              for entry in ERRORS)), \
            _swap(progress, "last_successful_at", LAST_SEARCH) if progress is not None else _nothing():
        failed = dict(window.tool_updates.states)
        dialog.refresh_diagnosis()
        _page(capture, "diagnosis_filled", page)
        texts = _report(dialog, "report")
    _set_dictionary(dictionary, "not_loaded")
    window.tool_updates.states.update(failed)
    with _swap(window, "service", SimpleNamespace(sessions=lambda: _Manager("Sitzung abgelaufen"))):
        dialog.refresh_diagnosis()
        _page(capture, "diagnosis_expired", page, keep=lambda key: "StatusLine" in key)
    dialog.refresh_diagnosis()
    texts.update(_report(dialog, "report_empty"))
    capture("diagnosis_report", _Empty(), extra=texts)


def _report(dialog, name):
    """The shared diagnosis, one entry per line and column."""
    from .ui.settings_diagnosis import share_report

    lines = share_report(dialog, full=True).splitlines()
    return {f"{name}.{row}.{column}": cell for row, line in enumerate(lines, 1)
            for column, cell in enumerate(line.split("\t"), 1)}


# ------------------------------------------------------------------ invalid input


def _invalid_states(capture, recorder, dialog):
    """An invalid value: the footer names it and saving shows the message."""
    dialog.tabs.set_page("photos")
    page = dialog._page_hosts["photos"]
    previous = dialog.photos_tile_contact.text()
    dialog.photos_tile_contact.setText("kein Kontakt")
    dialog.update_dirty()
    texts = {"footer": dialog.changed_notice.text(), "save.tooltip": dialog.save_button.toolTip()}
    dialog.save()
    _record_calls(texts, "dialog", recorder.take())
    capture("invalid", _Empty(), extra=texts)
    dialog.photos_tile_contact.setText(previous)
    dialog.update_dirty()
    del page


# ------------------------------------------------------------------ pseudo language


def measured_settings(*, own=None):
    from .testlauf_44_43_a import measure_snapshot

    return measure_snapshot(lambda inspect: settings_texts(inspect=inspect, own=own), pseudo_defects)


# Invented values the snapshot shows; none of them is interface text.
SAMPLE_VALUES = frozenset({
    "tester", "example", "synthetic", "synthetic.dat", URL, ERROR, "Synthetic reason", "kein Kontakt",
    "C:/in/tesseract.exe", "C:/in", "C:/out", "[path]", "[root]", "[labor]", "[abnahme]",
    "https://example.invalid/en · Datenstand 2026-02-01",
    # Program, product, format and language names are the same in every language.
    "Document Search for Synology", "LibreOffice", "Tesseract", "OCRmyPDF", "PaddleOCR", "Ghostscript",
    "ABBYY FineReader", "OpenThesaurus", "GitHub", "WinGet", "Synology Drive", "Synology Photos", "WikDict",
    "OpenStreetMap", "Google Maps", "Mozilla Firefox", "Google Chrome", "English", "Deutsch", "PDF/A", "DNG", "JPG",
    "App", "pdfium", "MB", "GB", "Release", "(HTTP 403)", "MIT", "MPL 2.0", "Apache 2.0", "LGPL",
    "openthesaurus.de", "ABBYY Hot Folder", "[path]/logs", "[path]/OpenThesaurus.txt",
    # Default values of the settings: tile address, contact and result names.
    "https://tile.openstreetmap.org/{z}/{x}/{y}.png", "https://github.com/xHecktor",
    "{name}_OCR;{name}-OCR;{name} OCR;{name} (2)", "_OCR.pdf", "_OCR", ".pdf",
    # Region names of dictionary languages come from QLocale.
})


def foreign_key(key):
    # Qt translates the standard buttons of QDialogButtonBox with its own catalog; the kit's limit
    # field words "unlimited" itself (kit owned by the lead, reported in the PR).
    return "/QDialogButtonBox/" in key or "/LimitField" in key


_NUMBER = re.compile(r"[\d.,:/\s×–-]+(?: ?(?:Bytes|KB|MB|GB|kB|%|s))?")
_BRACKETED = re.compile(r"\[[^\[\]]*\]")


def pseudo_defects(states):
    """Texts that did not pass through the catalog: anything left outside pseudo brackets."""
    missing = {}
    for state, texts in states.items():
        for key, text in texts.items():
            if text in SAMPLE_VALUES or _NUMBER.fullmatch(text) or foreign_key(key):
                continue
            remaining = text
            while _BRACKETED.search(remaining):
                remaining = _BRACKETED.sub("", remaining)
            for value in sorted(SAMPLE_VALUES, key=len, reverse=True):
                remaining = remaining.replace(value, "")
            remaining = remaining.strip(" :.;,·()\n\t–-→×*„“‚‘\"'/+|…%")
            if remaining and not _NUMBER.fullmatch(remaining):
                missing[f"{state}/{key}"] = text
    return missing


def write_reference():
    """Record the German reference; only before a deliberate change of German texts."""
    from . import i18n

    app = QApplication.instance() or QApplication([])
    with i18n.using_language(app, "de"):
        states = settings_texts()
    BASELINE.write_text(json.dumps(states, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    write_reference()
