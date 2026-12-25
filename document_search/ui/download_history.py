"""Modeless cache management. File operations run on the existing I/O workers."""
from datetime import datetime, timedelta

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QAbstractItemView, QMenu, QTableWidgetItem

from .. import external
from ..config.settings import MEGABYTE
from ..downloads import entry_version, expired_entries, last_used
from ..errors import ConfigurationError
from ..formatting import date_text, exact_size, file_size, number, time_text
from ..search.route_diagnostics import summarized_routes
from .kit import Banner, Button, ButtonRow, EmptyState, Hint, MenuButton, ProgressBar, Section, TableWidget
from .message_dialog import MessageBox, StandardButton
from .theme import set_enabled
from .workspace_window import WorkspaceDialog


WARNING = 'warning'


class DownloadHistoryTexts(QObject):
    pass



def gigabytes(bytes_):
    digits = 2 if 0 < bytes_ < 1_000_000_000 else 1 if bytes_ else 0
    return f'{number(bytes_ / 1_000_000_000, digits)} GB'


def usage_date(timestamp, now):
    when = datetime.fromtimestamp(timestamp)
    today = datetime.fromtimestamp(now).date()
    if when.date() == today:
        return DownloadHistoryTexts.tr("today %1").replace('%1', time_text(when))
    if when.date() == today - timedelta(days=1):
        return DownloadHistoryTexts.tr("yesterday")
    return date_text(when)


