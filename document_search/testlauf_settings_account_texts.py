"""Synthetic account, sign-in and storage settings shared by the test suite and Testlauf.

The snapshot covers the account list (empty, several accounts with a disabled
account and an expired session), the add-account assistant on each step with
valid and missing input, a failed sign-in and the two-factor field, the saved
credentials of the connection page, the NAS page (reachable, not reachable,
without account management), the storage locations with local and network
mappings, their check states, conflicts and notes, the Windows sign-ins of the
storage page and the storage legend.

Every value is invented: no NAS, no network, no Windows credential store and no
Windows connection is reached. Background jobs are queued by a fake ``submit``
and answered in the GUI thread with invented results; message boxes and modal
dialogs are recorded instead of shown. Synthetic errors stay out of the
diagnostics.
"""

from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace

from PySide6.QtCore import QRect, QSettings, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QDialog, QTableView, QWidget

from .text_snapshot import isolated, normalized, widget_texts
from .testlauf_wait import wait_ms
from .ui.theme import apply_application_style


BASELINE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "texte_de" / "einstellungen_konten.json"
NAS = "https://nas.example.invalid:5001"
OTHER_NAS = "https://nas2.example.invalid:5001"
SERVER = "nas.example.invalid"
ALIAS = "nas-alias.example.invalid"
ADDRESS = "192.0.2.10"
PUBLIC = "203.0.113.20"
DRIVE_FOLDER = "C:\\Users\\example\\SynologyDrive"
ERROR = "Synthetic error 4711."
# 2026-03-05 12:00 UTC: the shown date is the same in every time zone from UTC-11 to UTC+11.
VERIFIED = 1_772_712_000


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
    """Register a window with the current Testlauf step while it is shown (see testlauf_ocr_texts)."""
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

    previous = diagnostics.failure, workers.failure, diagnostics.event

    def ignore(*args, **values):
        return None

    diagnostics.failure = workers.failure = diagnostics.event = ignore
    try:
        yield
    finally:
        diagnostics.failure, workers.failure, diagnostics.event = previous


def _segment(value):
    return re.sub(r"[/%.~\[\]]", lambda match: f"%{ord(match[0]):03d}", str(value))


# ------------------------------------------------------------------ invented services


class _Sessions:
    def __init__(self, state="Verbunden", verified=None):
        self.state = state
        self.last_verified_at = verified
        self.trial_active = False
        self.signed_out = False

    def keepalive_state(self):
        # Interface of task 43 D2b: a key and the interval, worded by the settings window.
        return "active", 300

    def retry_keepalive(self):
        pass


class _Vault:
    def __init__(self, *, password=False, device=False, online=False):
        self.saved_password, self.trusted, self.online = password, device, online

    def password(self):
        return "synthetic" if self.saved_password else None

    def device(self):
        return "synthetic" if self.trusted else None

    def session(self):
        return "synthetic" if self.online else None

    def remember_password(self, value):
        self.saved_password = bool(value)

    def forget_trust(self):
        self.trusted = False


class _NasService:
    """Folders and sessions of an invented NAS account."""

    ROOTS = ({"path": "/music", "name": "music"}, {"path": "/photo", "name": "photo"},
             {"path": "/home", "name": "home"}, {"path": "/Beispielordner", "name": "Beispielordner"})

    def __init__(self, config, *, state="Verbunden", verified=VERIFIED, password=True, device=False):
        self.config = config
        self.session_manager = _Sessions(state, verified)
        self.credentials = _Vault(password=password, device=device)
        self.reachable = True

    def sessions(self):
        return self.session_manager

    def vault(self):
        return self.credentials

    def check_connection(self):
        if not self.reachable:
            from .errors import SearchError
            raise SearchError(ERROR)

    def close(self):
        pass

    def logout(self):
        pass


def _service_class():
    from .testlauf_main_window_texts import SnapshotService

    class Service(SnapshotService):
        """The demo service; ``sessions`` and ``vault`` are added once the main window is built."""

        def check_connection(self):
            pass

        def logout(self):
            pass

        def locations(self, cancelled):
            return list(_NasService.ROOTS)

        def folders(self, path, cancelled, offset=0):
            return {"folders": [], "next_offset": None}

        def indexed_folders(self, cancelled):
            return []

    return Service


class _Jobs:
    """Background jobs of ``submit``: queued, then answered in the GUI thread."""

    def __init__(self):
        self.queue = []

    def submit(self, widget, kind, operation, callback, failed=None, **options):
        self.queue.append((kind, operation, callback, failed))
        return SimpleNamespace(cancelled=threading.Event())

    def run(self, **answers):
        """Run the queued operations; ``answers[kind]`` replaces a result, or raises it when it is an exception."""
        from .errors import SearchError

        while self.queue:
            kind, operation, callback, failed = self.queue.pop(0)
            try:
                if kind in answers:
                    value = answers[kind]
                    if isinstance(value, BaseException):
                        raise value
                else:
                    value = operation(threading.Event())
            except (SearchError, OSError) as error:
                if failed is not None:
                    failed(str(error))
                continue
            callback(value)

    def drop(self):
        self.queue.clear()


# ------------------------------------------------------------------ capture helpers


