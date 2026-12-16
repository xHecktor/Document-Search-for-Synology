"""Account-scoped storage discovery and bounded mapping probes outside the GUI."""

from time import monotonic

from PySide6.QtCore import QObject, QSignalBlocker, Signal
from PySide6.QtWidgets import QDialog, QFileDialog
from ..drive.inventory import ShareInventory, path_available
from ..drive.share_probe import probe_share
from ..errors import SearchError
from .workers import Task


class StorageControllerTexts(QObject):
    pass


class StorageController(QObject):
    inventory_ready=Signal(object)
    bindings_ready = Signal(object)
    def __init__(self, window, *, dialog=None):
        super().__init__(window)
        self.window = window
        self.target = dialog
        self.owned = set()
        self.inventory = ShareInventory()
        self.pending = None
        self.pending_scope = None
        self.pending_manual = False
        self.windows_pending = None
        self.windows_scope = None
        self.mapping_results = {}
        self.mapping_jobs = {}
        self.inventory_ready.connect(self.present_partial)

    @property
    def dialog(self):
        return self.target if self.target is not None else self.window.settings_dialog

    def present_partial(self, value):
        inventory, snapshot = value
        if (not self.window.closing and inventory is self.inventory
                and self.matches_dialog() and inventory.scope == self.scope()):
            self.dialog.set_storage_loading(snapshot.step)

    def selected_id(self):
        storage = getattr(self.dialog, '__dict__', {}).get('storage_accounts')
        return storage.identifier if storage is not None else getattr(self.dialog, 'storage_account_id', '')

    @property
    def config(self):
        identifier = self.selected_id()
        if identifier and identifier != self.window.config.account_id:
            return self.window.config.for_account(identifier)
        return self.window.config

    @property
    def service(self):
        identifier = self.selected_id()
        if identifier and identifier != self.window.config.account_id:
            return self.window._runtime.service_for_account(identifier)
        return self.window.service

    def scope(self):
        return self.config.dsm_url, self.config.username

    def matches_dialog(self):
        dialog = self.dialog
        if dialog is None:return False
        if self.selected_id():
            return True
        # Comparing scope must not construct the unvisited Connection page.
        config=getattr(dialog,'config',self.window.config)
        url=dialog.__dict__.get('url');username=dialog.__dict__.get('username')
        return ((url.text() if url is not None else config.dsm_url).rstrip('/')==self.window.config.dsm_url.rstrip('/')
                and (username.text() if username is not None else config.username)==self.window.config.username)

    def opened(self, dialog):
        if not self.matches_dialog():
            return
        if self.inventory.scope == self.scope() and self.inventory.snapshot is not None:
            if dialog.inventory_snapshot is not self.inventory.snapshot:
                dialog.apply_inventory(self.inventory.snapshot, probe=False)
        self.probe_mappings(dialog)
        self.read_windows()
        vault = getattr(self.service, 'vault', None)
        try:
            online = vault is not None and vault().session() is not None
        except SearchError:
            online = False
        if online and self.inventory.due(self.config):
            self.refresh(manual=False)

    def read_windows(self):
        dialog=self.dialog
        if (not dialog or not hasattr(dialog, 'windows_loading') or self.window.closing
                or self.windows_pending is not None):
            return
        from ..drive.windows_shares import WindowsShares
        from ..drive.account_bindings import Bindings, detect_bindings
        dialog.account_binding_status.setText(Bindings().description())
        dialog.windows_loading.show()
        dialog.windows_progress.show()
        scope, config = self.scope(), self.config
        services = self.nas_services(config)

        def discover(cancelled):
            from ..drive.smb_owner import resolve_owners
            from ..drive.windows_shares import known_servers, server_of
            rows = WindowsShares().native_connections('', cancelled)
            aliases = known_servers(config.dsm_url, config.network_servers)
            servers = {server_of(row.remote) for row in rows if row.connected and server_of(row.remote) in aliases}
            owners = resolve_owners(servers, services, cancelled) if services else {}
            return scope, rows, detect_bindings(config, cancelled), owners

        self.windows_scope = scope
        self.windows_pending = self.run('storage_windows', discover)

    def nas_services(self, config=None):
        """Dienste aller Konten derselben NAS (für den Home-Abgleich, Teil M1)."""
        config = config or self.config
        accounts = self.window.config.with_account_settings().accounts
        services = {}
        for account in accounts:
            if account.dsm_url.rstrip('/') != config.dsm_url.rstrip('/'):
                continue
            try:
                services[account.id] = (self.window.service if account.id == self.window.config.account_id
                                        else self.window._runtime.service_for_account(account.id))
            except (SearchError, AttributeError):
                continue
        return services

    def run(self, kind, operation, receiver=None):
        window = self.window
        window.request_id += 1
        identifier = window.request_id
        task = Task(identifier, kind, operation)
        receiver = receiver or self
        task.signals.completed.connect(receiver.completed)
        task.signals.failed.connect(receiver.failed)
        task.signals.finished.connect(self.finished)
        task.signals.finished.connect(window.finished)
        window.jobs[identifier] = task
        self.owned.add(identifier)
        from .latency import track_widget_task
        track_widget_task(receiver if receiver is not self else self.dialog,task)
        window.pool.start(task)
        return identifier

    def cancel_task(self, identifier):
        task = self.window.jobs.get(identifier)
        if task:
            task.cancelled.set()

    def browse(self):
        from .nas_folder_dialog import NasFolderDialog

        if not self.matches_dialog():
            if self.dialog:
                self.dialog.suggestions_status.setText(StorageControllerTexts.tr("Save connection changes first."))
            return
        settings = self.dialog
        browser = NasFolderDialog(self.service, self.run, self.cancel_task, settings)
        if browser.exec() != QDialog.DialogCode.Accepted:
            return
        prefix = browser.selected_path()
        if not prefix:
            return
        # Selecting a NAS folder never overwrites an existing Windows target.
        for row in range(settings.mappings.rowCount()):
            if settings.mappings.item(row, 0).text() == prefix:
                settings.mappings.setCurrentCell(row, 0)
                if settings.mapping_root(row).strip():
                    return
                break
        else:
            row = None
        folder = QFileDialog.getExistingDirectory(settings, StorageControllerTexts.tr("Choose the matching local Drive folder"))
        if not folder:
            return
        if row is None:
            settings.add_mapping(prefix, folder, "Lokal")
            row = settings.mappings.rowCount() - 1
        else:
            settings.mappings.item(row, 1).setText(folder)
            settings.set_mapping_kind(row,'Lokal')
            settings.set_mapping_status(row, 'not_checked')
        settings.mappings.setCurrentCell(row, 0)
        settings.suggestions_status.setText(StorageControllerTexts.tr("Assignment selected. Save the settings to apply it."))

    def refresh(self, *, manual=True):
        window = self.window
        if not self.matches_dialog():
            if self.dialog:
                self.dialog.suggestions_status.setText(StorageControllerTexts.tr(
                    "Save connection changes first. Shares apply to the saved connection."))
            return
        scope = self.scope()
        if self.pending is not None:
            if self.pending_scope == scope:
                return
            old = window.jobs.get(self.pending)
            if old:
                old.cancelled.set()
            self.pending = None
            self.inventory = ShareInventory()
        if self.inventory.scope not in (None, scope):
            self.inventory = ShareInventory()
        inventory = self.inventory
        service = self.service
        rows = tuple(row for row in window.model.rows if not row[0].account_id or row[0].account_id == self.config.account_id)
        self.dialog.set_storage_loading(1)
        self.dialog.storage_error.hide()
        self.pending_scope = scope
        self.pending_manual = manual
        self.pending = self.run(
            "storage_inventory",
            lambda cancelled: (scope, inventory.refresh(
                service, cancelled, rows,
                updated=lambda snapshot: self.inventory_ready.emit((inventory, snapshot)),
            )),
        )

    def probe_mappings(self, dialog, *, force=False):
        now = monotonic()
        scope = self.scope()
        self.mapping_results = {
            key: value for key, value in self.mapping_results.items()
            if key[0] == scope and now - value[0] < 300
        }
        for prefix, path in dialog.mapping_targets():
            cached = self.mapping_results.get((scope, path))
            if not force and cached is not None:
                dialog.mapping_checked(prefix, path, cached[1])
            else:
                self.test(prefix, path)

    def test(self, prefix, path):
        scope = self.scope()
        key = (scope, path)
        if key in self.mapping_jobs:
            self.mapping_jobs[key][1].add(prefix)
            return
        identifier = self.run(
            "storage_probe",
            lambda cancelled: (scope, path, probe_share(path, cancelled)),
        )
        self.mapping_jobs[key] = identifier, {prefix}

    def completed(self, identifier, kind, value):
        if self.window.closing or value[0] != self.scope():
            return
        if kind == 'storage_probe':
            key = (value[0], value[1])
            request = self.mapping_jobs.get(key)
            if request is None or request[0] != identifier:
                return
            self.mapping_results[key] = (monotonic(), value[2])
            if self.matches_dialog():
                for prefix in request[1]:
                    self.dialog.mapping_checked(prefix, value[1], value[2])
            return
        if not self.matches_dialog():
            return
        dialog = self.dialog
        if kind == 'storage_windows':
            dialog.windows_connections = tuple(value[1])
            dialog.account_binding_status.setText(value[2].description())
            accounts = dialog.__dict__.get('storage_accounts')
            if accounts is not None:
                accounts.set_smb_owners(value[3] if len(value) > 3 else {})
                accounts.set_windows_bindings(value[2])
                self.bindings_ready.emit(value[0])
            dialog.windows_loading.hide()
            dialog.windows_progress.hide()
        elif identifier == self.pending:
            dialog.apply_inventory(value[1], probe=False)
            self.probe_mappings(dialog, force=self.pending_manual)

    def failed(self, identifier, kind, text, expired):
        if kind=='storage_windows':
            dialog=self.dialog
            if dialog and hasattr(dialog,'windows_loading'):
                dialog.windows_loading.set_state('error',StorageControllerTexts.tr("Could not read the Windows connections"),text);dialog.windows_progress.hide()
            return
        if kind == 'storage_inventory' and identifier != self.pending:
            return
        if self.matches_dialog():
            if kind == 'storage_inventory':
                self.probe_mappings(self.dialog)
            self.dialog.set_storage_loading(0)
            self.dialog.storage_error.set_text(kind='error',text=StorageControllerTexts.tr("NAS query failed; assignments are kept."))
            self.dialog.storage_error.show()
            from .kit import STATE_ROLE
            table=self.dialog.mappings
            with QSignalBlocker(table):
                for row in range(table.rowCount()):
                    self.dialog.set_mapping_status(row, 'query_failed')
                    table.item(row, 3).setData(STATE_ROLE, 'error')
            self.dialog.suggestions_status.setText(
                StorageControllerTexts.tr("NAS query failed; assignments are kept.")
                if kind == "storage_inventory"
                else StorageControllerTexts.tr("Assignment not reachable or check cancelled."))

    def finished(self, identifier):
        self.owned.discard(identifier)
        if self.windows_pending == identifier:
            self.windows_pending = None
            if self.dialog is not None and self.windows_scope != self.scope():
                from PySide6.QtCore import QTimer
                QTimer.singleShot(0, self, self.read_windows)
        if self.pending == identifier:
            self.pending = None
            self.pending_scope = None
            self.pending_manual = False
        for key, (job, _) in tuple(self.mapping_jobs.items()):
            if job == identifier:
                del self.mapping_jobs[key]
                break