class DownloadHistory(WorkspaceDialog):
    def __init__(self, parent, *, runtime, model, files, action):
        super().__init__(parent)
        self.runtime = runtime
        self.model = model
        self.files = files
        self.action = action
        self.rows = []
        self.used = 0
        self.now = 0
        self.office_cached = False
        self.closed = False
        self.refresh_revision = 0
        self.finished.connect(self.mark_closed)
        self.setWindowTitle(DownloadHistoryTexts.tr("Cache"))
        metrics = self.fontMetrics()
        self.resize(metrics.horizontalAdvance('M') * 85, metrics.lineSpacing() * 26)
        layout = self.create_layout()
        section = Section(DownloadHistoryTexts.tr("Cache"), fill=True)
        layout.addWidget(section, 1)
        self.usage = Hint()
        self.progress = ProgressBar()
        self.progress.setRange(0, 1000)
        section.add(self.usage)
        section.add(self.progress)
        self.table = TableWidget(0, 4, fill=0, align={2: 'right'}, key='download-history-0410')
        self.table.setHorizontalHeaderLabels([DownloadHistoryTexts.tr("Name"), DownloadHistoryTexts.tr("NAS folder"), DownloadHistoryTexts.tr("Size"), DownloadHistoryTexts.tr("Last used")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.itemActivated.connect(lambda *_: self.open())
        section.add(self.table, 1)
        self.empty = EmptyState(DownloadHistoryTexts.tr("The cache is empty."), icon='download')
        section.add(self.empty, 1)
        self.notice = Banner(WARNING, '')
        self.notice.hide()
        layout.addWidget(self.notice)
        self.reveal_button = Button(DownloadHistoryTexts.tr("Show in Explorer"))
        self.reveal_button.clicked.connect(self.reveal)
        self.delete_menu = QMenu(self)
        self.delete_menu.setToolTipsVisible(True)
        self.delete_button = MenuButton(DownloadHistoryTexts.tr("Delete"), self.delete_menu)
        self.open_button = Button(DownloadHistoryTexts.tr("Open"), primary=True)
        self.open_button.clicked.connect(self.open)
        layout.addWidget(ButtonRow([self.reveal_button, self.delete_button, self.open_button]))
        self.table.itemSelectionChanged.connect(self.update_actions)
        self.delete_menu.aboutToShow.connect(self.update_actions)
        self.present([], 0, self.runtime.config.download_cache_mb * MEGABYTE, 0)
        self.refresh()

    def mark_closed(self, *_):
        self.closed = True

    def refresh(self):
        from ..drive.paths import Availability
        service = self.runtime.service
        self.refresh_revision += 1
        revision = self.refresh_revision
        connection = service.config.dsm_url, service.config.username
        cached = tuple(hit for hit, route in self.model.rows if route and route.availability == Availability.CACHED)

        @summarized_routes
        def read(event):
            from ..preview.office import has_cache
            office_cached = has_cache()
            if not service.config.dsm_url or not service.config.username:
                return [], 0, service.config.download_cache_mb * MEGABYTE, 0, (), office_cached
            store = service.storage()
            rows = sorted(store.entries(cancelled=event), key=last_used, reverse=True)
            routes = [(hit, service.route(hit, event)) for hit in cached]
            return rows, store.disk_usage(), store.max_bytes, store.clock(), routes, office_cached

        def ready(value):
            if (self.closed or revision != self.refresh_revision or self.runtime.service is not service
                    or (service.config.dsm_url, service.config.username) != connection):
                return
            rows, usage, maximum, now, routes, self.office_cached = value
            for hit, route in routes:
                self.files.update_path(hit, route)
            self.present(rows, usage, maximum, now)

        self.action('downloads_list', read, ready)

    def present(self, rows, used, maximum, now):
        self.rows, self.used, self.now = rows, used, now
        self.table.clearSelection()
        self.table.setRowCount(len(rows))
        for index, entry in enumerate(rows):
            folder = entry.get('nas_folder') or (entry['identity'].rsplit('/', 1)[0]
                                                  if entry['source'] != 'drive' else 'Synology Drive')
            values = (entry['name'], folder, file_size(entry['size']),
                      usage_date(last_used(entry), now))
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(exact_size(entry['size']) if column == 2 else value)
                self.table.setItem(index, column, item)
        #: %1 is the space used, %2 the maximum; %n counts the files.
        usage = DownloadHistoryTexts.tr("%1 of %2 used (%Ln file(s))", '', len(rows))
        self.usage.setText(usage.replace('%1', gigabytes(used)).replace('%2', gigabytes(maximum)))
        self.progress.setValue(min(self.progress.maximum(), round(used * self.progress.maximum() / maximum)))
        self.table.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.table.column_layout().structure_changed()
        self.update_actions()

    def selected(self):
        return tuple(self.rows[index.row()] for index in self.table.selectionModel().selectedRows()
                     if index.row() < len(self.rows))

    def update_actions(self):
        selected = self.selected()
        reason = DownloadHistoryTexts.tr("Select files first.")
        set_enabled(self.open_button, bool(selected), reason)
        set_enabled(self.reveal_button, bool(selected), reason)

        # QAction closures retain the exact versions advertised in the menu.
        self.delete_menu.clear()
        choices = [('selected', DownloadHistoryTexts.tr("Selected"), selected, None, reason)]
        for days in (7, 30, 90):
            choices.append(('unused', DownloadHistoryTexts.tr("Not used for %n day(s)", '', days), expired_entries(self.rows, self.now, days),
                            days, DownloadHistoryTexts.tr("No matching files")))
        choices.append(('all', DownloadHistoryTexts.tr("All"), tuple(self.rows), None, DownloadHistoryTexts.tr("The cache is empty.")))
        for kind, name, rows, days, disabled in choices:
            freed = sum(entry['size'] for entry in rows)
            remaining = gigabytes(max(0, self.used - freed))
            #: %1 names the files, %2 is the space used afterwards.
            label = DownloadHistoryTexts.tr("%1 (afterwards %2)")
            if kind == 'selected' and rows:
                #: %1 names the files, %3 is the space freed, %2 the space used afterwards.
                label = DownloadHistoryTexts.tr("%1 (%3, afterwards %2)").replace('%3', file_size(freed))
            if days and not rows:
                #: %1 names the files, %2 is the space used afterwards.
                label = DownloadHistoryTexts.tr("%1 (no files, afterwards %2)")
            label = label.replace('%1', name).replace('%2', remaining)
            all_rows = kind == 'all'
            item = self.delete_menu.addAction(
                label + (' …' if all_rows else ''),
                lambda checked=False, entries=rows, age=days, all_=all_rows: self.remove(entries, age, all_))
            set_enabled(item, bool(rows) or (all_rows and self.office_cached), disabled)

    def verified_paths(self, service, rows, event):
        store = service.storage()
        for entry in rows:
            path = store.validated_entry(entry, event)
            if path is None:
                raise ConfigurationError(lambda: DownloadHistoryTexts.tr("The copy is no longer valid. Refresh the list or load it again."))
            yield entry, path

    def open(self):
        rows = self.selected()
        if not rows:
            return
        service = self.runtime.service

        def run(event):
            for entry, path in self.verified_paths(service, rows, event):
                if event.is_set() or self.runtime.service is not service:
                    return
                external.open_file(path, service.startfile)
                service.storage().touch(entry['source'], entry['identity'], path)

        self.action('downloads_open', run, lambda _: self.refresh() if not self.closed else None)

    def reveal(self):
        rows = self.selected()
        if not rows:
            return
        service = self.runtime.service

        def run(event):
            paths = tuple(str(path) for _, path in self.verified_paths(service, rows, event))
            if not event.is_set() and self.runtime.service is service:
                external.reveal(paths, service.reveal_files)

        self.action('downloads_explorer', run, lambda _: None)

    def remove_files(self, service, rows, days, event):
        """Runs on a worker; returns how many files stay although they still belong to the choice."""
        store = service.storage()
        cutoff = store.clock() - days * 86400 if days else None
        failed = []
        for entry in rows:
            if event.is_set() or self.runtime.service is not service:
                break
            if not store.remove(entry['key'], expected_generation=entry_version(entry),
                                unused_before=cutoff, verify_legacy=False):
                failed.append(entry)
        if not failed:
            return 0
        current = {(entry['key'], entry_version(entry)): entry for entry in store.entries(verify=False)}
        return sum(
            match is not None and (cutoff is None or last_used(match) <= cutoff)
            for entry in failed if (match := current.get((entry['key'], entry_version(entry)))) is not None
        )

    def remove(self, rows=None, days=None, all_rows=False):
        rows = self.selected() if rows is None else rows
        service = self.runtime.service
        if all_rows and MessageBox.question(
            self, DownloadHistoryTexts.tr("Empty cache"),
            DownloadHistoryTexts.tr("Delete all files in the cache and the storage of the Office preview?"),
            StandardButton.Yes | StandardButton.Cancel, StandardButton.Cancel,
        ) != StandardButton.Yes:
            return
        if self.closed or self.runtime.service is not service:
            return

        def run(event):
            if all_rows and not event.is_set():
                from ..preview.office import clear_cache
                clear_cache()
            if not rows:
                return 0
            return self.remove_files(service, rows, days, event)

        def ready(failed):
            if self.closed or self.runtime.service is not service:
                return
            if failed:
                text = DownloadHistoryTexts.tr("%Ln file(s) open and not deleted.", '', failed)
                self.notice.set_text(WARNING, text)
            self.notice.setVisible(bool(failed))
            self.refresh()

        self.action('downloads_remove', run, ready)
