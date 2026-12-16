"""Synthetic setup and program windows shared by the test suite and Testlauf.

The snapshot covers the setup assistant on each page with valid and missing
input, the setup overview, the general dialogs of the settings window, the
program table with installed, missing, outdated and failed programs and running,
finished and failed updates, the start-up update banner, the download history
and the ABBYY processing tasks. Every value is invented: no NAS, no network and
no real program is reached. Program states come from the real providers with
invented command, registry and release answers; worker results are handed to the
controllers directly instead of running in the thread pool. Message boxes and
modal dialogs are recorded instead of shown; non-modal windows are registered
with the current Testlauf step through ``own``.
"""

from contextlib import ExitStack, contextmanager
from dataclasses import replace
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace

from PySide6.QtCore import QRect, QSettings
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from .tool_messages import message_text, note
from .tool_states import status_text
from .testlauf_wait import wait_ms
from .text_snapshot import isolated, normalized as widget_texts_normalized, widget_texts
from .ui.theme import apply_application_style


BASELINE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "texte_de" / "einrichtung.json"
URL = "https://nas.example.invalid:5001"
ERROR = "Synthetic error 4711."
# Fixed clock of the download history (2026-03-05 12:00 UTC): "today" and "yesterday" hold in every
# time zone from UTC-11 to UTC+14.
NOW = 1_772_712_000


def german_reference():
    return json.loads(BASELINE.read_text(encoding="utf-8"))


@contextmanager
def _swap(target, name, value):
    previous = getattr(target, name)
    setattr(target, name, value)
    try:
        yield
    finally:
        setattr(target, name, previous)


@contextmanager
def _owned(own, window):
    """Register a window as a window of the current Testlauf step while it is shown."""
    release = own(window) if own is not None else None
    try:
        yield window
    finally:
        if release is not None:
            release()


def _segment(value):
    return re.sub(r"[/%.~\[\]]", lambda match: f"%{ord(match[0]):03d}", str(value))


class _Recorder:
    """Collect message boxes and modal dialogs instead of showing them; every question is declined."""

    def __init__(self, replacements, own=None):
        self.calls = []
        self.replacements = replacements
        self.own = own

    def ask(self, parent, title, text, *args, **kwargs):
        from .ui.message_dialog import MessageBox

        self.calls.append(dict(title=title, text=text))
        return MessageBox.StandardButton.No

    def dialog(self, dialog):
        """Record a modal dialog the moment it would run its own event loop."""
        with _owned(self.own, dialog):
            dialog.show()
            wait_ms(25)
            self.calls.append(widget_texts(dialog, replacements=self.replacements))
            dialog.hide()
        return QDialog.DialogCode.Rejected

    def message_dialog(self, dialog):
        from .ui.message_dialog import StandardButton

        self.dialog(dialog)
        dialog.chosen = StandardButton.Cancel
        return StandardButton.Cancel

    def take(self):
        calls, self.calls = self.calls, []
        return calls


def _record_calls(result, prefix, calls):
    for number, call in enumerate(calls, 1):
        for key, value in call.items():
            result[f"{prefix}.{number}.{key}"] = value


@contextmanager
def _quiet_failures():
    """Keep synthetic errors out of the real diagnostics (log, RECENT_ERRORS)."""
    from . import diagnostics
    from .ui import workers

    previous = diagnostics.failure, workers.failure, diagnostics.event

    def ignore(*args, **values):
        return None

    diagnostics.failure = workers.failure = diagnostics.event = ignore
    try:
        yield
    finally:
        diagnostics.failure, workers.failure, diagnostics.event = previous


# ------------------------------------------------------------------ program states


class _Runner:
    """Invented answers of the program commands the providers run."""

    def __init__(self, answers):
        self.answers = answers

    def __call__(self, command, event, *, timeout=None, foreign_setup=False):
        # Windows paths come with backslashes; the invented answers use forward slashes.
        command = tuple(str(part).replace("\\", "/") for part in command)
        for start, answer in self.answers:
            if command[:len(start)] == start:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return 1, ""


# Forward slashes keep the registry comparison of the providers valid on every platform.
OFFICE = "C:/Program Files/LibreOffice/program/soffice.exe"
OFFICE_ROW = dict(DisplayName="LibreOffice 7.6.4.1", Publisher="The Document Foundation",
                  InstallLocation="C:/Program Files/LibreOffice", DisplayVersion="7.6.4.1")
GHOSTSCRIPT = "C:/Program Files/gs/gs10.02.1/bin/gswin64c.exe"
TESSERACT = "C:/Program Files/Tesseract-OCR/tesseract.exe"
PADDLE = "C:/Users/example/AppData/Local/paddle/runtime"
FINE_READER = "C:/Program Files/ABBYY/FineReader.exe"
# Program paths as the snapshot records them on every platform.
PATHS = {OFFICE: "[office]", GHOSTSCRIPT: "[ghostscript]", TESSERACT: "[tesseract]", PADDLE: "[paddle]",
         FINE_READER: "[finereader]"}


def _path_replacements():
    pairs = [(str(Path(path)), mark) for path, mark in PATHS.items()] + list(PATHS.items())
    return tuple(sorted(set(pairs), key=lambda pair: len(pair[0]), reverse=True))


def _office(config, *, path=OFFICE, version="7.6.4.1", latest="24.2.1", listed=True, which=True,
            platform="nt", registry=(OFFICE_ROW,), readable=True):
    from .external_tools import OfficeProvider, OFFICE_ID

    answers = [((path, "--headless", "--version"), (0, f"LibreOffice {version} synthetic\n") if readable else (1, ""))]
    if listed:
        answers.append((("winget", "list"), (0, f"Name Id Version\nLibreOffice {OFFICE_ID} {version}\n")))
    provider = OfficeProvider(config, runner=_Runner(answers), latest=lambda package, event: latest,
                              registry=lambda: list(registry), finder=lambda configured: Path(path) if path else None,
                              which=lambda name: "winget" if which else None, platform=platform)
    return provider


