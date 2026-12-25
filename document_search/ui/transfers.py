"""Modeless download queue; only immutable snapshots cross the worker boundary."""
from .kit import Button, ProgressBar

from dataclasses import replace
from pathlib import Path
from enum import Enum
import shutil
import time
import threading

from PySide6.QtCore import QObject, QThreadPool, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QAbstractItemView, QTableWidgetItem
from document_search.ui.message_dialog import MessageBox

from .. import external
from ..errors import ConfigurationError
from ..formatting import file_size, number
from ..transfers import TransferManager, TERMINAL, duration_label
from ..preview.policy import MAX_DOWNLOAD_BYTES, needs_cache
from .workers import Task
from .kit import ActionDelegate, TableWidget, Hint, ButtonRow, EmptyState, Banner, STATE_ROLE, icons
from .dialog_kit import section as content_section
from .workspace_window import WorkspaceDialog


class TransfersTexts(QObject):
    pass


class DownloadRejection(Enum):
    UNREADABLE = "unreadable"
    LIMIT = "limit"


def transfer_label(state):
    return {
        'waiting': TransfersTexts.tr("Waiting"),
        'checking': TransfersTexts.tr("Checking"),
        'downloading': TransfersTexts.tr("Downloading"),
        'copying': TransfersTexts.tr("Copying"),
        'completed': TransfersTexts.tr("Completed"),
        'failed': TransfersTexts.tr("Failed"),
        'cancelled': TransfersTexts.tr("Canceled"),
    }.get(state, state)


def preparation_error(error):
    if error is DownloadRejection.UNREADABLE:
        return TransfersTexts.tr("No readable file.")
    if error is DownloadRejection.LIMIT:
        return TransfersTexts.tr("The file exceeds the download limit.")
    return error


