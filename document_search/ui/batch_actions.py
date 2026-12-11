"""Search-scoped multi-file actions with a frozen list and one active worker."""

from .theme import set_margins

from .theme import set_enabled

from PySide6.QtCore import QObject, QTimer, Qt,QEvent
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QMenu,
)
from .kit import Button, Hint, MenuButton, ProgressBar, SegmentedGroup
from document_search.ui.message_dialog import MessageBox
from ..preview.batch import prepare, execute
from ..errors import SearchError
from .workers import Task
from .results_model import PATH_ROLE


from ..formatting import file_size as byte_label


class BatchActions(QObject):
    def __init__(self, window, layout, actions_layout):
        super().__init__(window)
        self.window = window
        self.active = False
        self.identifier = None
        self.token = 0
        self.plan = None
        self.position = self.succeeded = self.errors = 0
        self.last_error = ""
        self._selection_count = None
        self._enabled_states = {}
        self._controls_timer = QTimer(self)
        self._controls_timer.setSingleShot(True)
        self._controls_timer.timeout.connect(self.update_controls)
        from .flow_layout import FlowLayout
        self.selection_bar = QWidget()
        row = FlowLayout(self.selection_bar, spacing=4)
        layout.addWidget(self.selection_bar)
        self.selection_label = Hint()
        row.addWidget(self.selection_label)
        for label, callback in (("Öffnen", window.open_selected), ("Pfade kopieren", window.copy_path)):
            button = Button(label)
            button.clicked.connect(lambda checked=False, c=callback: c())
            row.addWidget(button)
        self.actions = MenuButton("Weitere Aktionen …")
        menu = QMenu(self.actions)
        for label, callback in (
            ("Im Explorer anzeigen", lambda: window.open_selected(True)),
            ("Herunterladen", window.download_selected),
            ("NAS-Pfade kopieren", lambda: window.copy_selection("nas")),
            ("Dateinamen kopieren", lambda: window.copy_selection("name")),
            ("Auswahlinformationen", self.information),
            ("Auswahl aufheben", window.table.clearSelection),
        ):
            menu.addAction(label, lambda checked=False, callback=callback: callback())
        self.actions.setMenu(menu)
        row.addWidget(self.actions)
        self.all_button = MenuButton("Vorschauen laden")
        self.all_button.setAccessibleName("Vorschauen laden")
        # These commands outlive a popup's contents. QMenu.clear() deletes
        # menu-owned actions even when the controller still holds their wrappers.
        self.preview_menu = None
        self.selected_preview_action = QAction("Für markierte Treffer", self)
        self.visible_preview_action = QAction("Für alle angezeigten Treffer", self)
        self.selected_preview_action.triggered.connect(lambda:self.start("preview"))
        self.visible_preview_action.triggered.connect(lambda:self.start("preview", all_results=True))
        self.restore_preview_menu()
        modes = (('', 'compact'), ('', 'tiles_medium'), ('', 'map'))
        self.views = SegmentedGroup(modes, icons={
            'compact': ('list', 'Details'), 'tiles_medium': ('tiles', 'Kacheln'), 'map': ('map', 'Karte'),
        }, compact=True)
        self.views.currentIndexChanged.connect(lambda _: window.set_result_view(self.views.currentData()))
        actions_layout.addWidget(self.views)
        actions_layout.addWidget(self.all_button)
        self.panel = QWidget()
        panel_layout = QVBoxLayout(self.panel)
        set_margins(panel_layout, 'flat')
        self.message = Hint()
        panel_layout.addWidget(self.message)
        progress_row = QHBoxLayout()
        self.progress = ProgressBar(text=True)
        progress_row.addWidget(self.progress, 1)
        self.cancel_button = Button("Auftrag abbrechen")
        self.cancel_button.clicked.connect(self.cancel)
        progress_row.addWidget(self.cancel_button)
        panel_layout.addLayout(progress_row)
        layout.addWidget(self.panel)
        self.panel.hide()
        window.table.selectionModel().selectionChanged.connect(self.update_controls)
        window.model.rowsInserted.connect(self.schedule_controls)
        window.proxy.rowsInserted.connect(self.schedule_controls)
        window.proxy.rowsRemoved.connect(self.schedule_controls)
        window.model.modelAboutToBeReset.connect(self.invalidate)
        window.model.modelReset.connect(self.schedule_controls)
        self.update_controls()

    def restore_preview_menu(self):
        from shiboken6 import isValid
        if self.preview_menu is None or not isValid(self.preview_menu):
            self.preview_menu=QMenu(self.all_button)
            self.preview_menu.installEventFilter(self)
            self.preview_menu.aboutToShow.connect(self.restore_preview_menu)
            self.preview_menu.destroyed.connect(lambda:self.record_menu_change('preview_menu_destroyed'))
        if self.all_button.menu() is not self.preview_menu:self.all_button.setMenu(self.preview_menu)
        for action in (self.selected_preview_action,self.visible_preview_action):
            if action not in self.preview_menu.actions():self.preview_menu.addAction(action)

    def record_menu_change(self,kind,field=''):
        if self.window.closing:return
        import traceback
        from pathlib import Path
        from .. import diagnostics
        frames=';'.join(f'{Path(frame.filename).name}:{frame.name}:{frame.lineno}' for frame in traceback.extract_stack(limit=6))
        diagnostics.event(kind,field=field,frames=frames)

    def eventFilter(self,watched,event):
        if watched is self.preview_menu and event.type()==QEvent.Type.ActionRemoved and not self.window.closing:
            actions=(self.selected_preview_action,self.visible_preview_action)
            if event.action() in actions:
                self.record_menu_change('preview_menu_action_removed','selected' if event.action() is actions[0] else 'visible')
        return super().eventFilter(watched,event)

    def schedule_controls(self, *args):
        # Source insertions may cause several proxy ranges. Let Qt complete
        # the insertion before enabling actions and polishing their widgets.
        if not self._controls_timer.isActive():
            self._controls_timer.start(0)

    def update_controls(self, *args):
        self._controls_timer.stop()
        self.restore_preview_menu()
        count = len(self.window.table.selectionModel().selectedRows())
        if count != self._selection_count:
            self._selection_count = count
            self.selection_label.setText(f"{count} ausgewählt")
            self.selection_bar.setVisible(count > 1)
        states = (
            (self.actions, count > 0),
            (self.all_button, bool(self.window.model.rows)),
            (self.selected_preview_action, count > 0 and not self.active),
            (self.visible_preview_action, bool(self.window.proxy.visible_hits) and not self.active),
        )
        for control, enabled in states:
            if self._enabled_states.get(control) != enabled:
                self._enabled_states[control] = enabled
                set_enabled(control, enabled, 'Zuerst passende Treffer auswählen; eine laufende Vorschau abwarten.')
                if control is self.all_button:
                    control.setToolTip(
                        "Alle Treffer der vollständig geladenen Suche; aktive Ergebnisfilter werden berücksichtigt. "
                        "Dateianzahl und Gesamtgröße werden vor dem Bereitstellen bestätigt."
                    )

    def complete_search(self):
        w = self.window
        return (w.end_state == "observed" and not w.loading and not w.prefetch_pending
                and (not hasattr(w, "drive") or not w.drive.running and (not w.drive.enabled or w.drive.available is False or "unvollständig" not in w.drive.status and "+, Suche" not in w.drive.status))
                and not w.expansion_waiting and not w.expansion_limited
                and not w.server_warning and w.stalled_offset is None
                and (not w.search_variants or w.variant_index == len(w.search_variants) - 1))

    def start(self, operation, *, all_results=False):
        w = self.window
        if operation == 'download':
            from .result_merging import transfer_hits
            w.transfers.request(transfer_hits(w.model, w.selected_rows()))
            return
        if self.active or w.closing:
            return
        if w.filter_timer.isActive():
            w.filter_timer.stop()
            w.commit_filters()
        rows = w.visible_rows() if all_results else w.selected_rows()
        if all_results and rows and not self.complete_search():
            from ..search.result_filters import ResultFilters

            if w.proxy.filters == ResultFilters():
                reasons = []
                drive = getattr(w, 'drive', None)
                if drive is not None and drive.enabled and (drive.running or 'unvollständig' in drive.status
                                                          or '+, Suche' in drive.status):
                    reasons.append('Drive ist unvollständig.')
                if w.expansion_waiting or w.expansion_limited:
                    reasons.append('Ähnliche Begriffe sind noch nicht vollständig geladen.')
                if w.loading or w.prefetch_pending or w.end_state != 'observed' or not reasons:
                    reasons.append('Das Nachladen der Treffer ist offen.')
                from .message_dialog import MessageDialog, StandardButton

                generation, service = w.query_generation, w.service
                box = MessageDialog(w, 'Suche noch nicht vollständig geladen', ' '.join(reasons),
                                    StandardButton.Yes | StandardButton.Cancel, StandardButton.Cancel,
                                    captions={StandardButton.Yes: f'Für die {len(rows)} sichtbaren Treffer laden'})
                box.exec()
                accepted = box.chosen == StandardButton.Yes
                box.deleteLater()
                if (not accepted or self.active or w.closing
                        or generation != w.query_generation or service is not w.service):
                    return
        if not rows:
            return
        self.active = True
        self.token += 1
        self.generation = w.query_generation
        self.service = w.service
        self.scope_label = (
            "alle derzeit angezeigten Treffer (lokale Ergebnisfilter berücksichtigt)"
            if all_results else "die markierten Treffer"
        )
        self.row_index = {}
        for index, (hit, path) in enumerate(w.model.rows):
            self.row_index.setdefault((hit.source, hit.share_path), []).append(index)
        self.plan = None
        self.position = self.succeeded = self.errors = 0
        self.last_error = ""
        self.panel.show()
        self.progress.show()
        self.progress.setRange(0, len(rows))
        self.progress.setFormat("%v / %m Dateien geprüft")
        self.progress.setValue(0)
        self.cancel_button.show()
        self.message.setText("Dateien und Größen werden geprüft; noch keine Bereitstellung …")
        self.update_controls()
        hits = tuple(hit for hit, path in rows)
        self.run("batch_prepare", lambda event, progress: prepare(
            self.service, hits, operation, event, progress))

    def run(self, kind, operation):
        w = self.window
        w.request_id += 1
        self.identifier = w.request_id
        task = Task(self.identifier, kind, None)
        task.operation = lambda event: operation(event, lambda value: task.signals.progress.emit(task.identifier, kind, value))
        task.signals.progress.connect(self.progressed)
        task.signals.completed.connect(self.completed)
        task.signals.failed.connect(self.failed)
        task.signals.finished.connect(w.finished)
        w.jobs[self.identifier] = task
        w.pool.start(task)

    def current(self, identifier):
        return (self.active and identifier == self.identifier and not self.window.closing
                and self.generation == self.window.query_generation and self.service is self.window.service)

    def progressed(self, identifier, kind, value):
        if self.current(identifier):
            self.progress.setValue(value[0])

    def completed(self, identifier, kind, value):
        if not self.current(identifier):
            return
        self.identifier = None
        if kind == "batch_prepare":
            self.plan = value
            self.progress.setValue(self.progress.maximum())
            if not value.items:
                self.finish()
                self.window.queue_preview()
                return
            self.progress.setRange(0, len(value.items))
            self.progress.setFormat("%v / %m Dateien bearbeitet")
            self.progress.setValue(0)
            network = {'drive-download': 'online', 'online-open': 'online', 'smb-open': 'smb'}
            in_scope = tuple(item for item in value.items if item.request in tuple(network)
                             and not getattr(self.service, 'preview_confirmed', lambda _: False)(item.hit))
            groups = {}
            if value.operation == 'open':
                for item in in_scope:
                    access = network[item.request]
                    total, unknown = groups.get(access, (0, 0))
                    groups[access] = total + (item.hit.size or 0), unknown + int(item.hit.size is None)
            full = value.space is not None and value.space.needs_confirmation
            if groups or full:
                from .open_confirmation import confirm_remote_open
                remote = tuple(item.hit for item in in_scope) or tuple(
                    item.hit for item in value.items if item.request in ('api-copy', 'drive-download'))
                try:
                    choice = confirm_remote_open(
                        self.window, remote, sum(hit.size or 0 for hit in remote),
                        sum(hit.size is None for hit in remote), groups=groups or None, space=value.space,
                        preview=not groups, file_station=set(groups) == {'online'}
                        and not any(hit.source == 'drive' for hit in remote),
                    )
                except Exception:
                    self.cancel()
                    raise
                if not self.active or self.window.closing or self.generation != self.window.query_generation or self.service is not self.window.service:
                    return
                if choice != 'open':
                    self.cancel()
                    if choice == 'file_station':
                        try:
                            for hit in remote:
                                self.window.drive.file_station(hit)
                        except (SearchError, OSError) as error:
                            self.message.setText(str(error))
                            self.window.drive.show_error(str(error))
                            return
                        self.message.setText('Gewählte Dateien in File Station geöffnet.')
                    else:
                        self.message.setText('Dateiaktion abgebrochen.')
                    self.window.status.setText(self.message.text())
                    self.window.status.show()
                    return
            self.next_item()
            return
        item = self.plan.items[self.position]
        path, preview = value
        if item.request=='file-station':
            self.window.status.setText('Ordner ist nicht als Laufwerk verbunden, in File Station geöffnet.');self.window.status.show()
        self.succeeded += 1
        if self.plan.operation == 'download':
            from pathlib import Path
            self.window.files.last_download = Path(preview)
            self.window.files.show_folder.show()
            self.window.status.setText(f'{self.succeeded} Dateien gespeichert')
            self.window.status.show()
            preview = None
        self.update_path(item.hit, path)
        hit, _ = self.window.selected()
        if hit and hit.share_path == item.hit.share_path:
            if preview is not None and self.window.preview_button.isChecked():
                self.window.clear_preview()
                self.window.preview.show_details(hit, path, hit.variant_text or getattr(self.window, "keyword", ""))
                self.window.preview.show_preview(preview, hit.name)
                self.window.preview.set_online(False)
            elif self.plan.operation == "open" and not hit.is_dir:
                self.window.open_preview.remember(identifier, hit)
                self.window.open_preview.opened(identifier)
        self.position += 1
        self.progress.setValue(self.position)
        QTimer.singleShot(0, lambda token=self.token: self.next_item(token))

    def update_path(self, hit, path):
        if path is not None:
            self.window.files.update_path(hit,path,keep_visible=True)

    def next_item(self, token=None):
        if (not self.active or self.identifier is not None or self.plan is None
                or (token is not None and token != self.token)):
            return
        if self.position >= len(self.plan.items):
            self.finish()
            return
        self.message.setText(f"{self.position} von {len(self.plan.items)} bearbeitet · {self.errors} fehlgeschlagen. Nächste Datei wird bearbeitet …")
        item, operation, service = self.plan.items[self.position], self.plan.operation, self.service
        make_space = self.plan.space is not None and self.plan.space.needs_confirmation
        self.run("batch_item", lambda event, progress: execute(service, item, operation, event, make_space=make_space))

    def failed(self, identifier, kind, text, expired):
        if not self.current(identifier):
            return
        self.identifier = None
        self.window.drive.show_error(text)
        if kind == "batch_prepare" or expired:
            self.cancel()
            self.message.setText(text)
            if expired:
                self.window.set_connection_status("Sitzung abgelaufen")
            return
        self.errors += 1
        self.last_error = text
        self.position += 1
        self.progress.setValue(self.position)
        self.message.setText(text)
        QTimer.singleShot(0, lambda token=self.token: self.next_item(token))

    def finish(self):
        plan = self.plan
        self.active = False
        self.progress.hide()
        self.cancel_button.hide()
        self.message.setText(f"Auftrag abgeschlossen: {self.succeeded} erfolgreich · {self.errors} fehlgeschlagen · "
                             f"{plan.local} bereits lokal · {plan.skipped} übersprungen · {plan.duplicates} doppelt."
                             + ("\nLetzter Fehler: " + self.last_error if self.last_error else ""))
        self.plan = None
        self.service = None
        self.row_index = {}
        self.update_controls()

    def cancel(self):
        if not self.active:
            return
        self.token += 1
        task = self.window.jobs.get(self.identifier)
        if task:
            task.cancelled.set()
        self.identifier = None
        self.active = False
        self.plan = None
        self.service = None
        self.row_index = {}
        self.progress.hide()
        self.cancel_button.hide()
        self.message.setText(f"Auftrag abgebrochen: {self.succeeded} erfolgreich, {self.errors} fehlgeschlagen. "
                             + ("Eine Bereitstellung durch Windows kann weiterlaufen." if self.window.demo else
                              "Eigene Übertragungen werden ohne weitere Verbraucher abgebrochen; gemeinsame Aufträge stehen unter Downloads."))
        self.update_controls()

    def invalidate(self, *args):
        self.cancel()
        self.panel.hide()

    def information(self):
        rows = self.window.selected_rows()
        files = [hit for hit, path in rows if not hit.is_dir]
        unknown = sum(hit.size is None for hit in files)
        MessageBox.information(self.window, "Auswahlinformationen",
            f"{len(files)} Dateien · {len(rows) - len(files)} Ordner\n"
            f"Bekannte Dateigröße: {byte_label(sum(hit.size or 0 for hit in files))}\n"
            f"{unknown} Dateigrößen unbekannt.")
