"""Synthetic network share, mapping, NAS folder and NAS check windows for tests and the test run.

Every value is invented: no NAS, no Windows connection and no user settings are read.
Background tasks are queued by a fake controller and run in the GUI thread when the
snapshot asks for it; Windows connections come from a fake backend; message boxes,
menus, file and field dialogs are recorded instead of shown. Synthetic errors do not
reach the diagnostics.
"""

from contextlib import ExitStack, contextmanager
from datetime import datetime
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QTableWidgetItem, QTreeWidget, QWidget

from .text_snapshot import isolated, normalized, widget_texts
from .testlauf_wait import wait_ms
from .ui.theme import apply_application_style


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
BASELINE = FIXTURES / "texte_de" / "netzdialoge.json"
NAS = "https://nas.example:5001"
SERVER = "nas.example"
ALIAS = "nas-alias.example.invalid"
ADDRESS = "192.0.2.10"
PUBLIC = "203.0.113.20"
FAILED_AT = datetime(2026, 3, 5, 8, 30)


def german_reference():
    # The snapshot was taken when the kind of a drive mapping still had a German key; its texts are the same.
    return json.loads(BASELINE.read_text(encoding="utf-8").replace("choice[Lokal]", "choice[local]"))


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

    with _swap(diagnostics, "failure", lambda kind, exc, **values: None), \
            _swap(diagnostics, "event", lambda *args, **values: None):
        yield


def _segment(value):
    return re.sub(r"[/%.~\[\]]", lambda match: f"%{ord(match[0]):03d}", str(value))


class _Controller(QObject):
    """Queue tasks like the storage controller; ``flush`` runs them in the GUI thread."""

    bindings_ready = Signal(object)

    def __init__(self, service, config):
        super().__init__()
        self.service, self.config = service, config
        self.jobs = {}
        self.counter = 0
        self.account_id = None

    def run(self, kind, operation, receiver=None):
        self.counter += 1
        self.jobs[self.counter] = (kind, operation, receiver)
        return self.counter

    def cancel_task(self, identifier):
        self.jobs.pop(identifier, None)

    def nas_services(self, config):
        return {}

    def read_windows(self):
        pass

    def flush(self, rounds=8):
        from .errors import SearchError

        for _ in range(rounds):
            if not self.jobs:
                return
            jobs = sorted(self.jobs.items())
            self.jobs.clear()
            for identifier, (kind, operation, receiver) in jobs:
                try:
                    value = operation(threading.Event())
                except SearchError as error:
                    # As ui.workers.Task: the receiver gets the error text.
                    receiver.failed(identifier, kind, str(error), False)
                    continue
                receiver.completed(identifier, kind, value)

    def drop(self):
        self.jobs.clear()


class _Service:
    """Folders of an invented NAS."""

    ROOTS = ({"path": "/music", "name": "music"}, {"path": "/photo", "name": "photo"},
             {"path": "/Beispielordner", "name": "Beispielordner"}, {"path": "/Ältere", "name": "Ältere"})

    def __init__(self, config, *, roots=ROOTS, access=None, error=None, folders_error=None):
        self.config = config
        self.roots = tuple(roots)
        self.access = access if access is not None else {"readable": True, "writable": True}
        self.error, self.folders_error = error, folders_error

    def locations(self, cancelled):
        if self.error is not None:
            raise self.error
        return list(self.roots)

    def folders(self, path, cancelled, offset=0):
        if self.folders_error is not None:
            raise self.folders_error
        if path == "/music" and not offset:
            return {"folders": [{"path": "/music/Archiv", "name": "Archiv"}], "next_offset": 1}
        if path == "/music":
            return {"folders": [{"path": "/music/Neu", "name": "Neu"}], "next_offset": None}
        return {"folders": [], "next_offset": None}

    def folder_access(self, path, cancelled):
        if isinstance(self.access, Exception):
            raise self.access
        return dict(self.access)


def _occupied(rows):
    """Occupied drive letters as the Windows backend describes them on every platform."""
    from .drive import windows_shares

    return windows_shares.occupied_descriptions(rows, local=("D:",), subst={"S:": "C:\\Users\\example\\Synthetisch"})