class _Recorder:
    """Message boxes and modal dialogs: texts recorded, answers given (default: declined)."""

    def __init__(self, own):
        self.own = own
        self.calls = []
        self.answers = []

    def ask(self, parent, title, text, *args, **kwargs):
        from .ui.message_dialog import MessageBox

        self.calls.append(dict(title=title, text=text))
        answer = self.answers.pop(0) if self.answers else None
        return MessageBox.StandardButton.Yes if answer else MessageBox.StandardButton.No

    def dialog(self, dialog):
        with _owned(self.own, dialog):
            dialog.show()
            wait_ms(25)
            texts = widget_texts(dialog)
            _cells(dialog, texts)
            self.calls.append(texts)
            dialog.hide()
        return QDialog.DialogCode.Rejected

    def message_dialog(self, dialog):
        from .ui.message_dialog import StandardButton

        self.dialog(dialog)
        answer = self.answers.pop(0) if self.answers else None
        if answer is None:
            dialog.chosen = StandardButton.Cancel
            return QDialog.DialogCode.Rejected
        dialog.chosen = answer
        return QDialog.DialogCode.Accepted

    def take(self):
        calls, self.calls = self.calls, []
        result = {}
        for number, call in enumerate(calls, 1):
            for key, value in call.items():
                result[f"call.{number}.{key}"] = normalized(value)
        return result


def _cells(root, texts):
    """Table cells and their tooltips: visible text the widget collector leaves out."""
    roles = ((Qt.ItemDataRole.DisplayRole, ""), (Qt.ItemDataRole.ToolTipRole, ".tooltip"))
    for view in root.findChildren(QTableView):
        if not view.isVisibleTo(root) or view.model() is None:
            continue
        model = view.model()
        layout = getattr(view, "column_layout", None)
        table_key = getattr(layout(), "key", None) if callable(layout) else None
        name = _segment(view.objectName() or table_key or type(view).__name__)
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
                        texts[f"{name}.cell[{row}][{column}]{suffix}"] = normalized(value)
                chips = index.data(_chips_role())
                for number, chip in enumerate(chips or ()):
                    text = chip[0] if isinstance(chip, (tuple, list)) else chip
                    if isinstance(text, str) and text.strip():
                        texts[f"{name}.cell[{row}][{column}].chip[{number}]"] = normalized(text)


def _chips_role():
    from .ui.kit.table import CHIPS_ROLE

    return CHIPS_ROLE


def _disabled_tooltips(root, texts):
    """Reasons of disabled buttons are tooltips the collector already records; nothing to add."""
    return texts


# ------------------------------------------------------------------ configuration


def _accounts_config(*, disabled=True):
    from .config.accounts import Account
    from .config.settings import Config
    from .drive.paths import PathMapping

    main = Config(dsm_url=NAS, username="synthetic", network_servers=(ALIAS, ADDRESS, PUBLIC),
                  local_mappings=(PathMapping("/home/Drive", DRIVE_FOLDER),),
                  smb_mappings=(PathMapping("/music", f"\\\\{SERVER}\\music"),
                                PathMapping("/photo", "Z:\\")))
    second = Config(dsm_url=NAS, username="synthetic-other")
    third = Config(dsm_url=OTHER_NAS, username="synthetic", account_disabled=disabled)
    accounts = main.with_account_settings()
    first = replace(accounts.accounts[0], name="Synthetic")
    return replace(accounts, accounts=(first, Account.from_config(second, name="Synthetic B", used=("blau",)),
                                       Account.from_config(third, name="Synthetic C", used=("blau", "gruen"))))


def _window(folder, config):
    from .config.settings import SettingsStore
    from .testlauf_main_window_texts import SnapshotToolCatalog
    from .ui.main_window import MainWindow
    from .ui.result_paint_metrics import unmeasured_views

    layout = QSettings(str(folder / "layout.ini"), QSettings.Format.IniFormat)
    layout.setValue("preview_visible", False)
    store = SettingsStore(folder / "settings.json")
    store.save(config)
    with unmeasured_views():
        window = MainWindow(config, store, service=_service_class()(config), demo=True, layout_settings=layout,
                            tool_catalog=SnapshotToolCatalog(), initial_screen_area=QRect(0, 0, 800, 800))
    window.setFont(QFont("Sans Serif", 10))
    services = {}

    def factory(account_config):
        key = (account_config.dsm_url, account_config.username)
        if key not in services:
            services[key] = _NasService(account_config, state="Sitzung abgelaufen" if key[1] == "synthetic-other"
                                        else "Verbunden", password=key[1] != "synthetic-other")
        return services[key]

    window._runtime.service_factory = factory
    # Added after the main window has set up its own session handling for the demo.
    main = window.service
    main.session_manager = _Sessions(verified=VERIFIED)
    main.credentials = _Vault(password=True, device=True)
    main.sessions = lambda: main.session_manager
    main.vault = lambda: main.credentials
    window.snapshot_services = services
    return window