def _ghostscript(config, *, path=GHOSTSCRIPT, version="10.02.1", latest="10.03.0", runner=None):
    from .ghostscript_tool import GhostscriptProvider

    def release(event):
        if isinstance(latest, Exception):
            raise latest
        return dict(version=latest, size=52_400_000)

    answers = [((path, "--version"), (0, version + "\n"))]
    return GhostscriptProvider(config, runner=runner or _Runner(answers), finder=lambda name, configured=None: path,
                               latest=release)


def _probe(provider, **options):
    return provider.probe(threading.Event(), **options)


def _states(config):
    """Program states of a setup with installed, missing, outdated and failed programs."""
    from .external_tools import ToolInfo
    from .tool_states import action, source, status

    return dict(
        libreoffice=_probe(_office(config)),
        tesseract=ToolInfo("tesseract", True, "5.3.3", TESSERACT,
                           validated=True, functional=True, languages=("deu", "eng", "osd"),
                           ready_languages=("deu", "eng"), **status("present"), **source("winget_bound"),
                           checked_at="2026-03-01T10:00:00+00:00"),
        ocrmypdf=ToolInfo("ocrmypdf", False, **status("not_installed"), **action("install"), **source("uv")),
        paddleocr=ToolInfo("paddleocr", True, "2.9.1", PADDLE,
                           validated=True, **status("broken"), message=ERROR),
        ghostscript=_probe(_ghostscript(config, path=None)),
        abbyy=ToolInfo("abbyy", **status("unchecked")),
    )


# ------------------------------------------------------------------ windows


# The frame keeps saved layout values, installed programs and the network out of the snapshot.
@isolated()
def setup_tool_texts(*, inspect=None, own=None):
    """Capture the setup and program windows in their main states without a NAS."""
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


def _window(folder):
    from .config.settings import Config, SettingsStore
    from .testlauf_main_window_texts import SnapshotService, SnapshotToolCatalog
    from .ui.main_window import MainWindow
    from .ui.result_paint_metrics import unmeasured_views

    config = Config(dsm_url=URL, username="tester", history_enabled=False, spelling_enabled=False, page_size=10)
    layout = QSettings(str(folder / "layout.ini"), QSettings.Format.IniFormat)
    layout.setValue("preview_visible", False)
    with unmeasured_views():
        window = MainWindow(config, SettingsStore(folder / "settings.json"), service=SnapshotService(config),
                            demo=True, layout_settings=layout, tool_catalog=SnapshotToolCatalog(),
                            initial_screen_area=QRect(0, 0, 800, 800))
    window.setFont(QFont("Sans Serif", 10))
    return window


def _capture(states, folder, inspect, own):
    from .ui import message_dialog

    from .updates import ROOT

    replacements = ((str(folder), "[path]"), (str(ROOT), "[root]"), *_path_replacements())
    recorder = _Recorder(replacements, own)

    def capture(name, root, *, extra=None, keep=None):
        # Widget creation, font matching and wrapped rows settle in queued layout passes.
        wait_ms(25)
        if inspect is not None:
            # Pages of other parts of task 43 are measured with their own windows.
            foreign = [widget for widget in root.findChildren(QWidget)
                       if type(widget).__name__ in FOREIGN_WIDGETS and widget.isVisible()]
            for widget in foreign:
                widget.hide()
            try:
                inspect(name, root)
            finally:
                for widget in foreign:
                    widget.show()
        texts = widget_texts(root, replacements=replacements)
        _cells(root, texts, replacements)
        if keep is not None:
            texts = {key: value for key, value in texts.items() if keep(key)}
        if extra:
            texts.update(extra)
        if not texts:
            raise AssertionError(f"No visible text captured: {name}")
        states[name] = texts

    window = _window(folder)
    with ExitStack() as stack:
        for name in ("warning", "question", "information"):
            stack.enter_context(_swap(message_dialog.MessageBox, name, staticmethod(recorder.ask)))
        stack.enter_context(_swap(message_dialog.MessageDialog, "exec", lambda dialog: recorder.message_dialog(dialog)))
        stack.enter_context(_swap(QDialog, "exec", lambda dialog: recorder.dialog(dialog)))
        try:
            with _owned(own, window):
                window.setFixedSize(1200, 800)
                window.show()
                wait_ms(0)
                window.tool_updates.states.update(_states(window.config))
                _assistant_states(capture, recorder, window, own)
                _overview_states(capture, window, own)
                _table_states(capture, recorder, window, own)
                _update_flow_states(capture, recorder, window, folder)
                _settings_states(capture, recorder, window, own)
                _banner_states(capture, window, folder)
                _history_states(capture, recorder, window, own)
                _task_states(capture, window, own)
        finally:
            window.close()
            deadline = 200
            while not getattr(window, "_close_ready", False) and deadline:
                wait_ms(10)
                deadline -= 1
            window.deleteLater()
            wait_ms(0)