class _Windows:
    """Windows connections of an invented PC."""

    def __init__(self, rows=(), *, connect_errors=(), disconnect_code=None):
        self.rows = list(rows)
        self.connect_errors = list(connect_errors)
        self.disconnect_code = disconnect_code
        self.calls = []

    def native_connections(self, server, cancelled):
        return tuple(self.rows)

    def connections(self, server, cancelled):
        return tuple(self.rows)

    def occupied_letters(self, rows=()):
        return _occupied(rows)

    def free_letters(self):
        return ("Y:", "X:")

    def connect(self, remote, local="", **options):
        self.calls.append(("connect", remote, local))
        if self.connect_errors:
            raise self.connect_errors.pop(0)

    def disconnect(self, row, force=False):
        self.calls.append(("disconnect", row.remote, row.local))
        return self.disconnect_code


class _Prompts:
    """Message dialogs, menus, field and file dialogs: texts recorded, answers given."""

    def __init__(self, capture):
        self.capture = capture
        self.answers = []
        self.count = 0
        self.prefix = "prompt"

    def name(self):
        self.count += 1
        return f"{self.prefix}_{self.count}"

    def message(self, dialog):
        from .ui.message_dialog import StandardButton

        self.capture(self.name(), dialog, show=True)
        answer = self.answers.pop(0) if self.answers else None
        if answer is None:
            dialog.chosen = StandardButton.Cancel
            return QDialog.DialogCode.Rejected
        dialog.chosen = answer
        if dialog.checkbox.isVisible():
            dialog.checkbox.setChecked(True)
        return QDialog.DialogCode.Accepted

    def menu(self, menu, *args):
        self.capture(self.name(), menu, show=False)
        return None

    def field(self, dialog):
        self.capture(self.name(), dialog, show=True)
        answer = self.answers.pop(0) if self.answers else None
        if answer is None:
            return QDialog.DialogCode.Rejected
        dialog.editor.setText(answer)
        return QDialog.DialogCode.Accepted

    def warning(self, parent, title, text, *args, **kwargs):
        from .ui.message_dialog import MessageBox

        self.calls.append((title, text))
        return MessageBox.StandardButton.Ok

    def directory(self, parent=None, caption="", directory="", *args):
        self.calls.append((caption,))
        return self.answers.pop(0) if self.answers else ""

    def take(self):
        calls, self.calls = self.calls, []
        return calls


def _items(root, texts):
    """Tree items and combo choice tooltips are visible text the widget collector leaves out."""
    for tree in root.findChildren(QTreeWidget):
        if not tree.isVisibleTo(root):
            continue
        name = _segment(tree.objectName() or type(tree).__name__)
        stack = [(tree.topLevelItem(index), "") for index in range(tree.topLevelItemCount())]
        while stack:
            item, parent = stack.pop(0)
            identity = parent + "/" + (item.text(0) or "-")
            for column in range(tree.columnCount()):
                for value, suffix in ((item.text(column), ""), (item.toolTip(column), ".tooltip")):
                    if value and value.strip():
                        texts[f"{name}.item[{_segment(identity)}][{column}]{suffix}"] = normalized(value)
            stack.extend((item.child(index), identity) for index in range(item.childCount()))
    for box in root.findChildren(QComboBox):
        if not box.isVisibleTo(root):
            continue
        name = _segment(box.objectName() or type(box).__name__)
        for index in range(box.count()):
            tip = box.itemData(index, Qt.ItemDataRole.ToolTipRole)
            if isinstance(tip, str) and tip.strip():
                texts[f"{name}.choice[{_segment(box.itemData(index) or index)}].tooltip"] = normalized(tip)


class _Host(QWidget):
    """Settings window stand-in: configuration, controller and the storage table."""

    def __init__(self, config, controller, *, accounts=None, rows=()):
        super().__init__()
        self.config = config
        self.storage_controller = controller
        self.windows_connections = tuple(rows)
        self.local_locations = ()
        if accounts is not None:
            self.storage_accounts = accounts
        from .ui.kit import TableWidget
        self.mappings = TableWidget(0, 3, self, fill=1)
        self.mappings.hide()

    def add_mapping(self, prefix, root, kind):
        row = self.mappings.rowCount()
        self.mappings.insertRow(row)
        for column, value in enumerate((prefix, root, kind)):
            self.mappings.setItem(row, column, QTableWidgetItem(value))

    def mapping_root(self, row):
        return self.mappings.item(row, 1).text()

    def mapping_kind(self, row):
        return self.mappings.item(row, 2).text()

    def set_mapping_kind(self, row, kind):
        self.mappings.item(row, 2).setText(kind)

    def remove_mapping_row(self, row):
        self.mappings.removeRow(row)

    def update_dirty(self):
        pass