# The frame keeps saved layout values, installed programs and the network out of the snapshot.
@isolated()
def settings_account_texts(*, inspect=None, own=None):
    """Capture the account, sign-in and storage settings in their main states without a NAS."""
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
    from .ui import (account_line, add_account, credential_panel, message_dialog, settings_accounts, settings_nas,
                     settings_storage_accounts, storage_controller, storage_mappings)
    from .ui import deferred

    recorder = _Recorder(own)
    jobs = _Jobs()

    def capture(name, root, *, measure=None, extra=None):
        # Widget creation, font matching and wrapped rows settle in queued layout passes.
        wait_ms(25)
        if inspect is not None:
            inspect(name, measure or root)
        texts = widget_texts(root)
        _cells(root, texts)
        if extra:
            texts.update({key: normalized(value) for key, value in extra.items()})
        if not texts:
            raise AssertionError(f"No visible text captured: {name}")
        states[name] = texts

    with ExitStack() as stack:
        for name in ("warning", "question", "information"):
            stack.enter_context(_swap(message_dialog.MessageBox, name, staticmethod(recorder.ask)))
        stack.enter_context(_swap(message_dialog.MessageDialog, "exec", lambda dialog: recorder.message_dialog(dialog)))
        stack.enter_context(_swap(QDialog, "exec", lambda dialog: recorder.dialog(dialog)))
        for module in (deferred, add_account, settings_accounts, settings_nas):
            stack.enter_context(_swap(module, "submit", jobs.submit))
        context = SimpleNamespace(capture=capture, recorder=recorder, jobs=jobs, own=own, folder=folder,
                                  states=states, stack=stack)
        _account_states(context)
        _add_account_states(context)
        _connection_states(context)
        _storage_states(context)
        _legend_states(context)


# ------------------------------------------------------------------ settings dialog


@contextmanager
def _settings(context, config, page, *, controls=True):
    """A settings window on ``page`` with a demo main window as parent; ``controls=False`` without account management."""
    from .ui import storage_controller
    from .ui.dialogs import SettingsDialog

    window = _window(context.folder, config)
    controller_jobs = []

    def run(controller, kind, operation, receiver=None):
        controller_jobs.append((kind, operation, receiver))
        return len(controller_jobs)

    try:
        with _owned(context.own, window), _swap(storage_controller.StorageController, "run", run):
            window.setFixedSize(1200, 800)
            window.show()
            wait_ms(0)
            if not controls:
                window.account_controls = None
            dialog = SettingsDialog(window.config, window, defer_build=True)
            window.settingsFlow.cached_dialog = None
            dialog.controller_jobs = controller_jobs
            # The storage controller of the main window reports to this window.
            window.settings_dialog = dialog
            with _owned(context.own, dialog):
                dialog.resize(950, 680)
                dialog.tabs.set_page(page)
                if page == "connection":
                    # The address check starts 500 ms after the address changes. On a slow machine it
                    # would run during a capture ("Wird geprüft"); the snapshot starts it explicitly.
                    dialog.connection_timer.setInterval(24 * 3600 * 1000)
                dialog.show()
                wait_ms(25)
                try:
                    yield window, dialog
                finally:
                    window.settings_dialog = None
                    context.jobs.drop()
                    controller_jobs.clear()
                    dialog._dirty_ready = False
                    dialog.reject()
                    dialog.deleteLater()
                    wait_ms(0)
    finally:
        window.close()
        deadline = 200
        while not getattr(window, "_close_ready", False) and deadline:
            wait_ms(10)
            deadline -= 1
        window.deleteLater()
        wait_ms(0)


def _page(dialog, key):
    """The page of ``key``; on the connection page without the section for all NAS (task 43 D2b)."""
    host = dialog._page_hosts[key]
    if key == "connection":
        from .ui.kit import Section

        body = host.widget()
        for section in body.findChildren(Section):
            if section.parentWidget() is body and section is not dialog.nas_devices.details and \
                    section.isVisibleTo(body) and dialog.nas_devices.table not in section.findChildren(QWidget):
                section.hide()
    return host


def _account_states(context):
    from .config.settings import Config

    capture, jobs, recorder = context.capture, context.jobs, context.recorder
    # Without any account: the first start before the setup.
    with _settings(context, Config(), "accounts") as (window, dialog):
        jobs.run()
        capture("accounts_empty", _page(dialog, "accounts"))
    config = _accounts_config()
    with _settings(context, config, "accounts") as (window, dialog):
        accounts = dialog.account_settings
        jobs.run()
        capture("accounts_main", _page(dialog, "accounts"))
        # The second account of the same NAS: session expired, password not saved.
        accounts.table.setCurrentCell(1, 0)
        jobs.run()
        capture("accounts_expired", _page(dialog, "accounts"))
        # Device trusted, never confirmed.
        service = window._runtime.service_for_account(accounts.identifier)
        service.credentials.trusted = True
        service.session_manager.last_verified_at = None
        accounts.select()
        jobs.run()
        capture("accounts_trusted", _page(dialog, "accounts"))
        # The disabled account on another NAS.
        accounts.table.setCurrentCell(2, 0)
        jobs.run()
        capture("accounts_disabled", _page(dialog, "accounts"))
        # Credentials could not be read.
        accounts.table.setCurrentCell(0, 0)
        jobs.run(account_credentials_state=None)
        capture("accounts_unread", _page(dialog, "accounts"))
        # Notices: other settings unsaved, a failed action, a duplicate account.
        with _swap(dialog.save_button, "isEnabled", lambda: True):
            accounts.add()
            capture("accounts_unsaved_first", _page(dialog, "accounts"))
        from .errors import ConfigurationError

        def refuse():
            raise ConfigurationError(ERROR)

        accounts.apply(refuse)
        capture("accounts_action_failed", _page(dialog, "accounts"))
        accounts.drafts[accounts.identifier] = (NAS, "synthetic-other", "Synthetic", "blau")
        try:
            accounts.apply_drafts(accounts.config())
        except ConfigurationError as error:
            accounts.show_notice(str(error))
        accounts.drafts.clear()
        capture("accounts_duplicate", _page(dialog, "accounts"))
        # Removing a saved password reports a failure.
        accounts.forget("password")
        jobs.run(account_credentials_remove=OSError(ERROR))
        capture("accounts_remove_failed", _page(dialog, "accounts"))
        # A draft changes the title of the account section.
        accounts.name.setText("Synthetic D")
        capture("accounts_draft", _page(dialog, "accounts"))
        recorder.take()