class Downloads(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.manager = TransferManager()
        self.preparations = {}
        self.confirming = {}
        self.preparation_error = ''
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.delivered = set()
        self.retiring = set()
        self.notified_errors = set()
        self.display_rows = ()
        # Only the worker may re-evaluate a downloaded file's local route.
        # The transfer snapshot intentionally retains just the destination path.
        self.source_hits = {}
        self.source_lock = threading.RLock()
        self.bind_service(window.service)
        self.button = Button(TransfersTexts.tr("Downloads: 0"), window)
        self.button.clicked.connect(self.show)
        window.statusBar().addPermanentWidget(self.button)
        self.dialog = WorkspaceDialog(window, key="Downloads")
        self.dialog.setWindowTitle(TransfersTexts.tr("Downloads"))
        self.dialog.finished.connect(self.retire_finished)
        metrics = self.dialog.fontMetrics()
        self.dialog.resize(metrics.horizontalAdvance('M') * 85, metrics.lineSpacing() * 24)
        layout = self.dialog.create_layout()
        self.summary_banner = Banner(kind="error", text="")
        self.summary = self.summary_banner.text
        self.summary_banner.hide()
        layout.addWidget(self.summary_banner)
        from PySide6.QtWidgets import QHBoxLayout
        progress_row = QHBoxLayout()
        self.progress = ProgressBar()
        self.progress_status = Hint('', wrap=False)
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.progress_status)
        layout.addLayout(progress_row)
        self.table = TableWidget(0, 4, fill=0, key='transfers-0410', fill_min=150,
                                 widths={3: ActionDelegate.width_for(self.dialog, TransfersTexts.tr("Show in folder"))})
        self.table.setHorizontalHeaderLabels([TransfersTexts.tr("File"), TransfersTexts.tr("Destination"), TransfersTexts.tr("Progress"), TransfersTexts.tr("Action")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.action_delegate = ActionDelegate(self.table, lambda index: index.data() or '')
        self.table.hide()
        self.action_delegate.triggered.connect(self.row_action)
        self.table.setItemDelegateForColumn(3, self.action_delegate)
        section = content_section(layout, TransfersTexts.tr("Transfers"), expand=True)
        section.add(self.table, 1)
        self.empty = EmptyState(TransfersTexts.tr("No downloads"), icon='download')
        section.add(self.empty, 1)
        self.cancel_all = Button(TransfersTexts.tr("Cancel all"))
        self.cancel_all.clicked.connect(lambda: self.cancel())
        self.cancel_all.hide()
        layout.addWidget(ButtonRow([self.cancel_all]))
        self.close_timer = QTimer(self)
        self.close_timer.setSingleShot(True)
        self.close_timer.timeout.connect(window.close)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()

    def bind_service(self, service):
        service.transfer_manager = self.manager
        service.transfer_registered = self.register_source

    def register_source(self, key, hit, service):
        # Worker callers only retain immutable hit context, never touch Qt.
        with self.source_lock:
            self.source_hits[key] = (hit, service)

    @property
    def busy(self):
        return bool(self.preparations or self.confirming) or self.manager.busy

    def request(self, hits):
        """Check the files on a worker, ask if the cache needs space, then add them to the queue."""
        hits = tuple(hits)
        if not hits or self.window.closing:
            return
        if len(hits) > self.manager.maximum or self.preparations:
            MessageBox.information(self.window, TransfersTexts.tr("Downloads"),
                TransfersTexts.tr("At most %1 files per selection. Complete or cancel the current precheck first.").replace("%1", number(self.manager.maximum)))
            return
        self.preparation_error = ''
        services = {hit.account_id: self.window.files.service_for(hit) for hit in hits}
        destination_override = None
        if any(service.config.download_destination == 'ask' for service in services.values()):
            from PySide6.QtWidgets import QFileDialog
            folder = QFileDialog.getExistingDirectory(self.window, TransfersTexts.tr("Save downloads in"))
            if not folder:
                return
            destination_override = Path(folder)
        self.window.request_id += 1
        group = self.window.request_id
        permission = external.capture_permission()
        task = Task(group, 'file_download_prepare', None)

        def prepare(event):
            rows = self.checked_rows(hits, services, event)
            sizes, spaces = self.required_space(rows, services, destination_override)
            return (rows, spaces) if self.space_available(sizes) else None

        def ready_contents(identifier, kind, prepared):
            if self.window.closing or task.cancelled.is_set():
                return
            if prepared is None:
                self.failed(identifier, kind, TransfersTexts.tr("Not enough free space for the known total size."), False)
                return
            rows, spaces = prepared
            approved = self.approved_accounts(rows, spaces)
            if approved is None or task.cancelled.is_set() or self.window.closing:
                return
            self.enqueue(rows, services, approved, destination_override, permission, group)

        def ready(identifier,kind,rows):
            # finished may be delivered inside QMessageBox's nested event loop.
            # The preparation remains owned until confirmation and enqueue end.
            self.confirming[identifier]=task
            try:ready_contents(identifier,kind,rows)
            finally:
                self.confirming.pop(identifier,None)
                if self.window.closing and not self.busy:self.close_timer.start(0)

        task.operation = prepare
        task.signals.completed.connect(ready)
        task.signals.failed.connect(self.failed)
        task.signals.finished.connect(self.prepared_finished)
        self.preparations[group] = task
        self.pool.start(task)
        self.refresh()

    def checked_rows(self, hits, services, event):
        """Worker: one ``(hit, route, size, remote, error)`` per file, with an error instead of an exception."""
        rows = []
        for hit in hits:
            if event.is_set():
                from ..errors import UserCancelled
                raise UserCancelled()
            if hit.is_dir or not hit.readable:
                rows.append((hit, None, hit.size, False, DownloadRejection.UNREADABLE))
                continue
            try:
                route, size, remote = self.window.files.prepare(hit, event, service=services[hit.account_id])
                error = (DownloadRejection.LIMIT
                    if remote and size is not None and size > MAX_DOWNLOAD_BYTES else '')
                rows.append((replace(hit, size=size), route, size, remote, error))
            except ConfigurationError as error:
                rows.append((hit, None, hit.size, False, str(error)))
        return rows

    @staticmethod
    def required_space(rows, services, destination_override):
        """Worker: known bytes per target folder and the state of the cache per account."""
        from ..downloads import destination_folder
        sizes_by_destination = {}
        spaces = {}
        for account, service in services.items():
            override = destination_override if service.config.download_destination == 'ask' else None
            destination = destination_folder(service.config, override)
            selected = [row for row in rows if row[0].account_id == account and not row[4]]
            sizes_by_destination[destination] = sizes_by_destination.get(destination, 0) + sum(
                size or 0 for _, _, size, _, _ in selected
            )
            sizes = [size for _, route, size, remote, _ in selected if remote and needs_cache(route)]
            capacity = getattr(service, 'cache_capacity', None)
            if sizes and capacity:
                spaces[account] = capacity(None if None in sizes else sum(sizes))
        return sizes_by_destination, spaces

    @staticmethod
    def space_available(sizes_by_destination):
        for destination, required in sizes_by_destination.items():
            probe = destination
            while not probe.exists() and probe != probe.parent:
                probe = probe.parent
            if shutil.disk_usage(probe).free < required:
                return False
        return True

    def approved_accounts(self, rows, spaces):
        """Accounts whose cache may be cleared for this download; ``None`` after a refusal."""
        approved = set()
        for account, space in spaces.items():
            if space is None or not space.needs_confirmation:
                continue
            from .open_confirmation import confirm_remote_open
            remote = tuple(hit for hit, route, _, loading, error in rows
                           if hit.account_id == account and loading and needs_cache(route) and not error)
            if confirm_remote_open(self.window, remote, sum(hit.size or 0 for hit in remote),
                                   sum(hit.size is None for hit in remote), file_station=False,
                                   space=space, preview=True) != 'open':
                return None
            approved.add(account)
        return approved

    def enqueue(self, rows, services, approved, destination_override, permission, group):
        entries = []
        source_hits = {}
        for hit, _, size, _, error in rows:
            error = preparation_error(error)
            service = services[hit.account_id]
            key = (id(service), hit.source, hit.doc_id, hit.share_path, hit.modified, size)
            def operation(event, hit=hit, error=error, service=service):
                if error:
                    raise ConfigurationError(error)
                context = external.permission.set(permission)
                try:
                    options = {'make_space': True} if hit.account_id in approved else {}
                    if destination_override is not None and service.config.download_destination == 'ask':
                        options['destination'] = destination_override
                    return service.download_to_folder(hit, event, **options)
                finally:
                    external.permission.reset(context)
            entries.append((key, hit.name, hit.source, operation, size))
            source_hits[key] = (hit, service)
        try:
            self.manager.add(entries, group=group)
            with self.source_lock:
                self.source_hits.update(source_hits)
        except ConfigurationError as error:
            self.window.status.setText(str(error))
            self.window.status.show()
        self.refresh()

    def failed(self, identifier, kind, text, expired):
        self.window.status.setText(text)
        self.window.status.show()
        self.preparation_error = text
        self.refresh()

    def prepared_finished(self, identifier):
        self.preparations.pop(identifier, None)
        self.refresh()
        if self.window.closing:
            self.close_timer.start(0)

    def cancel(self, *, waiting_only=False):
        if not waiting_only:
            for task in tuple(self.preparations.values())+tuple(self.confirming.values()):
                task.cancelled.set()
        self.manager.cancel(waiting_only=waiting_only)
        self.refresh()

    def retire_finished(self, *_):
        self.retiring.update(row.identifier for row in self.manager.snapshots()
                             if row.state in {'completed', 'cancelled'})
        self.refresh()

    def row_action(self, index):
        if not 0 <= index.row() < len(self.display_rows):
            return
        row = self.display_rows[index.row()]
        if row.state not in TERMINAL:
            self.manager.cancel(row.identifier)
        elif row.state == 'failed':
            self.notified_errors.discard(row.identifier)
            self.manager.retry(row.identifier)
        elif row.state == 'completed' and row.result:
            source = self.source_hits.get(row.key)
            try:
                if row.access == 'app_cache':
                    if source is not None:
                        hit, service = source

                        def open_cached(cancelled):
                            from ..drive.paths import Availability, ResolvedPath
                            path = service.cached_file(hit, cancelled)
                            if path is None or path != Path(row.result):
                                return False
                            external.open_file(path, service.startfile)
                            service.touch_cached(hit, ResolvedPath(str(path), True, Availability.CACHED))
                            return True

                        def opened(found):
                            if not found:
                                self.window.drive.show_error(TransfersTexts.tr("The file is no longer in the cache."))

                        self.window.drive.action('downloads_open', open_cached, opened)
                else:
                    external.reveal((str(row.result),), (source[1] if source else self.window.service).reveal_files)
            except (OSError, ConfigurationError) as error:
                self.window.drive.show_error(str(error))
        self.refresh()

    @staticmethod
    def progress_text(row):
        if row.state == 'completed':
            return file_size(row.total if row.total is not None else row.transferred)
        if row.state == 'failed':
            return TransfersTexts.tr("Failed: %1").replace("%1", row.error)
        if row.state in {'downloading', 'copying'}:
            amount = file_size(row.transferred)
            if row.total is not None:
                amount = TransfersTexts.tr("%1 of %2").replace("%2", file_size(row.total)).replace("%1", amount.removesuffix(" MB"))
            seconds = row.remaining_seconds
            return " · ".join((amount, duration_label(seconds))) if seconds is not None else amount
        return transfer_label(row.state)

    def show(self):
        from .latency import OpenMeasurement
        OpenMeasurement(self.dialog, 'transfers', time.perf_counter())
        self.dialog.show()
        self.refresh()
        self.dialog.update()
        self.dialog.raise_()

    def refresh_download_route(self, source):
        """Check the source route after a successful copy on an I/O worker."""
        hit, service = source
        w = self.window
        if w.closing or w.files.service_for(hit) is not service:
            return

        w.files.refresh_route(hit,service=service)

    def refresh(self):
        rows = self.manager.snapshots()
        live_keys = {row.key for row in rows}
        with self.source_lock:
            for key in tuple(self.source_hits):
                if key not in live_keys:
                    self.source_hits.pop(key, None)
        self.report_results(rows)
        if self.retiring:
            self.manager.forget(self.retiring)
            rows = self.manager.snapshots()
            self.retiring.intersection_update(row.identifier for row in rows)
        self.delivered.intersection_update(row.identifier for row in rows)
        self.notified_errors.intersection_update(row.identifier for row in rows)
        rows = tuple(row for row in rows if row.identifier not in self.retiring)
        self.show_overview(rows)
        if self.dialog.isVisible() and (rows != self.display_rows or self.table.isHidden() == bool(rows)):
            self.show_rows(rows)
        if self.window.closing and not self.busy:
            self.close_timer.start(0)

    def report_results(self, rows):
        """Report every failed or completed transfer once in the main window."""
        files = self.window.files
        for row in rows:
            if row.state == 'failed' and row.identifier not in self.notified_errors:
                self.notified_errors.add(row.identifier)
                self.window.drive.show_error(row.error or TransfersTexts.tr("Download failed."))
            if row.state != 'completed' or row.identifier in self.delivered:
                continue
            self.delivered.add(row.identifier)
            files.last_download = Path(row.result)
            if row.access != 'app_cache':
                files.show_folder.show()
            target = TransfersTexts.tr("Loaded into cache: ") if row.access == 'app_cache' else TransfersTexts.tr("Saved in Downloads: ")
            self.window.status.setText(target + Path(row.result).name)
            self.window.status.show()
            with self.source_lock:
                source = self.source_hits.get(row.key)
            if source is not None:
                self.refresh_download_route(source)

    def show_overview(self, rows):
        active = [row for row in rows if row.state not in TERMINAL]
        errors = [row for row in rows if row.state == 'failed']
        waiting = sum(row.state == 'waiting' for row in active)
        running = len(active) - waiting
        self.button.setText(TransfersTexts.tr("Downloads: %1").replace("%1", number(len(active))))
        self.button.setToolTip(TransfersTexts.tr("%1 active · %2 failed").replace("%2", number(len(errors))).replace("%1", number(len(active))))
        self.cancel_all.setVisible(bool(active))
        #: %1 is a text such as "2 running", %2 a text such as "3 waiting".
        self.progress_status.setText(TransfersTexts.tr("%1, %2", "running and waiting transfers")
                                     .replace("%2", TransfersTexts.tr("%Ln waiting", "", waiting))
                                     .replace("%1", TransfersTexts.tr("%Ln running", "", running)))
        if errors or self.preparation_error:
            self.summary.setText(self.preparation_error or TransfersTexts.tr("%Ln transfer(s) failed.", "", len(errors)))
        self.summary_banner.setVisible(bool(errors or self.preparation_error))
        percent = 100 * bool(rows) if not active else self.percent(active)
        self.progress.setRange(0, 0 if percent is None else 100)
        if percent is not None:
            self.progress.setValue(percent)

    @staticmethod
    def percent(active):
        """Common progress, or ``None`` unless all transfers are in the same phase with a known size."""
        if len({row.state for row in active}) != 1 or any(
                row.state not in {'downloading', 'copying'} or row.total is None for row in active):
            return None
        total = sum(row.total for row in active)
        return min(99, int(100 * sum(row.transferred for row in active) / total)) if total else 0

    def show_rows(self, rows):
        changed = self.table.rowCount() != len(rows)
        self.display_rows = rows
        self.table.setRowCount(len(rows))
        self.table.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        accounts = {item.id: item for item in self.window.config.accounts}
        for index, row in enumerate(rows):
            values = (row.name, TransfersTexts.tr("Cache") if row.access == 'app_cache' else TransfersTexts.tr("Download folder"),
                      self.progress_text(row), self.action_text(row))
            for column, value in enumerate(values):
                item = self.table.item(index, column)
                if item is None:
                    item = QTableWidgetItem()
                    self.table.setItem(index, column, item)
                if item.text() != value:
                    item.setText(value)
                    item.setToolTip(value)
            with self.source_lock:
                source = self.source_hits.get(row.key)
            account = accounts.get(source[1].config.account_id) if source else None
            name = self.table.item(index, 0)
            if account:
                name.setIcon(icons.account_dot(account.color, self.table))
                name.setToolTip(" · ".join((row.name, account.name)))
            else:
                name.setIcon(QIcon())
                name.setToolTip(row.name)
            self.table.item(index, 2).setData(STATE_ROLE, 'error' if row.state == 'failed' else None)
        if changed:
            self.table.column_layout().structure_changed()

    @staticmethod
    def action_text(row):
        """What ``row_action`` does for this transfer."""
        if row.state not in TERMINAL:
            return TransfersTexts.tr("Cancel")
        if row.state == 'failed':
            return TransfersTexts.tr("Retry")
        if row.state != 'completed':
            return ''
        return TransfersTexts.tr("Open") if row.access == 'app_cache' else TransfersTexts.tr("Show in folder")

    def close(self):
        self.cancel()
        with self.source_lock:
            self.source_hits.clear()
        self.manager.close()
        self.dialog.close()
        if not self.busy:
            self.timer.stop()
            self.close_timer.stop()