def _config(**values):
    from .config.settings import Config

    return Config(dsm_url=NAS, username="synthetic", **values)


def _accounts(config, *, drive_user=""):
    binding = SimpleNamespace(drive_user=drive_user)
    settings = config.with_account_settings()
    return SimpleNamespace(config=settings, identifier=config.account_id, smb_owners={},
                           windows_bindings={config.dsm_url: binding} if drive_user else {})


def _share_states(capture, own, prompts):
    from .drive import share_autoconnect as autoconnect
    from .drive.paths import PathMapping
    from .drive.windows_shares import Connection, MissingPassword, WindowsShareError
    from .ui.network_shares_dialog import NetworkSharesDialog

    music = Connection(rf"\\{SERVER}\music", "Z:", "synthetic")
    photo = Connection(rf"\\{SERVER}\photo", "", "synthetic")
    remembered = Connection(rf"\\{SERVER}\Beispielordner", "W:", "synthetic", remembered=True, connected=False)
    alias = Connection(rf"\\{ALIAS}\music", "V:", "synthetic")
    private = Connection(rf"\\{ADDRESS}\photo", "U:", "synthetic")
    results = {}

    def dialog(name, *, prefix="", rows=(), config=None, access=None, return_to_mapping=False, server=None,
               windows=None, flush=True, service_error=None):
        config = config or _config(network_servers=(ADDRESS,))
        service = _Service(config, access=access, error=service_error)
        controller = _Controller(service, config)
        host = _Host(config, controller)
        backend = windows or _Windows(rows)
        window = NetworkSharesDialog(host, prefix=prefix, backend=backend, return_to_mapping=return_to_mapping,
                                     server=server)
        window.finish_contents()
        window.resize(1100, 680)
        window.show()
        wait_ms(0)
        if flush:
            controller.flush()
        window.probe_timer.stop()
        return host, controller, backend, window

    def close(host, controller, window):
        controller.drop()
        window.done(0)
        window.deleteLater()
        host.deleteLater()

    def show(name, window):
        window.probe_timer.stop()
        capture(name, window)

    # Loading: Windows connections are still read.
    host, controller, backend, window = dialog("shares_loading", flush=False)
    with _owned(own, window):
        show("shares_loading", window)
        controller.flush()
        show("shares_empty", window)
    close(host, controller, window)

    # Found: a connected drive with a mapping, read and write access, autostart.
    mapped = _config(network_servers=(ADDRESS,), smb_mappings=(PathMapping("/music", rf"\\{SERVER}\music"),))
    host, controller, backend, window = dialog("shares_found", prefix="/music", rows=(music, photo), config=mapped)
    with _owned(own, window):
        show("shares_found_mapped", window)
        window.tree.select_path("/photo")
        controller.flush()
        show("shares_found_without_letter", window)
        window.address_menu(window.retry.rect().center())
        window.tree.select_path("/music")
        controller.flush()
        prompts.answers = [None]
        window.disconnect_selected()
        window.app_toggled(False)
        prompts.answers = [None]
        window.use_app.setChecked(True)
        window.mapping_rows = lambda: [(0, "/music", rf"\\{ALIAS}\music")]
        window.app_toggled(True)
        del window.mapping_rows
        # Completed connect and disconnect messages.
        _action(window, "share_connect", (rf"\\{SERVER}\music", "Z:", ""))
        controller.drop()
        show("shares_connected_letter", window)
        _action(window, "share_connect", (rf"\\{SERVER}\photo", "", ""))
        controller.drop()
        show("shares_connected_without_letter", window)
        window._removed = music
        _action(window, "share_disconnect", None)
        controller.drop()
        show("shares_removed_letter", window)
        _action(window, "share_disconnect", 2250)
        controller.drop()
        show("shares_removed_unknown", window)
        window._removed = photo
        _action(window, "share_disconnect", None)
        controller.drop()
        show("shares_removed_without_letter", window)
    close(host, controller, window)

    # Read-only access, read access unknown, no rights, access check failed.
    for name, access in (("shares_read_only", {"readable": True, "writable": False}),
                         ("shares_write_unknown", {"readable": True}),
                         ("shares_no_rights", {"readable": False}),
                         ("shares_access_failed", WindowsShareError(5))):
        host, controller, backend, window = dialog(name, prefix="/photo", rows=(photo,), access=access)
        with _owned(own, window):
            show(name, window)
        close(host, controller, window)

    # Remembered but not connected, failed by reachability, by sign-in and otherwise.
    autoconnect.reset()
    try:
        host, controller, backend, window = dialog("shares_remembered", prefix="/Beispielordner", rows=(remembered,))
        with _owned(own, window):
            show("shares_remembered", window)
            for name, error in (("shares_unreachable", WindowsShareError(53)),
                                ("shares_sign_in", WindowsShareError(1326)),
                                ("shares_other_failure", WindowsShareError(1200))):
                autoconnect.record_failure(remembered.remote, remembered.local, error, source="knopf", now=FAILED_AT)
                window.refresh()
                controller.flush()
                show(name, window)
            autoconnect.record_failure(remembered.remote, remembered.local, WindowsShareError(53), source="knopf",
                                       now=FAILED_AT)
            window.refresh()
            controller.flush()
            prompts.answers = [None]
            window.change_address()
            prompts.answers = [ALIAS, None]
            window.change_address()
        close(host, controller, window)
    finally:
        autoconnect.reset()

    # Errors: NAS not found with a private address, files still open, invalid address, operation failure.
    host, controller, backend, window = dialog("shares_errors", prefix="/music", rows=(music, private))
    with _owned(own, window):
        window.show_error(WindowsShareError(53))
        show("shares_error_not_found", window)
        window.show_error(WindowsShareError(2401, "Z:"))
        show("shares_error_open_files", window)
        prompts.answers = [None]
        window.notice_action()
        window.address.setEditText("nas example")
        window.refresh()
        controller.flush()
        window.connect_share()
        show("shares_error_address", window)
        window.address.setEditText(SERVER)
        window.refresh()
        controller.flush()
        window.tree.select_path("/Beispielordner")
        for name, errors in (("shares_error_connect", [WindowsShareError(1219), WindowsShareError(1219)]),
                             ("shares_error_password", [MissingPassword("synthetic", SERVER)]),
                             ("shares_error_credentials", [MissingPassword("", SERVER)])):
            window.refresh()
            controller.flush()
            backend.connect_errors = list(errors)
            window.letter.setCurrentIndex(window.letter.findData("Y:"))
            window.connect_share()
            controller.flush()
            show(name, window)
    close(host, controller, window)

    # Public address and address question for an unknown private server.
    host, controller, backend, window = dialog("shares_public", prefix="/music", rows=(),
                                               config=_config(network_servers=(PUBLIC,)), server=PUBLIC)
    with _owned(own, window):
        show("shares_public_address", window)
    close(host, controller, window)
    question = Connection(rf"\\{ADDRESS}\music", "T:", "synthetic")
    host, controller, backend, window = dialog("shares_question", prefix="/music", rows=(question,),
                                               config=_config(), flush=False)
    with _owned(own, window):
        prompts.answers = [None]
        controller.flush()
        show("shares_after_question", window)
    close(host, controller, window)

    # Another account owns the sign-in; connecting uses another name of the same NAS.
    host, controller, backend, window = dialog("shares_foreign", prefix="/music", rows=(alias,),
                                               config=_config(network_servers=(ALIAS,)), flush=False)
    with _owned(own, window):
        window.foreign_users = lambda: {ALIAS: "Erika"}
        window.bound_users = lambda: {ALIAS: "Erika"}
        controller.flush()
        show("shares_foreign", window)
        window.disconnect_selected()
    close(host, controller, window)

    # Connect for the storage dialog: "Connect and return"; connected with a note.
    host, controller, backend, window = dialog("shares_return", prefix="/photo", rows=(), return_to_mapping=True)
    with _owned(own, window):
        show("shares_return_to_mapping", window)
    close(host, controller, window)
    windows = _Windows((), connect_errors=[WindowsShareError(1219)])
    host, controller, backend, window = dialog("shares_note", prefix="/photo", rows=(), windows=windows,
                                               config=_config(network_servers=(ADDRESS,)))
    with _owned(own, window):
        window.connect_share()
        controller.flush()
        show("shares_connected_note", window)
    close(host, controller, window)
    return results