def _cells(root, texts, replacements):
    """Table cells and their tooltips: visible text the widget collector leaves out."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QTableView

    def clean(value):
        value = widget_texts_normalized(value)
        for original, replacement in replacements:
            value = value.replace(original, replacement)
        return value

    roles = ((Qt.ItemDataRole.DisplayRole, ""), (Qt.ItemDataRole.ToolTipRole, ".tooltip"))
    for view in root.findChildren(QTableView):
        if not view.isVisibleTo(root) or view.model() is None:
            continue
        model = view.model()
        name = _segment(view.objectName() or type(view).__name__)
        for row in range(model.rowCount()):
            if view.isRowHidden(row):
                continue
            for column in range(model.columnCount()):
                if view.isColumnHidden(column):
                    continue
                index = model.index(row, column)
                for role, suffix in roles:
                    value = index.data(role)
                    if isinstance(value, str) and value.strip():
                        texts[f"{name}.cell[{row}][{column}]{suffix}"] = clean(value)


# ------------------------------------------------------------------ setup assistant


def _outside_scope(key):
    """The storage page and the login fields belong to other windows of task 43 (D2, D3)."""
    return "/StoragePage" not in key and "/LoginFields" not in key


def _wait_for_routes(dialog):
    """Lets the access route check of the storage step finish; Windows reads real bindings more slowly."""
    deadline = time.monotonic() + 10
    while dialog.routes_pending is not None and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)


def _assistant_states(capture, recorder, window, own):
    from .drive import account_bindings

    window.layout_settings.setValue("setup/programs", ["ocrmypdf"])
    # No Drive client or SMB login is detected, on every platform.
    with _swap(account_bindings, "detect_bindings", lambda config, cancelled: account_bindings.Bindings()):
        _assistant_steps(capture, recorder, window, own)


def _assistant_steps(capture, recorder, window, own):
    from .ui.setup_assistant import SetupAssistant

    for step, name in enumerate(("connection", "login", "storage", "programs", "finish")):
        dialog = SetupAssistant(window, step=step, inspect_only=True)
        with _owned(own, dialog):
            dialog.show()
            # The guide opens at 1440 × 720; a small virtual screen must not narrow its forms.
            dialog.resize(1440, 720)
            try:
                if step == 2:
                    _wait_for_routes(dialog)
                capture(f"assistant_{name}", dialog)
                if step == 0:
                    # Connection: running check, success with the portal hint, failure, missing address.
                    dialog.pending = 1
                    dialog.check_status.set_state("checking", dialog.check_status.word.text())
                    dialog.connection_progress.show()
                    dialog.refresh()
                    capture("assistant_connection_busy", dialog, keep=_chrome)
                    dialog.completed(1, "setup_connection", None)
                    dialog.address_status.setText("")
                    capture("assistant_connection_ready", dialog, keep=_chrome)
                    dialog.pending = 2
                    dialog.failed(2, "setup_connection", ERROR, False)
                    capture("assistant_connection_failed", dialog, keep=_chrome)
                    dialog.inspect_only = False
                    try:
                        dialog.url.setText("")
                        dialog.check_connection()
                    finally:
                        dialog.inspect_only = True
                    capture("assistant_connection_missing", dialog, keep=_chrome)
                elif step == 1:
                    dialog.connection_checked = True
                    dialog.pending = 3
                    dialog.login_progress.show()
                    dialog.refresh()
                    capture("assistant_login_busy", dialog, keep=_chrome)
                    dialog.failed(3, "setup_login", ERROR, False)
                    capture("assistant_login_failed", dialog, keep=_chrome)
                    dialog.challenge = SimpleNamespace(done=threading.Event(), code="")
                    dialog._otp_challenge(dialog.challenge)
                    dialog.inspect_only = False
                    try:
                        dialog.credentials.otp.setText("12")
                        dialog.login()
                    finally:
                        dialog.inspect_only = True
                    capture("assistant_login_code", dialog, keep=_chrome)
                    dialog.challenge = None
                    dialog.pending = 4
                    with _swap(window.connection, "confirm_success", lambda: None):
                        dialog.completed(4, "setup_login", None)
                    capture("assistant_login_ready", dialog, keep=_chrome)
                elif step == 2:
                    dialog.routes_pending = 5
                    dialog.account_routes.show()
                    dialog.completed(5, "setup_account_routes",
                                     [("example", [("Drive", "mapped")])])
                    dialog.routes_pending = 6
                    dialog.failed(6, "setup_account_routes", ERROR, False)
                    capture("assistant_storage_routes_failed", dialog, keep=_chrome)
                elif step == 3:
                    window.tool_updates.states["ghostscript"] = _probe(_ghostscript(window.config))
                    window.tool_updates.changed.emit()
                    capture("assistant_programs_update", dialog, keep=_chrome)
                    window.tool_updates.states.update(_states(window.config))
                    window.tool_updates.changed.emit()
                elif step == 4:
                    dialog.connection_checked = dialog.logged_in = True
                    dialog.boxes["ocrmypdf"].setChecked(True)
                    dialog.refresh()
                    capture("assistant_finish_ready", dialog, keep=_chrome)
                    runner = SimpleNamespace(running=True)
                    with _swap(window, "setup_programs", runner):
                        dialog.inspect_only = False
                        with _swap(dialog, "save_current", lambda: True):
                            try:
                                dialog.next()
                            finally:
                                dialog.inspect_only = True
                    capture("assistant_finish_busy", dialog, keep=_chrome)
            finally:
                dialog.inspect_only = True
                dialog.close()
                dialog.deleteLater()
                wait_ms(0)
    states_calls = recorder.take()
    if states_calls:
        raise AssertionError(f"Unexpected dialogs in the setup assistant: {states_calls}")


def _chrome(key):
    """Later states record the assistant, not the pages of other windows again."""
    return _outside_scope(key)


# ------------------------------------------------------------------ overview


def _overview_states(capture, window, own):
    from .ui.setup_overview import SetupOverview

    dialog = SetupOverview(window)
    with _owned(own, dialog):
        dialog.show()
        try:
            capture("overview", dialog)
            dialog.refresh((1, 0, 2))
            capture("overview_checked", dialog)
            dialog.pending = SimpleNamespace(cancelled=threading.Event())
            dialog.notice.setText("")
            # The check's own failure path, as its worker reports it.
            dialog.pending = None
            dialog.check_button.setEnabled(True)
            with _swap(dialog, "pending", None):
                pass
            finish = _overview_finish(dialog)
            finish(None)
            capture("overview_failed", dialog)
            for index in range(4):
                dialog.navigation.select(index)
                dialog.select(index)
                capture(f"overview_step_{index}", dialog)
        finally:
            dialog.close()
            dialog.deleteLater()
            wait_ms(0)


def _overview_finish(dialog):
    """The completion callback of ``SetupOverview.check`` with an invented failure."""
    captured = {}
    from .ui import setup_overview

    def submit(owner, name, work, finish, failed):
        captured["failed"] = failed
        return SimpleNamespace(cancelled=threading.Event())

    with _swap(setup_overview, "submit", submit):
        dialog.check()
    return captured["failed"]


# ------------------------------------------------------------------ program table


def _table_states(capture, recorder, window, own):
    from .ui.component_table import ComponentTable

    host = QWidget()
    host.setObjectName("programs")
    host.resize(1000, 700)
    from PySide6.QtWidgets import QVBoxLayout

    layout = QVBoxLayout(host)
    # The application row depends on the checkout's branch and the update check; both are fixed here.
    window._tool_state.update_state = "current"
    window._tool_state.update_message = ""
    table = ComponentTable(window, host, application=True)
    table.development_branch = False
    table.refresh()
    layout.addWidget(table)
    with _owned(own, host):
        host.show()
        try:
            for key in ("synology", "libreoffice", "tesseract", "ocrmypdf", "paddleocr", "ghostscript", "abbyy"):
                table.table.setCurrentCell(table.keys.index(key), 0)
                capture(f"table_{key}", host, keep=(lambda item: "/ComponentDetails" in item or "/TableWidget" in item)
                        if key != "synology" else None)
            updates = window.tool_updates
            updates.states["libreoffice"] = _probe(_office(window.config, latest="7.6.4.1"))
            updates.states["ghostscript"] = _probe(_ghostscript(window.config))
            updates.changed.emit()
            table.table.setCurrentCell(table.keys.index("ghostscript"), 0)
            capture("table_outdated", host)
            # A running update and a running check.
            updates.contexts[11] = ("ghostscript", "install", updates.binding("ghostscript"))
            updates.active["ghostscript"] = 11
            updates.contexts[12] = ("libreoffice", "check", updates.binding("libreoffice"))
            updates.active["libreoffice"] = 12
            updates.progress(11, "tool_install", note("download_progress", "12.0", "52.4"))
            capture("table_running", host)
            updates.contexts.clear()
            updates.active.clear()
            updates.states.update(_states(window.config))
            updates.changed.emit()
        finally:
            host.close()
            host.deleteLater()
            wait_ms(0)
    _management_states(capture, window, own)
    calls = recorder.take()
    if calls:
        raise AssertionError(f"Unexpected dialogs in the program table: {calls}")


def _program_rows(key):
    """Rows of the programs group; dictionary rows belong to the search part of task 43."""
    match = re.search(r"\.cell\[(\d+)\]", key)
    return match is None or int(match[1]) <= 8


def _management_states(capture, window, own):
    from PySide6.QtWidgets import QVBoxLayout

    from .ui.component_table import ComponentTable

    host = QWidget()
    host.setObjectName("programManagement")
    host.resize(1000, 800)
    layout = QVBoxLayout(host)
    updates = window.tool_updates
    table = ComponentTable(window, host, application=True, management=True)
    table.development_branch = False
    layout.addWidget(table)
    with _owned(own, host):
        host.show()
        try:
            for key in ("synology", "libreoffice", "ocrmypdf", "paddleocr", "abbyy"):
                table.table.setCurrentCell(table.keys.index(key), 0)
                capture(f"management_{key}", host, keep=_program_rows)
            updates.states["ghostscript"] = _probe(_ghostscript(window.config))
            updates.contexts[21] = ("ghostscript", "install", updates.binding("ghostscript"))
            updates.active["ghostscript"] = 21
            updates.progress(21, "tool_install", note("download_progress", "12.0", "52.4"))
            table.table.setCurrentCell(table.keys.index("ghostscript"), 0)
            capture("management_running", host, keep=_program_rows)
            updates.contexts.clear()
            updates.active.clear()
            updates.states.update(_states(window.config))
            updates.changed.emit()
        finally:
            host.close()
            host.deleteLater()
            wait_ms(0)


def _update_flow_states(capture, recorder, window, folder):
    """Installation, removal and check results as the workers hand them over."""
    from .component_lifecycle import RemovalPlan, execute_removal, prepare_removal
    from .errors import ConfigurationError
    from .external_tools import ToolInfo
    from .ui.tool_updates import ToolUpdates

    updates = window.tool_updates
    config = window.config
    result = {}
    identifiers = iter(range(100, 1000))

    def job(key, kind, **attributes):
        identifier = next(identifiers)
        updates.contexts[identifier] = (key, kind, updates.binding(key))
        updates.active[key] = identifier
        updates.jobs[identifier] = SimpleNamespace(cancelled=threading.Event(), **attributes)
        return identifier

    def done(identifier):
        updates.jobs.pop(identifier, None)
        context = updates.contexts.pop(identifier, None)
        if context is not None:
            updates.active.pop(context[0], None)

    def record(name, key):
        info = updates.states[key]
        result[f"{name}.status"] = status_text(info)
        if info.message:
            result[f"{name}.message"] = message_text(info.message)

    def remember(info, config):
        return None

    with _swap(updates.proofs, "remember", remember), _swap(updates, "sync_settings", lambda changes: None), \
            _swap(window.settings_store, "save", lambda config: None):
        # The status of a job while it waits for its worker; the pool never starts it.
        with _swap(updates, "pool", SimpleNamespace(start=lambda task: None)):
            for key, kind in (("libreoffice", "install"), ("libreoffice", "remove"), ("tesseract", "model_install"),
                              ("tesseract", "model_remove"), ("ghostscript", "prepare"), ("libreoffice", "check")):
                identifier = updates.submit(key, kind, lambda event, progress: None)
                record(f"submitted_{key}_{kind}", key)
                done(identifier)
        result.update(_function_texts(updates, config))
        updates.submit = lambda *args, **kwargs: None
        try:
            # Confirmation before an installation, declined.
            provider = _office(config)
            for key, provider, version in (("libreoffice", _office(config, path=None, registry=()), "24.2.1"),
                                           ("ghostscript", _ghostscript(config, path=None), "10.03.0")):
                plan = provider.prepare(threading.Event()) if key == "libreoffice" else None
                if key == "ghostscript":
                    plan = replace(provider.prepare(threading.Event()))
                identifier = job(key, "prepare")
                updates.completed(identifier, "tool_prepare", (provider, plan))
                done(identifier)
                record(f"prepare_{key}", key)
            _record_calls(result, "confirm", recorder.take())

            # Languages before the first installation of an OCR program.
            tesseract = ToolInfo("tesseract", False, **_keys("not_installed", "install"))
            plan = SimpleNamespace(info=tesseract, explanation="", config=config)
            provider = SimpleNamespace(config=config)
            identifier = job("tesseract", "prepare")
            updates.completed(identifier, "tool_prepare", (provider, plan))
            done(identifier)
            _record_calls(result, "languages", recorder.take())

            # Removal: confirmation for each kind of plan.
            office = ToolInfo("libreoffice", True, "7.6.4.1", OFFICE, validated=True, **_source("winget_bound"))
            for method, info in (("winget", office),):
                removal = RemovalPlan(info, method, ("winget", "uninstall"),
                                      explanation=_removal_text(config, info))
                identifier = job("libreoffice", "prepare_remove")
                updates.completed(identifier, "tool_prepare_remove", (SimpleNamespace(), removal))
                done(identifier)
            _record_calls(result, "remove", recorder.take())
            for name, info in _removal_results(config):
                result[f"removal_{name}.status"] = status_text(info)
                result[f"removal_{name}.message"] = message_text(info.message)

            # Office installation outcomes.
            for name, info in _office_results(config):
                result[f"office_{name}.status"] = status_text(info)
                if info.message:
                    result[f"office_{name}.message"] = message_text(info.message)

            # Ghostscript installation stages that fail.
            for name, text in _ghostscript_failures(config):
                result[f"ghostscript_{name}"] = message_text(text)

            # Failed, cancelled and stopped jobs.
            identifier = job("ghostscript", "install")
            updates.failed(identifier, "tool_install", ERROR, False)
            done(identifier)
            record("failed_install", "ghostscript")
            identifier = job("libreoffice", "check")
            updates.cancelled.add(identifier)
            updates.failed(identifier, "tool_check", ERROR, False)
            updates.cancelled.discard(identifier)
            done(identifier)
            record("cancelled_check", "libreoffice")
            identifier = job("libreoffice", "install")
            updates.cancel_events[identifier] = threading.Event()
            updates.cancel("libreoffice")
            updates.cancel_events.clear()
            done(identifier)
            record("stopped_install", "libreoffice")
            identifier = job("ghostscript", "check")
            updates.jobs[identifier].cancelled.set()
            updates.finished(identifier)
            record("cancelled_finished", "ghostscript")
            # Settings changed while a check ran.
            identifier = job("ghostscript", "check")
            updates.contexts[identifier] = ("ghostscript", "check", ("changed",))
            updates.completed(identifier, "tool_check", updates.states["ghostscript"])
            done(identifier)
            record("binding_changed", "ghostscript")
            # The function check of a program that fails.
            info = ToolUpdates.function_result.__func__ if hasattr(ToolUpdates.function_result, "__func__") else None
            updates.mark_failure("libreoffice", ERROR)
            record("marked_failure", "libreoffice")
            # Removal with the settings reset.
            identifier = job("libreoffice", "remove")
            removed = ToolInfo("libreoffice", False, **_keys("uninstalled"), message=note("removal_verified"))
            with _swap(window.settings_store, "save", _raise_os_error):
                updates.completed(identifier, "tool_remove", removed)
            done(identifier)
            record("removed_unsaved", "libreoffice")
            # Demo mode refuses installations.
            updates.request("libreoffice")
            _record_calls(result, "demo", recorder.take())
            updates.check("libreoffice")
            record("demo_check", "libreoffice")
            # Hot Folder without a program file.
            window.demo = window._runtime.demo = False
            try:
                from .ocr import abbyy

                with _swap(abbyy.AbbyyProvider, "capabilities",
                           lambda self, event: SimpleNamespace(hot_folder="")):
                    updates.start_hotfolder()
                with _swap(window.settings_store, "save", _raise_os_error):
                    updates.abbyy_tasks = (SimpleNamespace(name="synthetic", valid=True),)
                    updates.select_abbyy_task("synthetic")
                    updates.abbyy_tasks = ()
            finally:
                window.demo = window._runtime.demo = True
            _record_calls(result, "abbyy", recorder.take())
            result["ghostscript_message"] = message_text(ToolUpdates.ghostscript_message.fget(
                SimpleNamespace(states=dict(ghostscript=ToolInfo("ghostscript")))))
        finally:
            del updates.submit
            updates.contexts.clear()
            updates.active.clear()
            updates.jobs.clear()
            updates.states.update(_states(config))
    # Setup of the chosen programs.
    result.update(_setup_program_texts(window))
    states_texts = {key: _clean(value) for key, value in result.items()}
    capture("tool_messages", _Empty(), extra=states_texts)


def _function_texts(updates, config):
    """Outcomes of the function check that ``ensure_function`` reports."""
    from .errors import ConfigurationError
    from .external_tools import ToolInfo

    texts = {}
    info = ToolInfo("libreoffice", True, "7.6.4.1", OFFICE, validated=True, **_keys("present"))

    class Provider:
        config = None

        def __init__(self, error=None):
            self.error = error
            self.config = config

        def self_test(self, path, event):
            if self.error is not None:
                raise self.error

    for name, provider in (("failed", Provider(ConfigurationError(ERROR))), ("impossible", SimpleNamespace(config=config))):
        catalog = SimpleNamespace(provider=lambda key, config=None, provider=provider: provider)
        with _swap(updates.proofs, "proven", lambda info, config: None), \
                _swap(updates.proofs, "latest", lambda: {"libreoffice": info}), \
                _swap(updates.proofs, "valid_languages", lambda info, config: ()), \
                _swap(updates, "catalog", catalog):
            outcome = updates.ensure_function("libreoffice", info, threading.Event(), lambda text: None)
        texts[f"function_{name}.status"] = status_text(outcome)
        texts[f"function_{name}.message"] = message_text(outcome.message)
    progress = []
    outcome = updates.function_result(Provider(), info, threading.Event(), progress.append)
    texts["function_passed.status"] = status_text(outcome)
    texts["function_passed.progress"] = message_text(progress[0])
    return texts


def _keys(state, step=""):
    from .tool_states import action, status

    return dict(**status(state), **action(step))


def _source(key):
    from .tool_states import source

    return source(key)


def _clean(value):
    value = widget_texts_normalized(str(value))
    for original, replacement in _path_replacements():
        value = value.replace(original, replacement)
    return value


class _Empty(QWidget):
    """A root without text for states that only record messages."""


def _raise_os_error(*args, **kwargs):
    raise OSError("synthetic")


def _removal_text(config, info):
    from .component_lifecycle import prepare_removal

    provider = SimpleNamespace(probe=lambda event, updates=False: replace(info, validated=True))
    return prepare_removal(provider, threading.Event()).explanation


def _removal_results(config):
    """Explanations and outcomes of the removal plans for each kind of installation."""
    from .component_lifecycle import RemovalPlan, execute_removal, prepare_removal
    from .errors import ConfigurationError
    from .external_tools import ToolInfo
    from .tool_states import source

    results = []
    office = ToolInfo("libreoffice", True, "7.6.4.1", OFFICE, validated=True, **source("winget_bound"))
    provider = SimpleNamespace(probe=lambda event, updates=False: office, config=config,
                               runner=lambda command, event, **options: (0, ""))
    plan = prepare_removal(provider, threading.Event())
    results.append(("winget_plan", replace(plan.info, status="", message=plan.explanation)))
    other = ToolInfo("abbyy", True, "16", FINE_READER, validated=True)
    plan = prepare_removal(SimpleNamespace(probe=lambda event, updates=False: other), threading.Event())
    results.append(("windows_plan", replace(plan.info, status="", message=plan.explanation)))
    # The removal finished, but the program is still there.
    still = SimpleNamespace(probe=lambda event, updates=False: office, config=config,
                            runner=lambda command, event, **options: (0, ""))
    plan = prepare_removal(still, threading.Event())
    results.append(("unconfirmed", execute_removal(still, plan, threading.Event())))
    changed = SimpleNamespace(probe=lambda event, updates=False: replace(office, version="7.6.5.1"), config=config)
    try:
        execute_removal(changed, plan, threading.Event())
    except ConfigurationError as error:
        results.append(("changed", ToolInfo("libreoffice", status="", message=str(error))))
    for refusal in (lambda: prepare_removal(SimpleNamespace(probe=lambda event, updates=False: ToolInfo("tesseract", False)),
                                            threading.Event()),
                    lambda: execute_removal(provider, RemovalPlan(office, "windows"), threading.Event())):
        try:
            refusal()
        except ConfigurationError as error:
            results.append((f"refused_{len(results)}", ToolInfo("libreoffice", status="", message=str(error))))
    return results


def _office_results(config):
    """Outcomes of a LibreOffice installation for each Windows setup answer."""
    from .external_tools import ToolPlan

    results = []
    for name, provider in (
            ("missing", _office(config, path=None, registry=())),
            ("registered", _office(config, path=None)),
            ("no_winget", _office(config, path=None, registry=(), which=False)),
            ("unreadable", _office(config, readable=False)),
            ("unmanaged", _office(config, registry=())),
            ("unlisted", _office(config, listed=False)),
            ("current", _office(config, latest="7.6.4.1")),
            ("other_system", _office(config, platform="posix"))):
        results.append((name, _probe(provider)))
    from .tool_processes import run  # noqa: F401  (the real runner is never called)

    for name, code in (("cancelled", 1223), ("unfinished", 1), ("restart", 3010)):
        answers = [(("tasklist",), (0, "")), (("winget", "upgrade"), (code, "")),
                   ((OFFICE, "--headless", "--version"), (0, "LibreOffice 7.6.4.1 synthetic\n")),
                   (("winget", "list"), (0, "Name Id Version\nLibreOffice TheDocumentFoundation.LibreOffice 7.6.4.1\n"))]
        provider = _office(config)
        provider.runner = _Runner(answers)
        info = _probe(provider)
        plan = ToolPlan(replace(info, action="Aktualisieren", available="24.2.1"), ("winget", "upgrade"), config)
        results.append((name, provider.execute(plan, threading.Event())))
    return results


def _ghostscript_failures(config):
    from .errors import ConfigurationError

    texts = []
    for name, latest in (("unreachable", ConfigurationError(ERROR)),):
        texts.append((f"probe_{name}", _probe(_ghostscript(config, latest=latest)).message))
        texts.append((f"probe_{name}_status", status_text(_probe(_ghostscript(config, latest=latest)))))
    broken = _ghostscript(config, runner=_Runner([((GHOSTSCRIPT, "--version"), (1, ""))]))
    info = _probe(broken)
    texts += [("probe_broken_status", status_text(info)), ("probe_broken", info.message)]
    current = _probe(_ghostscript(config, latest="10.02.1"))
    texts += [("probe_current_status", status_text(current)), ("probe_current", current.message)]
    try:
        _ghostscript(config, latest="10.02.1").prepare(threading.Event())
    except ConfigurationError as error:
        texts.append(("prepare_current", str(error)))
    plan = _ghostscript(config, path=None).prepare(threading.Event())
    texts.append(("prepare_plan", plan.explanation))
    failing = _ghostscript(config)
    failing.downloader = lambda payload, target, event, progress: (_ for _ in ()).throw(ConfigurationError(ERROR))
    progress = []
    try:
        failing.execute(plan, threading.Event(), progress.append)
    except ConfigurationError as error:
        texts.append(("download_failed", str(error)))
    texts += [(f"progress_{number}", text) for number, text in enumerate(progress, 1)]
    return texts


def _setup_program_texts(window):
    """Summary of the setup of chosen programs, with invented outcomes."""
    from .external_tools import ToolInfo
    from .ui.setup_programs import SetupPrograms

    runner = SetupPrograms(window)
    result = {}
    updates = window.tool_updates
    with _swap(updates, "request", lambda key, **options: None):
        runner.selected = {"ocrmypdf"}
        runner.start()
        result["setup_declined"] = runner.summary_text
        updates.states["ghostscript"] = ToolInfo("ghostscript", True, "10.02.1", GHOSTSCRIPT, validated=True,
                                                 **_keys("present"))
        runner.selected = {"libreoffice", "ghostscript", "paddleocr"}
        runner.start()
        result["setup_running"] = runner.summary_text
        runner.stop()
        result["setup_stopped"] = runner.summary_text
        runner.selected = set()
        runner.start()
        result["setup_nothing"] = runner.summary_text
        runner.current = "libreoffice"
        runner.running = True
        updates.states["libreoffice"] = replace(updates.states["libreoffice"], functional=True)
        runner.tick()
        result["setup_finished"] = runner.summary_text
    runner.timer.stop()
    runner.deleteLater()
    return result


# ------------------------------------------------------------------ settings dialog


def _settings_states(capture, recorder, window, own):
    from .ui.dialogs import LoginDialog, SettingsDialog

    login = LoginDialog(window.config, window)
    with _owned(own, login):
        login.show()
        try:
            capture("login_dialog", login, keep=_outside_scope)
        finally:
            login.close()
            login.deleteLater()
    dialog = SettingsDialog(window.config, window, defer_build=True)
    window.settingsFlow.cached_dialog = None
    with _owned(own, dialog):
        dialog.show()
        try:
            wait_ms(25)
            dialog.footer.note.setText(dialog.footer.note.text())
            capture("settings_footer", dialog.footer, extra={"title": dialog.windowTitle()})
            # Unsaved changes in the footer, as the program page reports them.
            dialog._dirty_ready = True
            with _swap(dialog, "collect_values", lambda: {**dialog.config.to_settings(), "page_size": 20}):
                dialog.update_dirty()
                capture("settings_dirty", dialog.footer, extra={"save.tooltip": dialog.save_button.toolTip()})
                dialog.setup_extra("libreoffice")
            invalid = _invalid_settings(dialog)
            with _swap(dialog, "collect_values", invalid):
                dialog.update_dirty()
                capture("settings_invalid", dialog.footer, extra={"save.tooltip": dialog.save_button.toolTip()})
                dialog.save()
            texts = {}
            _record_calls(texts, "dialog", recorder.take())
            program = QWidget()
            program.setObjectName("programPage")
            from PySide6.QtWidgets import QVBoxLayout

            layout = QVBoxLayout(program)
            dialog.program_page()
            dialog.app_preferences.setParent(program)
            layout.addWidget(dialog.app_preferences)
            dialog.app_preferences.show()
            with _owned(own, program):
                program.show()
                try:
                    capture("settings_programs", program, extra=texts)
                finally:
                    program.close()
                    program.deleteLater()
            capture("settings_program_paths", _Empty(), extra=_program_path_texts(dialog, window))
        finally:
            dialog._dirty_ready = False
            dialog.reject()
            dialog.deleteLater()
            wait_ms(0)


def _invalid_settings(dialog):
    from .errors import ConfigurationError

    def collect():
        raise ConfigurationError(ERROR)

    return collect


def _program_path_texts(dialog, window):
    """Program path lines and option hints of the processing page, as the dialog sets them."""
    from PySide6.QtWidgets import QLabel

    from .external_tools import ToolInfo
    from .tool_states import status

    texts = {}
    dialog.path_status = {}
    with _swap(__import__("document_search.ui.settings_pages", fromlist=["program_fields"]),
               "program_fields", lambda dialog: None):
        for name, info in (("found", ToolInfo("tesseract", True, "5.3.3", TESSERACT,
                                              functional=True, **status("present"))),
                           ("missing", ToolInfo("ghostscript", False, **status("not_installed")))):
            dialog.show_program_path(info.identifier, info)
            texts[f"path_{name}"] = dialog.path_status[info.identifier].text()
    # Remembered terms in the search page.
    dialog.remembered_count = QLabel()
    dialog.remembered_reset = QLabel()
    runtime = window._runtime
    with _swap(runtime.related, "own_words", {"synthetic"}):
        dialog.refresh_remembered_count()
        texts["remembered_one"] = dialog.remembered_count.text()
    with _swap(runtime.related, "own_words", {"synthetic", "example"}):
        dialog.refresh_remembered_count()
        texts["remembered_two"] = dialog.remembered_count.text()
    return {key: _clean(value) for key, value in texts.items()}


# ------------------------------------------------------------------ banner


def _banner_states(capture, window, folder):
    from .external_tools import ToolInfo
    from .ui.startup_updates import StartupUpdates

    host = QWidget()
    host.setObjectName("bannerHost")
    host.resize(900, 120)
    from PySide6.QtWidgets import QVBoxLayout

    layout = QVBoxLayout(host)
    settings = QSettings(str(folder / "banner.ini"), QSettings.Format.IniFormat)
    banner = StartupUpdates(host, settings, lambda: None)
    layout.addWidget(banner.banner)
    host.show()
    try:
        update = dict(**_keys("update_available"))
        states = {key: ToolInfo(key, True, "1.0", available="2.0", **update)
                  for key in ("libreoffice", "tesseract", "ocrmypdf", "paddleocr", "ghostscript")}
        banner.present(states)
        capture("banner_programs", host)
        banner.signature = None
        banner.present({"ghostscript": states["ghostscript"]}, "9.9.9")
        capture("banner_application", host)
    finally:
        host.close()
        host.deleteLater()
        wait_ms(0)


# ------------------------------------------------------------------ download history


def _history_states(capture, recorder, window, own):
    from .ui.download_history import DownloadHistory

    hour = 3600
    rows = [
        dict(key="a", name="synthetic.pdf", identity="/example/synthetic.pdf", source="nas", size=2_400_000,
             nas_folder="/example", last_used=NOW - hour, loaded=NOW - hour, generation=1),
        dict(key="b", name="example.docx", identity="drive:example", source="drive", size=180_000,
             last_used=NOW - 20 * hour, loaded=NOW - 20 * hour, generation=1),
        dict(key="c", name="sample.txt", identity="/example/sample.txt", source="nas", size=900,
             last_used=NOW - 40 * 24 * hour, loaded=NOW - 40 * 24 * hour, generation=1),
    ]
    values = {"rows": []}

    def action(name, read, ready):
        if name == "ablage_liste":
            ready((values["rows"], sum(row["size"] for row in values["rows"]), 2_000_000_000, NOW, (), False))
        elif name == "ablage_entfernen":
            ready(values.get("failed", 0))

    model = SimpleNamespace(rows=())
    dialog = DownloadHistory(window, runtime=window._runtime, model=model, files=SimpleNamespace(), action=action)
    with _owned(own, dialog):
        dialog.show()
        try:
            capture("history_empty", dialog, extra=_menu_texts(dialog))
            values["rows"] = rows
            dialog.refresh()
            capture("history_filled", dialog, extra=_menu_texts(dialog))
            dialog.table.selectRow(0)
            capture("history_selected", dialog, extra=_menu_texts(dialog))
            values["failed"] = 1
            dialog.remove(rows[:1])
            capture("history_failed_one", dialog, keep=lambda key: "Banner" in key)
            values["failed"] = 2
            dialog.remove(rows[:2])
            capture("history_failed_two", dialog, keep=lambda key: "Banner" in key)
            dialog.remove((), None, True)
            texts = {}
            _record_calls(texts, "clear", recorder.take())
            capture("history_clear", _Empty(), extra=texts)
        finally:
            dialog.close()
            dialog.deleteLater()
            wait_ms(0)


def _menu_texts(dialog):
    dialog.update_actions()
    texts = {}
    for number, action in enumerate(dialog.delete_menu.actions()):
        texts[f"delete_menu[{number}].text"] = _clean(action.text())
        if action.toolTip() and action.toolTip() != action.text().replace("&", ""):
            texts[f"delete_menu[{number}].tooltip"] = _clean(action.toolTip())
    return texts


# ------------------------------------------------------------------ processing tasks


def _task_states(capture, window, own):
    from .ocr.abbyy_tasks import TaskFile
    from .ui.processing_tasks import ProcessingTasks

    updates = window.tool_updates
    owner = QDialog(window)
    owner.setObjectName("tasksHost")
    owner.resize(900, 700)
    owner.config = replace(window.config, abbyy_task_name="")
    owner.update_dirty = lambda: None
    from PySide6.QtWidgets import QVBoxLayout

    layout = QVBoxLayout(owner)
    folder = Path("C:/Users/example/Hotfolder")
    ready = TaskFile(folder / "synthetic.xml", "synthetic", valid=True, incoming="C:/in", outgoing="C:/out",
                     mrc=False, jpeg=90)
    unknown = TaskFile(folder / "example.xml", "example", valid=True, unknown=True)
    broken = TaskFile(folder / "sample.xml", "sample", problems=("synthetic",))
    with _swap(ProcessingTasks, "poll", lambda self: None), \
            _swap(updates, "select_abbyy_task", lambda name: None), \
            _swap(updates, "ensure_checked", lambda key: None):
        for name, tasks in (("tasks_empty", ()), ("tasks_listed", (ready, unknown, broken))):
            updates.abbyy_tasks = tasks
            panel = ProcessingTasks(owner, parent=owner)
            panel.owner = window
            layout.addWidget(panel)
            panel.refresh()
            with _owned(own, owner):
                owner.show()
                try:
                    capture(name, owner)
                    if tasks:
                        panel.clicked(1, 2)
                        capture("tasks_default", owner, keep=lambda key: "TableWidget" in key)
                finally:
                    owner.hide()
                    panel.timer.stop()
                    panel.setParent(None)
                    panel.deleteLater()
                    wait_ms(0)
    updates.abbyy_tasks = ()
    owner.deleteLater()


# ------------------------------------------------------------------ pseudo language


def measured_setup_tools(*, own=None):
    from .testlauf_44_43_a import measure_snapshot

    return measure_snapshot(lambda inspect: setup_tool_texts(inspect=inspect, own=own), pseudo_defects)


# Invented values the snapshot shows; none of them is interface text.
SAMPLE_VALUES = frozenset({
    "tester", "example", "synthetic", "sample", "synthetic.pdf", "example.docx", "sample.txt", "/example",
    URL, ERROR, "12", *PATHS.values(), "C:/in", "C:/out",
    # Program, product and format names are the same in every language.
    "Document Search for Synology", "LibreOffice", "Tesseract", "OCRmyPDF", "PaddleOCR", "Ghostscript",
    "ABBYY FineReader", "OpenThesaurus", "GitHub", "WinGet", "Synology Drive", "Drive", "ABBYY Hot Folder",
    # License names.
    "MIT", "MPL 2.0", "Apache 2.0",
})
# Widgets of other parts of task 43 (D2, D3); the German comparison covers them, the pseudo check does not.
FOREIGN_WIDGETS = frozenset({"StoragePage", "LoginFields"})


def foreign_key(key):
    # Qt translates the standard buttons of QDialogButtonBox with its own catalog.
    return any(f"/{name}" in key for name in FOREIGN_WIDGETS) or "/QDialogButtonBox/" in key
_NUMBER = re.compile(r"[\d.,:/\s×–-]+(?: ?(?:Bytes|KB|MB|GB|kB|%))?")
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
            remaining = remaining.strip(" :.;,·()\n–-→×*„“‚‘\"'/+|…")
            if remaining and not _NUMBER.fullmatch(remaining):
                missing[f"{state}/{key}"] = text
    return missing


def write_reference():
    """Record the German reference; only before a deliberate change of German texts."""
    from . import i18n

    app = QApplication.instance() or QApplication([])
    with i18n.using_language(app, "de"):
        states = setup_tool_texts()
    BASELINE.write_text(json.dumps(states, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    write_reference()