def _add_account_states(context):
    from .ui.add_account import AddAccountDialog

    capture, jobs, recorder = context.capture, context.jobs, context.recorder
    config = _accounts_config(disabled=False)
    with _settings(context, config, "accounts") as (window, dialog):
        controls = window.account_controls
        edits = []

        def edit(identifier, draft, name, color):
            from .config.accounts import Account

            account = Account.from_config(draft, name=name, color=color)
            runtime = controls.runtime
            current = runtime.config.with_account_settings()
            if account.id not in {item.id for item in current.accounts}:
                runtime.config = replace(current, accounts=(*current.accounts, account))
            edits.append(account.id)
            return account.id

        with _swap(controls, "edit", edit), _swap(window.connection, "confirm_success", lambda: None):
            # Existing NAS, filled in.
            wizard = AddAccountDialog(controls, dialog)
            with _owned(context.own, wizard):
                wizard.show()
                capture("add_existing", wizard)
                # New NAS without an address: the address error.
                wizard.mode.set_value("new")
                wizard.next()
                capture("add_missing_address", wizard)
                # Detected web addresses, none detected, detection failed.
                wizard.address.setText(NAS)
                wizard.detect_addresses()
                jobs.run(account_portals={"drive": ("alias", f"https://{SERVER}/drive"),
                                          "photos": ("alias", f"https://{SERVER}/photo")})
                capture("add_detected", wizard)
                wizard.detect_addresses()
                jobs.run(account_portals={})
                capture("add_none_detected", wizard)
                wizard.detect_addresses()
                jobs.run(account_portals=OSError(ERROR))
                capture("add_detection_failed", wizard)
                # Without a user name.
                wizard.address.setText("https://nas3.example.invalid:5001")
                wizard.next()
                capture("add_missing_user", wizard)
                # Step 2: sign-in, without a password, two-factor code, running, failed.
                wizard.user.setText("synthetic")
                wizard.next()
                capture("add_login", wizard)
                wizard.next()
                capture("add_login_without_password", wizard)
                wizard.credentials.otp_row.set_visible(True)
                capture("add_login_two_factor", wizard)
                wizard.credentials.password.setText("synthetic")
                wizard.next()
                capture("add_login_running", wizard)
                jobs.run(account_add_login=False)
                # Step 3: storage locations of the new account (nothing assigned yet).
                capture("add_storage", wizard)
                recorder.take()
                wizard.done(0)
                wizard.deleteLater()
            # A further account on a NAS where another account maps storage: opens over HTTPS.
            wizard = AddAccountDialog(controls, dialog)
            with _owned(context.own, wizard):
                wizard.show()
                wizard.existing.setCurrentIndex(wizard.existing.findText(NAS))
                wizard.user.setText("synthetic-third")
                wizard.next()
                wizard.start_login(False)
                jobs.run()
                capture("add_storage_peer", wizard)
                wizard.done(0)
                wizard.deleteLater()
            # Signed in.
            wizard = AddAccountDialog(controls, dialog, new_nas=True)
            with _owned(context.own, wizard):
                wizard.show()
                capture("add_new_nas", wizard)
                wizard.address.setText("https://nas4.example.invalid:5001")
                wizard.user.setText("synthetic")
                wizard.next()
                wizard.credentials.password.setText("synthetic")
                wizard.next()
                jobs.run(account_add_login=True)
                capture("add_signed_in", wizard)
                wizard.done(0)
                wizard.deleteLater()
        recorder.take()


# ------------------------------------------------------------------ connection page


class _CredentialStore:
    """Credential metadata of an invented Windows account; never reads a value."""

    entries = ()

    def enumerate(self, current=None):
        return tuple(type(self).entries)


def _credential_entries(config):
    from .auth.credential_metadata import LEGACY, describe
    from .auth.credentials import namespace

    created = json.dumps(dict(schema=1, nas=NAS, user="synthetic", created="2026-03-05T12:00:00+00:00"))
    other = json.dumps(dict(schema=1, nas="https://nas5.example.invalid:5001", user="synthetic-gone",
                            created="2026-03-04T12:00:00+00:00"))
    scope = namespace(NAS, "synthetic")
    gone = namespace("https://nas5.example.invalid:5001", "synthetic-gone")
    rows = [describe(scope + "/password", 1, "synthetic", created, current=config),
            describe(scope + "/device", 1, "synthetic", created, current=config),
            describe(scope + "/session", 1, "synthetic", created, current=config),
            describe(gone + "/session", 1, "synthetic-gone", other, current=config),
            describe(gone + "/password", 1, "synthetic-gone", "", current=config),
            describe(LEGACY + "/https://nas5.example.invalid:5001|synthetic-gone|passwort", 1,
                     "https://nas5.example.invalid:5001|synthetic-gone|passwort", "", current=config),
            describe("SynologyDocumentSearch/Synthetic/unknown", 1, "", "", current=config)]
    return tuple(row for row in rows if row is not None)