def _action(window, kind, value):
    """Deliver the result of a connect or disconnect task as the controller does."""
    window.action_pending = -7
    window.completed(-7, kind, (True, value))


def _mapping_states(capture, own, prompts):
    from .drive.windows_shares import Connection, WindowsShareError
    from .ui.mapping_dialog import MappingDialog

    music = Connection(rf"\\{SERVER}\music", "Z:", "synthetic")
    messages = {}

    def dialog(*, prefix="/music", root="", kind="local", rows=(), drive_user="", accounts=True, controller=True,
               mappings=(), locations=()):
        config = _config(network_servers=(ADDRESS,))
        fake = _Controller(_Service(config), config) if controller else None
        host = _Host(config, fake, accounts=_accounts(config, drive_user=drive_user) if accounts else None, rows=rows)
        host.local_locations = tuple(locations)
        host.share_backend = _Windows(rows)
        for values in mappings:
            host.add_mapping(*values)
        window = MappingDialog(host, prefix, root, kind)
        window.finish_contents()
        window.show()
        wait_ms(0)
        if fake is not None:
            fake.flush()
        window.check_timer.stop()
        return host, fake, window

    def close(host, fake, window):
        if fake is not None:
            fake.drop()
        window.done(0)
        window.deleteLater()
        host.deleteLater()

    def show(name, window):
        window.check_timer.stop()
        capture(name, window)

    drive = SimpleNamespace(kind="local", share_prefix="/music", path="C:\\Users\\example\\SynologyDrive")

    # Suggestion from Synology Drive; valid and unreachable path; check failed.
    host, fake, window = dialog(locations=(drive,))
    with _owned(own, window):
        show("mapping_new_drive", window)
        window.check()
        fake.flush()
        show("mapping_valid", window)
        window.check()
        identifier = window.identifier
        fake.drop()
        window.completed(identifier, "mapping_wizard", False)
        show("mapping_invalid", window)
        window.check()
        identifier = window.identifier
        fake.drop()
        window.failed(identifier, "mapping_wizard", "Synthetic", False)
        show("mapping_check_failed", window)
        # Conflict: the chosen Windows folder is already used; outside a Drive folder.
        host.add_mapping("/photo", "C:\\Users\\example\\Synthetisch", "local")
        prompts.answers = ["C:\\Users\\example\\Synthetisch"]
        window.browse_windows()
        show("mapping_duplicate", window)
        prompts.answers = ["C:\\Users\\example\\Anderer Ordner"]
        window.browse_windows()
        show("mapping_outside_drive", window)
        messages["mapping.browse_caption"] = prompts.take()[0][0]
        window.root.setText("Ordner")
        window.check()
        show("mapping_incomplete", window)
        window.apply()
        messages.update((f"mapping.apply_warning.{index}", value) for index, call in enumerate(prompts.take())
                        for value in call)
    close(host, fake, window)

    # Network share without connection; connect succeeds with a note, connect fails.
    host, fake, window = dialog(kind="SMB")
    with _owned(own, window):
        show("mapping_network_not_connected", window)
        window.check()
        show("mapping_network_not_connected_note", window)
        window.connect_direct()
        show("mapping_connecting", window)
        identifier = window.connection_identifier
        fake.drop()
        window.completed(identifier, "mapping_connect", (rf"\\{ALIAS}\music", "Y:",
                                                          _connect_note(rf"\\{SERVER}\music")))
        fake.drop()
        show("mapping_connected_note", window)
        window.connect_direct()
        identifier = window.connection_identifier
        fake.drop()
        window.failed(identifier, "mapping_connect", str(WindowsShareError(53)), False)
        show("mapping_connect_failed", window)
        window.refresh_connection()
        identifier = window.connection_identifier
        fake.drop()
        window.failed(identifier, "mapping_connections", str(WindowsShareError(1222)), False)
        show("mapping_connections_failed", window)
        window.manual.setChecked(True)
        window.root.setText("")
        window.apply()
        messages.update((f"mapping.apply_not_connected.{index}", value) for index, call in enumerate(prompts.take())
                        for value in call)
    close(host, fake, window)

    # Network share over an existing connection; editing an existing mapping.
    host, fake, window = dialog(kind="SMB", rows=(music,), root=rf"\\{SERVER}\music",
                                mappings=(("/music", rf"\\{SERVER}\music", "SMB"),))
    with _owned(own, window):
        show("mapping_network_connected", window)
    close(host, fake, window)

    # Drive Client bound to another user; no check available.
    host, fake, window = dialog(drive_user="synthetic-other")
    with _owned(own, window):
        show("mapping_drive_blocked", window)
    close(host, fake, window)
    host, fake, window = dialog(controller=False, accounts=False, root="C:\\Users\\example\\Synthetisch")
    with _owned(own, window):
        window.check()
        show("mapping_without_check", window)
    close(host, fake, window)
    return messages


def _connect_note(remote):
    """Note of a connect that used another name of the same NAS (worker result, shown in the window)."""
    from .drive.windows_shares import WindowsShareError, connect_as_account

    backend = _Windows((), connect_errors=[WindowsShareError(1219)])
    target, note = connect_as_account(backend, remote, "Y:", username="synthetic", alternatives=(ALIAS,),
                                      bound={SERVER: "Erika"})
    return note


def _folder_states(capture, own):
    from .drive.windows_shares import WindowsShareError
    from .ui.nas_folder_dialog import NasFolderDialog

    def dialog(*, roots=_Service.ROOTS, network=None, error=None, folders_error=None):
        config = _config()
        service = _Service(config, roots=roots, error=error, folders_error=folders_error)
        controller = _Controller(service, config)
        window = NasFolderDialog(service, controller.run, controller.cancel_task, None, network_settings=network)
        window.show()
        wait_ms(0)
        window.initial_timer.stop()
        return controller, window

    def close(controller, window):
        controller.drop()
        window.done(0)
        window.deleteLater()

    controller, window = dialog()
    with _owned(own, window):
        capture("folders_initial", window)
        window.load_roots()
        capture("folders_loading", window)
        controller.flush()
        capture("folders_tree", window)
        item = window.tree.topLevelItem(0)
        window.tree.setCurrentItem(item)
        item.setExpanded(True)
        controller.flush()
        capture("folders_expanded_more", window)
        window.tree.setCurrentItem(window.tree.topLevelItem(1))
        window.tree.topLevelItem(1).setExpanded(True)
        controller.flush()
        capture("folders_empty_folder", window)
        window.nodes = 5000
        window.tree.topLevelItem(2).setExpanded(True)
        window.pending.clear()
        identifier = controller.run("storage_folders", None)
        controller.drop()
        window.pending[identifier] = (None, 0)
        window.completed(identifier, "storage_folders", [{"path": "/Grenze", "name": "Grenze"}])
        capture("folders_limit", window)
    close(controller, window)

    controller, window = dialog(roots=())
    with _owned(own, window):
        window.load_roots()
        controller.flush()
        capture("folders_none", window)
    close(controller, window)

    controller, window = dialog(error=WindowsShareError(5))
    with _owned(own, window):
        window.load_roots()
        controller.flush()
        capture("folders_load_error", window)
    close(controller, window)

    # Network share setup with existing mappings.
    config = _config()
    host = _Host(config, None)
    host.add_mapping("/music", rf"\\{SERVER}\music", "SMB")
    host.add_mapping("/Ältere", "C:\\Users\\example", "local")
    host.add_mapping("/Beispielordner/Teil", rf"\\{SERVER}\Beispielordner\Teil", "SMB")
    host.add_mapping("/extern", "https://nas.example", "Web")
    controller, window = dialog(network=host)
    with _owned(own, window):
        capture("network_initial", window)
        window.load_roots()
        controller.flush()
        capture("network_tree", window)
        for index, name in ((0, "network_mapped"), (3, "network_inside"), (2, "network_contains")):
            item = window.tree.topLevelItem(index)
            if index == 3:
                window.tree.setCurrentItem(item)
                item.setExpanded(True)
                window.pending.clear()
                identifier = controller.run("storage_folders", None)
                controller.drop()
                window.pending[identifier] = (item, 0)
                window.completed(identifier, "storage_folders",
                                 {"folders": [{"path": "/Ältere/2024", "name": "2024"}], "next_offset": None})
                item = item.child(0)
            window.tree.setCurrentItem(item)
            capture(name + "_checking", window)
            controller.flush()
            capture(name, window)
        window.tree.setCurrentItem(window.tree.topLevelItem(0).child(0) or window.tree.topLevelItem(0))
        window.check_network()
        identifier = window.network_probe
        path = window.selected_path()
        controller.drop()
        window.completed(identifier, "network_share_probe", (path, window.unc_path(path), False))
        capture("network_unreachable", window)
        window.network_probe = None
        window.check_network()
        identifier = window.network_probe
        controller.drop()
        window.failed(identifier, "network_share_probe", "Synthetic", False)
        capture("network_probe_failed", window)
        window.network_probe = None
        window.network_checked = None
        window.tree.setCurrentItem(None)
        window.selection_changed()
        capture("network_nothing_selected", window)
    close(controller, window)
    host.deleteLater()