class _CredentialJobs:
    """``credential_panel.submit``: queued, answered in the GUI thread."""

    def __init__(self):
        self.queue = []
        self.counter = 0

    def submit(self, owner, operation, completed, failed, finished, *, receiver=None, owner_completed=None):
        self.counter += 1
        self.queue.append((operation, completed, failed, finished, owner_completed))
        return self.counter

    def run(self, error=None):
        from .errors import SearchError

        while self.queue:
            operation, completed, failed, finished, owner_completed = self.queue.pop(0)
            try:
                if error is not None:
                    raise error
                value = operation(threading.Event())
            except (SearchError, OSError) as problem:
                failed(str(problem))
            else:
                completed(value)
                if owner_completed is not None:
                    owner_completed(value)
            finished()


def _connection_states(context):
    from .ui import credential_panel
    from .ui.credential_panel import CredentialPanel, offer_legacy_cleanup

    capture, jobs, recorder = context.capture, context.jobs, context.recorder
    config = _accounts_config(disabled=False)
    credentials = _CredentialJobs()
    removal = {"unconfirmed": 0, "deleted": 1}
    with _swap(credential_panel, "submit", credentials.submit), \
            _swap(credential_panel, "remove_entries", lambda *args: dict(removal)), \
            _swap(_CredentialStore, "entries", _credential_entries(config)):
        with _settings(context, config, "connection") as (window, dialog):
            dialog.connection_timer.stop()
            nas = dialog.nas_devices
            panel = dialog.credentials
            # The page's own reading of the Windows credential store is replaced by invented metadata.
            credentials.queue.clear()
            panel.active = None
            panel.factory = _CredentialStore
            panel.loaded = False
            panel.reload()
            host = _page(dialog, "connection")
            capture("connection_checking", host)
            credentials.run()
            jobs.drop()
            capture("connection_not_checked", host)
            # Reachable, checking, not reachable, address error, detection results.
            nas.reachability[NAS] = True
            nas.load(NAS)
            capture("connection_reachable", host)
            nas.check()
            capture("connection_check_running", host)
            jobs.run(nas_address_check=False)
            capture("connection_unreachable", host)
            nas.probe()
            jobs.run(nas_portals={"drive": ("alias", f"https://{SERVER}/drive")})
            capture("connection_detected", host)
            nas.probe()
            jobs.run(nas_portals=OSError(ERROR))
            capture("connection_detection_failed", host)
            dialog.url.setText("nas example")
            nas.probe()
            capture("connection_address_error", host)
            dialog.url.setText(NAS)
            with _swap(dialog.save_button, "isEnabled", lambda: True):
                nas.add_nas()
            capture("connection_unsaved_first", host)
            from .errors import ConfigurationError

            def refuse(address, parent):
                raise ConfigurationError(ERROR)

            with _swap(window.account_controls, "remove_nas", refuse):
                nas.remove_nas()
            capture("connection_remove_failed", host)
            # The other NAS of the list.
            nas.table.setCurrentCell(1, 0)
            capture("connection_other_nas", host)
            # Removing saved sign-ins: questions, results and a failure.
            recorder.answers = [True]
            panel.other_action(0, 5)
            recorder.answers = [True]
            credentials.run()
            capture("connection_credential_removed", host, extra=recorder.take())
            panel.status.setText("")
            panel.loaded = True
            panel.entries = _credential_entries(config)
            panel.refresh_actions()
            panel.refresh_other()
            recorder.answers = [True]
            panel.remove(True)
            credentials.run(error=OSError(ERROR))
            capture("connection_credential_failed", host, extra=recorder.take())
            # No other sign-ins.
            with _swap(_CredentialStore, "entries", ()):
                panel.loaded = False
                panel.reload()
                credentials.run()
                capture("connection_credentials_empty", host)
            # Without the Windows credential store (other systems).
            with _swap(credential_panel, "os", SimpleNamespace(name="posix")):
                panel.factory = credential_panel.WindowsMetadataStore
                panel.loaded = False
                panel.reload()
                capture("connection_credentials_unavailable", host)
                panel.factory = _CredentialStore
        # The sign-in overview without the main window: saved password, trusted device and session.
        with _settings(context, config, "connection") as (window, dialog):
            dialog.connection_timer.stop()
            credentials.queue.clear()
            panel = CredentialPanel(dialog, factory=_CredentialStore)
            panel.owner = window
            panel.dialog = dialog
            panel.reload()
            credentials.run()
            with _owned(context.own, panel):
                panel.resize(820, 560)
                panel.show()
                window.service.session_manager.last_verified_at = VERIFIED
                panel.refresh_actions()
                capture("credentials_overview", panel)
                window.service.session_manager.last_verified_at = None
                panel.refresh_actions()
                capture("credentials_unconfirmed", panel)
                recorder.answers = [True]
                with _swap(window, "cancel_search", lambda: None), \
                        _swap(window.transfers, "cancel", lambda: None):
                    removal.update(unconfirmed=1, deleted=0)
                    panel.remove(False, "password")
                    credentials.run()
                    removal.update(unconfirmed=0, deleted=1)
                capture("credentials_unconfirmed_removal", panel, extra=recorder.take())
                panel.hide()
            panel.deleteLater()
            jobs.drop()
            # Old lab sign-ins at start-up: question, removal, saving failed.
            shown = []
            status = SimpleNamespace(setText=shown.append)
            owner = SimpleNamespace(demo=False, config=replace(window.config, legacy_credentials_checked=False),
                                    status=status, settings_store=SimpleNamespace(save=_raise(OSError(ERROR))))
            recorder.answers = [True]
            offer_legacy_cleanup(owner, factory=_CredentialStore)
            credentials.run()
            capture("legacy_cleanup", _Empty(), extra={**recorder.take(),
                                                       **{f"status.{number}": text for number, text in enumerate(shown, 1)}})
        # NAS page without account management. The sign-in overview shows the state of a system
        # without the Windows credential store on every system: nothing reads the real store.
        with _swap(credential_panel, "os", SimpleNamespace(name="posix")), \
                _settings(context, config, "connection", controls=False) as (window, dialog):
            dialog.connection_timer.stop()
            credentials.queue.clear()
            capture("connection_without_accounts", _page(dialog, "connection"))
    # A single NAS: it cannot be removed.
    from .config.settings import Config
    with _swap(credential_panel, "submit", credentials.submit), \
            _swap(credential_panel, "os", SimpleNamespace(name="posix")):
        with _settings(context, Config(dsm_url=NAS, username="synthetic"), "connection") as (window, dialog):
            dialog.connection_timer.stop()
            credentials.queue.clear()
            capture("connection_single_nas", _page(dialog, "connection"))