def _check_states(capture, own, directory):
    from .api_diagnostics.nas_check import AREAS, GREEN, GREY, RED, YELLOW
    from .api_diagnostics.store import DiagnosticStore
    from .search import operator_status
    from .ui import diagnostic_jobs, nas_check_dialog
    from .ui.nas_check_dialog import NasCheckDialog

    sessions = SimpleNamespace(trial_active=False)
    service = SimpleNamespace(sessions=lambda: sessions)
    config = _config()
    settings = Path(directory) / "settings.json"
    entry = {"date": "2026-03-05", "dsm_version": "7.2.2", "package_version": "1.2.3", "table": {}}
    saved = dict(operator_status._ACTIVE)
    stack = ExitStack()
    stack.callback(operator_status._ACTIVE.update, saved)
    with stack:
        operator_status._ACTIVE.update(table=None, entry=None)
        window = NasCheckDialog(service, settings, config)
        window.show()
        wait_ms(0)
        with _owned(own, window):
            capture("check_initial", window)
            window.start()
            capture("check_without_keyword", window)
            window.keyword.setText("Urlaub")
            sessions.trial_active = True
            window.start()
            capture("check_session_measurement", window)
            sessions.trial_active = False
            with _swap(window.jobs, "start", lambda operation, **options: True):
                window.start()
                capture("check_running", window)
            window.job_finished()
            lights = {key: value for (key, label, tests), value in zip(AREAS, (GREEN, YELLOW, RED, GREY))}
            with _swap(nas_check_dialog, "store_result", lambda *args: dict(entry)), \
                    _swap(DiagnosticStore, "save", lambda self, report: None):
                window.completed(({}, lights, {}))
                capture("check_mixed", window)
                window.completed(({}, {key: GREEN for key, label, tests in AREAS}, {}))
                capture("check_passed", window)
            with _swap(nas_check_dialog, "store_result", lambda *args: dict(entry)), \
                    _swap(DiagnosticStore, "save", _raise(OSError("synthetic"))):
                window.completed(({}, {key: RED for key, label, tests in AREAS}, {}))
                capture("check_failed_history", window)
            with _swap(nas_check_dialog, "store_result", _raise(OSError("synthetic"))):
                window.completed(({}, {key: YELLOW for key, label, tests in AREAS}, {}))
                capture("check_not_saved", window)
            operator_status.activate(dict(entry, stale=True))
            window.result_banner.set_text("warning", operator_status.active_note())
            capture("check_stale", window)
            for name, operation in (("check_job_cancelled", _raise(_cancelled())),
                                    ("check_job_failed", _raise(RuntimeError("synthetic")))):
                worker = diagnostic_jobs._Worker(1, operation, None, None)
                worker.run()
                window.jobs.failed.emit(worker.error)
                capture(name, window)
            worker = diagnostic_jobs._Worker(1, lambda cancelled, progress: None, _raise(RuntimeError("synthetic")), None)
            worker.run()
            window.jobs.failed.emit(worker.error)
            capture("check_job_incomplete", window)
            with _swap(diagnostic_jobs._Worker, "start", _raise(RuntimeError("synthetic"))):
                window.start()
            capture("check_start_failed", window)
        window.done(0)
        window.deleteLater()