class _Empty(QWidget):
    """A root without widgets for recorded texts."""


def _raise(error):
    def call(*args, **kwargs):
        raise error
    return call


# ------------------------------------------------------------------ storage page


def _storage_states(context):
    from .drive.account_bindings import Bindings, DriveTask
    from .drive.inventory import InventorySnapshot
    from .drive.share_probe import ShareProbe
    from .drive.windows_shares import Connection
    from .ui import storage_controller

    capture, jobs, recorder = context.capture, context.jobs, context.recorder
    config = _accounts_config(disabled=False)
    music = Connection(f"\\\\{SERVER}\\music", "Z:", "synthetic")
    photo = Connection(f"\\\\{SERVER}\\photo", "Y:", "synthetic", remembered=True, connected=False)
    other = Connection(f"\\\\{ALIAS}\\home", "X:", "synthetic-other", remembered=True, connected=False)
    task = DriveTask("home", "/home/Drive", DRIVE_FOLDER, False, 1)
    bindings = Bindings(drive_user="synthetic", drive_tasks=(task,), known_servers=frozenset({SERVER, ALIAS}))
    with _settings(context, config, "storage") as (window, dialog):
        storage = window.storage
        accounts = dialog.storage_accounts
        # Windows connections are neither resolved nor removed.
        dialog.share_backend = SimpleNamespace(resolve=lambda path: path, disconnect=lambda row: None,
                                               connections=lambda server, cancelled: ())
        host = _page(dialog, "storage")
        dialog.controller_jobs.clear()
        capture("storage_windows_loading", host)
        scope = (NAS, "synthetic")
        # Windows connections, Drive Client and owners of the sign-ins.
        storage.windows_pending = 1
        storage.completed(1, "storage_windows", (scope, (music, photo, other), bindings,
                                                 {SERVER: accounts.config.account_id}))
        storage.windows_pending = None
        capture("storage_mapped", host)
        # Check results of the three mappings.
        rows = {dialog.mappings.item(row, 0).text(): dialog.mapping_root(row) for row in range(dialog.mappings.rowCount())}
        dialog.mapping_checked("/home/Drive", rows["/home/Drive"], ShareProbe("ready", "C:"))
        dialog.mapping_checked("/music", rows["/music"], ShareProbe("ready", "Z:", "synthetic"))
        dialog.mapping_checked("/photo", rows["/photo"], ShareProbe("disconnected", "Z:", reason="drive_disconnected"))
        capture("storage_checked", host)
        for name, result in (("storage_denied", ShareProbe("denied", reason="access_denied")),
                             ("storage_unreachable", ShareProbe("unreachable", reason="server_unreachable")),
                             ("storage_without_letter", ShareProbe("ready", "", "synthetic")),
                             ("storage_disconnected", ShareProbe("disconnected", "", reason="drive_disconnected")),
                             ("storage_unchecked", ShareProbe("unchecked"))):
            dialog.mapping_checked("/music", rows["/music"], result)
            capture(name, host)
        dialog.mapping_checked("/music", rows["/music"], False)
        capture("storage_unreachable_plain", host)
        # Reading the NAS folders: three steps, then found, missing and unchecked folders.
        for step in (1, 2, 3):
            dialog.apply_inventory(InventorySnapshot((dict(path="/music", status="checking"),), (), False, step=step))
            capture(f"storage_reading_{step}", host)
        shares = (dict(path="/music", status="not_assigned"), dict(path="/video", status="new"),
                  dict(path="/home/synthetic", status="visibility_unchecked"),
                  dict(path="/Beispielordner", status="gone"),
                  dict(path="/Teil", status="not_assigned", source="observed"))
        note = "read_home_partial"
        dialog.apply_inventory(InventorySnapshot(shares, (), False, note=note), probe=False)
        capture("storage_inventory", host)
        dialog.apply_inventory(InventorySnapshot(shares, (), True,
                                                 note="query_failed"),
                               probe=False)
        capture("storage_inventory_failed", host)
        # Failures of the controller: inventory, Windows connections, a mapping check.
        storage.pending = 7
        storage.failed(7, "storage_inventory", ERROR, False)
        capture("storage_query_failed", host)
        storage.failed(8, "storage_probe", ERROR, False)
        capture("storage_probe_failed", host)
        storage.failed(9, "storage_windows", ERROR, False)
        capture("storage_windows_failed", host)
        dialog.windows_loading.hide()
        # Messages of the mapping actions.
        dialog.mappings.setCurrentCell(0, 0)
        dialog.test_mapping()
        capture("storage_test_running", host)
        with _swap(storage, "matches_dialog", lambda: False):
            storage.refresh()
            capture("storage_refresh_unsaved", host)
            storage.browse()
            capture("storage_browse_unsaved", host)
        _browse(context, storage, dialog)
        capture("storage_browse_chosen", host)
        empty = next(row for row in range(dialog.mappings.rowCount()) if not dialog.mapping_root(row))
        dialog.mappings.setCurrentCell(empty, 0)
        dialog.test_mapping()
        capture("storage_test_without_path", host)
        # Remove a mapping: the question, with "Also remove from Windows".
        music_row = next(row for row in range(dialog.mappings.rowCount()) if dialog.mappings.item(row, 0).text() == "/music")
        dialog.mappings.setCurrentCell(music_row, 0)
        dialog.remove_mapping()
        capture("storage_remove_question", _Empty(), extra=recorder.take())
        # Windows sign-ins: every row with its buttons; sign out, connect results.
        texts = {}
        buttons = dict(connect=accounts.access_connect, logout=accounts.access_logout, manage=accounts.access_manage)
        for index in range(accounts.access_table.rowCount()):
            accounts.access_table.selectRow(index)
            for key, button in buttons.items():
                texts[f"row{index}.{key}"] = button.text()
                texts[f"row{index}.{key}.state"] = "enabled" if button.isEnabled() else "disabled"
                if not button.isEnabled() and button.toolTip():
                    texts[f"row{index}.{key}.tooltip"] = button.toolTip()
        capture("storage_access_buttons", _Empty(), extra=texts)
        server_row = next(index for index, entry in enumerate(accounts.access_rows) if entry.get("server") == SERVER)
        accounts.access_table.selectRow(server_row)
        accounts.logout_selected()
        alias_row = next(index for index, entry in enumerate(accounts.access_rows) if entry.get("server") == ALIAS)
        accounts.access_table.selectRow(alias_row)
        accounts.logout_selected()
        capture("storage_logout_questions", _Empty(), extra=recorder.take())
        _connect_results(context, accounts, dialog, host, other)
        # Switching the account: the other account's table is read; it has no mappings.
        accounts.select_account(accounts.config.accounts[1].id)
        dialog.set_account_loading("Synthetic B")
        capture("storage_switching", host)
        dialog.set_account_loading("")
        capture("storage_other_account", host)
        # Unsaved mappings of two accounts in the footer.
        dialog.add_mapping("/photo", "W:\\", "SMB")
        accounts.select_account(accounts.config.accounts[0].id)
        dialog.add_mapping("/video", "V:\\", "SMB")
        dialog.update_dirty()
        capture("storage_unsaved", dialog.footer)
        _account_line(context, dialog)
        jobs.drop()
    # Without mappings and Windows connections: first account of a new NAS.
    from .config.settings import Config
    with _settings(context, Config(dsm_url=NAS, username="synthetic"), "storage") as (window, dialog):
        host = _page(dialog, "storage")
        window.storage.windows_pending = 1
        window.storage.completed(1, "storage_windows", ((NAS, "synthetic"), (), Bindings(), {}))
        window.storage.windows_pending = None
        capture("storage_empty", host)
        dialog.set_storage_loading(1)
        capture("storage_empty_reading", host)
        jobs.drop()