def _cancelled():
    from .errors import UserCancelled

    return UserCancelled()


def _raise(error):
    def call(*args, **kwargs):
        raise error
    return call


def _folder_choices(capture, own):
    from .ui.folder_choices import FolderChoices

    host = QWidget()
    host.resize(320, 400)
    from PySide6.QtWidgets import QVBoxLayout
    layout = QVBoxLayout(host)
    choices = FolderChoices()
    layout.addWidget(choices)
    choices.sync({"music": 3, "photo": 2})
    choices.set_folders({"/music/Archiv": 2, "/music/Neu": 1}, ())
    for toggle in choices.toggles.values():
        toggle.setChecked(True)
    with _owned(own, host):
        host.show()
        wait_ms(0)
        capture("folder_choices", host)
    host.deleteLater()


# The frame keeps saved layout values, installed programs and the network out of the snapshot.
@isolated()
def network_dialog_texts(*, inspect=None, own=None):
    """Exercise the network and NAS windows with synthetic values and isolated settings.

    ``own`` registers each shown window with a test-run runner, see ``_owned``.
    """
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    states = {}
    from .ui import mapping_dialog, message_dialog, network_shares_dialog
    from .ui.field_dialog import FieldDialog
    from PySide6.QtWidgets import QFileDialog, QMenu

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
        if inspect is not None and isinstance(root, QDialog):
            inspect(name, root)
        texts = widget_texts(root)
        _items(root, texts)
        if not texts:
            raise AssertionError(f"No visible text captured: {name}")
        states[name] = texts

    prompts = _Prompts(capture)
    prompts.calls = []
    with TemporaryDirectory() as directory, ExitStack() as stack:
        stack.enter_context(_quiet_failures())
        stack.enter_context(_swap(message_dialog.MessageDialog, "exec", lambda dialog: prompts.message(dialog)))
        # The dialog imports QMenu when it opens the menu; a subclass records instead of showing it.
        import PySide6.QtWidgets as widgets

        class RecordedMenu(QMenu):
            def exec(self, *args):
                return prompts.menu(self, *args)

        stack.enter_context(_swap(widgets, "QMenu", RecordedMenu))
        stack.enter_context(_swap(FieldDialog, "exec", lambda dialog: prompts.field(dialog)))
        stack.enter_context(_swap(mapping_dialog.MessageBox, "warning", prompts.warning))
        stack.enter_context(_swap(mapping_dialog.QFileDialog, "getExistingDirectory", prompts.directory))
        # Window sizes and splitter positions: temporary settings, neither read from nor written to the user's.
        from PySide6.QtCore import QSettings
        from .ui import window_state
        from .ui.kit import style
        layout = QSettings(str(Path(directory) / "layout.ini"), QSettings.Format.IniFormat)
        stack.enter_context(_swap(style, "_LAYOUT_SETTINGS", layout))
        stack.enter_context(_swap(network_shares_dialog, "track_window", lambda window: None))
        stack.enter_context(_swap(window_state, "track_window", lambda window: None))
        # Persisted choices stay in memory: no settings file of the user is written.
        from .ui import share_autostart
        stack.enter_context(_swap(share_autostart, "persist_choice", lambda dialog, entries: None))
        # No Windows path is read: every synthetic path is reachable unless a state says otherwise.
        from .drive import inventory
        stack.enter_context(_swap(inventory, "path_available", lambda path, cancelled: True))
        stack.enter_context(_swap(mapping_dialog, "path_available", lambda path, cancelled: True))
        prompts.prefix = "shares_prompt"
        prompts.count = 0
        _share_states(capture, own, prompts)
        prompts.prefix = "mapping_prompt"
        prompts.count = 0
        states["messages_mapping"] = _mapping_states(capture, own, prompts)
        _folder_states(capture, own)
        _check_states(capture, own, directory)
        _folder_choices(capture, own)
        app.processEvents()
    states["messages_mapping"] = {key: normalized(value) for key, value in states["messages_mapping"].items()}
    return states