def _browse(context, storage, dialog):
    """"Choose NAS folder": the folder dialog answers /video, the file dialog records its caption."""
    from .ui import nas_folder_dialog, storage_controller

    captions = []

    def directory(parent=None, caption="", *args):
        captions.append(caption)
        return DRIVE_FOLDER

    with _swap(nas_folder_dialog.NasFolderDialog, "exec", lambda browser: QDialog.DialogCode.Accepted), \
            _swap(nas_folder_dialog.NasFolderDialog, "selected_path", lambda browser: "/video"), \
            _swap(storage_controller.QFileDialog, "getExistingDirectory", directory):
        storage.browse()
    context.states["storage_browse_dialog"] = {f"caption.{number}": text for number, text in enumerate(captions, 1)}


def _connect_results(context, accounts, dialog, host, connection):
    """"Connect": without a saved password, failed, connected."""
    from .drive import share_autoconnect
    from .drive.windows_shares import WindowsShareError

    capture, jobs = context.capture, context.jobs
    server_row = next(index for index, entry in enumerate(accounts.access_rows) if entry.get("server") == ALIAS)
    with _swap(accounts, "share_passwords", lambda: (lambda account: None)), \
            _swap(accounts, "read_windows", lambda: None):
        accounts.access_table.selectRow(server_row)
        accounts.connect_selected()
        jobs.run(share_autoconnect=[dict(ergebnis="ohne_kennwort", konto="Synthetic B")])
        capture("storage_connect_without_password", host)
        share_autoconnect.reset()
        try:
            share_autoconnect.record_failure(connection.remote, connection.local, WindowsShareError(53), source="knopf",
                                             now=datetime(2026, 3, 5, 8, 30))
            accounts.connect_selected()
            jobs.run(share_autoconnect=[dict(ergebnis="fehlgeschlagen", konto="Synthetic B")])
            capture("storage_connect_failed", host)
            share_autoconnect.reset()
            accounts.connect_selected()
            jobs.run(share_autoconnect=[dict(ergebnis="fehlgeschlagen", konto="Synthetic B")])
            capture("storage_connect_failed_unknown", host)
        finally:
            share_autoconnect.reset()
        accounts.connect_selected()
        jobs.run(share_autoconnect=OSError(ERROR))
        capture("storage_connect_error", host)
    dialog.storage_error.hide()


def _account_line(context, dialog):
    """The account line of the storage and network share windows, with its menu."""
    from .ui.account_line import AccountLine

    line = AccountLine(dialog, lambda: None)
    line.resize(480, 40)
    with _owned(context.own, line):
        line.show()
        line.fill_menu()
        texts = {f"menu.{number}": action.text() for number, action in enumerate(line.menu.actions(), 1)}
        context.capture("account_line", line, extra=texts)
        line.hide()
    line.deleteLater()


def _legend_states(context):
    from .ui.storage_icons import StorageLegend

    legend = StorageLegend()
    with _owned(context.own, legend):
        legend.show()
        context.capture("storage_legend", legend)
        legend.hide()
    legend.deleteLater()


# ------------------------------------------------------------------ pseudo-language check


# Paths, names and values of the synthetic fixtures. Everything else must come
# from the catalogue: in the pseudo-language it is enclosed in brackets.
_FIXTURE_TEXT = re.compile(
    r"(?:Synthetic error 4711\.|nas example|\[[a-z ]+\]|https://[\w.:/-]+|\\\\[\w.\\ \n-]*|[A-Z]:\\?[\w.\\… -]*|/[\w/ -]+|"
    r"nas\d?(?:-alias)?\.example\.invalid|192\.0\.2\.10|203\.0\.113\.20|[Ss]ynthetic(?:-other|-third|-gone| [B-D])?|"
    r"music|photo|video|home|Beispielordner|Teil|Drive|"
    r"Synology Drive(?: Client)?|Synology Photos|File Station|DSM|SMB|HTTPS|UNC|"
    r"[\d\s/%,.:·—–×()\[\]+-]+|→|…|￼)"
)
_BRACKETED = re.compile(r"\[[^\[\]]*\]")
# Texts of the settings pages that belong to task 43 D2b (settings_pages.py, settings_structure.py);
# they share the connection and storage pages and are converted there.
OTHER_PARTS = frozenset({
    "Die Verbindung wird nach einer Änderung der Adresse automatisch geprüft.",
    "Erweitert", "CA-Datei und Netzwerk-Timeout", "Erweitert ein- oder ausklappen",
    "Eigene CA-Datei (optional, PEM)", "Netzwerk-Timeout", "Windows-Verbindungen werden gelesen …",
    "Zuordnungen", "Webadresse von Synology Drive",
})


def pseudo_defects(states):
    missing = {}
    for state, texts in states.items():
        for key, text in texts.items():
            if text in OTHER_PARTS or key.endswith(".state"):
                continue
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


def measured_settings_accounts(*, own=None):
    from .testlauf_44_43_a import measure_dialog

    clipped = []
    geometry = {}
    outside = []
    scroll_content = 0

    def inspect(state, root):
        nonlocal scroll_content
        if isinstance(root, _Empty):
            return
        _settle(root)
        result = measure_dialog(root, include_geometry=True)
        geometry.update((f"{state}/{key}", value) for key, value in result["text_geometrie"].items())
        clipped.extend(f"{state}/{key}" for key in result["abgeschnitten_ohne_tooltip"])
        outside.extend(f"{state}/{key}" for key in result["ausserhalb"])
        scroll_content += result["ausserhalb_in_bildlaufbereichen"]

    states = settings_account_texts(inspect=inspect, own=own)
    return {
        "texte": states,
        "texte_ohne_klammern": pseudo_defects(states),
        "abgeschnitten_ohne_tooltip": clipped,
        "text_geometrie": geometry,
        "ausserhalb": outside,
        "ausserhalb_in_bildlaufbereichen": scroll_content,
    }