# Paths, names and values of the synthetic fixtures. Everything else must come
# from the catalogue: in the pseudo-language it is enclosed in brackets.
# Path labels may wrap a UNC path onto a second line.
_FIXTURE_TEXT = re.compile(
    r"(?:\[[a-z ]+\]|\\\\[\w.\\ \n-]+|[A-Z]:\\?[\w.\\ -]*|/[\w/ -]+|"
    r"nas(?:-alias)?\.example(?:\.invalid)?|192\.0\.2\.10|203\.0\.113\.20|synthetic(?:-other)?|Erika|Urlaub|"
    r"music|photo|Beispielordner|Ältere|Archiv|Neu|Grenze|Teil|Alben|2024|SMB|DSM|SID|VPN|UNC|"
    r"[\d\s/%,.:·—–×()\[\]+-]+|→|➔|…)"
)
_BRACKETED = re.compile(r"\[[^\[\]]*\]")
# Values typed into fields by the snapshot.
_SAMPLE_VALUES = {"synthetic", "Synthetic", "Ordner"}


def pseudo_defects(states):
    missing = {}
    for state, texts in states.items():
        for key, text in texts.items():
            if text in _SAMPLE_VALUES:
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


def measured_network_dialogs(*, own=None):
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

    states = network_dialog_texts(inspect=inspect, own=own)
    return {
        "texte": states,
        "texte_ohne_klammern": pseudo_defects(states),
        "abgeschnitten_ohne_tooltip": clipped,
        "text_geometrie": geometry,
        "ausserhalb": outside,
        "ausserhalb_in_bildlaufbereichen": scroll_content,
    }
