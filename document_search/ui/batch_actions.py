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


from ..formatting import file_size as byte_label, number



class BatchActionsTexts(QObject):
    pass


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
        for label, callback in ((BatchActionsTexts.tr("Open"), window.open_selected), (BatchActionsTexts.tr("Copy paths"), window.copy_path)):
            button = Button(label)
            button.clicked.connect(lambda checked=False, c=callback: c())
            row.addWidget(button)
        self.actions = MenuButton(BatchActionsTexts.tr("More actions …"))
        menu = QMenu(self.actions)
        for label, callback in (
            (BatchActionsTexts.tr("Show in File Explorer"), lambda: window.open_selected(True)),
            (BatchActionsTexts.tr("Download"), window.download_selected),
            (BatchActionsTexts.tr("Copy NAS paths"), lambda: window.copy_selection("nas")),
            (BatchActionsTexts.tr("Copy filenames"), lambda: window.copy_selection("name")),
            (BatchActionsTexts.tr("Selection information"), self.information),
            (BatchActionsTexts.tr("Clear selection"), window.table.clearSelection),
        ):
            menu.addAction(label, lambda checked=False, callback=callback: callback())
        self.actions.setMenu(menu)
        row.addWidget(self.actions)
        self.all_button = MenuButton(BatchActionsTexts.tr("Load previews"))
        self.all_button.setAccessibleName(BatchActionsTexts.tr("Load previews"))
        # These commands outlive a popup's contents. QMenu.clear() deletes
        # menu-owned actions even when the controller still holds their wrappers.
        self.preview_menu = None
        self.selected_preview_action = QAction(BatchActionsTexts.tr("For selected results"), self)
        self.visible_preview_action = QAction(BatchActionsTexts.tr("For all displayed results"), self)
        self.selected_preview_action.triggered.connect(lambda:self.start("preview"))
        self.visible_preview_action.triggered.connect(lambda:self.start("preview", all_results=True))
        self.restore_preview_menu()
        modes = (('', 'compact'), ('', 'tiles_medium'), ('', 'map'))
        self.views = SegmentedGroup(modes, icons={
            'compact': ('list', BatchActionsTexts.tr("Details")), 'tiles_medium': ('tiles', BatchActionsTexts.tr("Tiles")), 'map': ('map', BatchActionsTexts.tr("Map")),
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
        self.cancel_button = Button(BatchActionsTexts.tr("Cancel job"))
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
            self.selection_label.setText(BatchActionsTexts.tr("%1 selected").replace("%1", str(count)))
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
                set_enabled(control, enabled, BatchActionsTexts.tr("Select eligible results first; wait for any active preview to finish."))
                if control is self.all_button:
                    control.setToolTip(
                        BatchActionsTexts.tr("All results from the fully loaded search, with active result filters applied. File count and total size are confirmed before staging.")
                    )

    def complete_search(self):
        w = self.window
        return (w.end_state == "observed" and not w.loading and not w.prefetch_pending
                and (not hasattr(w, "drive") or not w.drive.running and (not w.drive.enabled or w.drive.available is False or not w.drive.incomplete))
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
                if drive is not None and drive.enabled and (drive.running or drive.incomplete):
                    reasons.append(BatchActionsTexts.tr("Drive results are incomplete."))
                if w.expansion_waiting or w.expansion_limited:
                    reasons.append(BatchActionsTexts.tr("Related terms are still loading."))
                if w.loading or w.prefetch_pending or w.end_state != 'observed' or not reasons:
                    reasons.append(BatchActionsTexts.tr("Loading more results is still pending."))
                from .message_dialog import MessageDialog, StandardButton

                generation, service = w.query_generation, w.service
                box = MessageDialog(w, BatchActionsTexts.tr("Search results still loading"), ' '.join(reasons),
                                    StandardButton.Yes | StandardButton.Cancel, StandardButton.Cancel,
                                    captions={StandardButton.Yes: BatchActionsTexts.tr("Load for the %Ln visible result(s)", "", len(rows))})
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
            BatchActionsTexts.tr("all currently displayed results (local result filters applied)")
            if all_results else BatchActionsTexts.tr("the selected results")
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
        #: %v is the progress so far; the progress bar fills it in.
        self.progress.setFormat(BatchActionsTexts.tr("%v / %n file(s) checked", "", len(rows)))
        self.progress.setValue(0)
        self.cancel_button.show()
        self.message.setText(BatchActionsTexts.tr("Checking files and sizes; staging has not started yet …"))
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
            #: %v is the progress so far; the progress bar fills it in.
            self.progress.setFormat(BatchActionsTexts.tr("%v / %n file(s) processed", "", len(value.items)))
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
                        self.message.setText(BatchActionsTexts.tr("Selected files opened in File Station."))
                    else:
                        self.message.setText(BatchActionsTexts.tr("File action canceled."))
                    self.window.status.setText(self.message.text())
                    self.window.status.show()
                    return
            self.next_item()
            return
        item = self.plan.items[self.position]
        path, preview = value
        if item.request=='file-station':
            self.window.status.setText(BatchActionsTexts.tr("The folder has no mapped drive, so it was opened in File Station."));self.window.status.show()
        self.succeeded += 1
        if self.plan.operation == 'download':
            from pathlib import Path
            self.window.files.last_download = Path(preview)
            self.window.files.show_folder.show()
            self.window.status.setText(BatchActionsTexts.tr("%Ln file(s) saved", "", self.succeeded))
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
        self.message.setText(BatchActionsTexts.tr("%1 of %2 processed · %3 failed. Processing the next file …").replace("%3", str(self.errors)).replace("%2", str(len(self.plan.items))).replace("%1", str(self.position)))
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
                self.window.set_connection_status('expired')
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
        self.message.setText(BatchActionsTexts.tr("Job complete: %1 successful · %2 failed · %3 already local · %4 skipped · %Ln duplicate(s).", "", plan.duplicates)
                             .replace("%4", number(plan.skipped)).replace("%3", number(plan.local))
                             .replace("%2", number(self.errors)).replace("%1", number(self.succeeded))
                             + ("\n" + BatchActionsTexts.tr("Last error: %1").replace("%1", self.last_error) if self.last_error else ""))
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
        self.message.setText(BatchActionsTexts.tr("Job canceled: %1 successful, %2 failed. ").replace("%2", str(self.errors)).replace("%1", str(self.succeeded))
                             + (BatchActionsTexts.tr("Windows may continue staging the files.") if self.window.demo else
                              BatchActionsTexts.tr("Transfers with no other consumers are canceled; shared jobs are listed under Downloads.")))
        self.update_controls()

    def invalidate(self, *args):
        self.cancel()
        self.panel.hide()

    def information(self):
        rows = self.window.selected_rows()
        files = [hit for hit, path in rows if not hit.is_dir]
        unknown = sum(hit.size is None for hit in files)
        MessageBox.information(self.window, BatchActionsTexts.tr("Selection information"),
            #: %1 is a text such as "2 files", %2 such as "3 folders", %4 such as "4 file sizes unknown."
            BatchActionsTexts.tr("%1 · %2\nKnown file size: %3\n%4")
            .replace("%4", BatchActionsTexts.tr("%Ln file size(s) unknown.", "", unknown))
            .replace("%3", byte_label(sum(hit.size or 0 for hit in files)))
            .replace("%2", BatchActionsTexts.tr("%Ln folder(s)", "", len(rows) - len(files)))
            .replace("%1", BatchActionsTexts.tr("%Ln file(s)", "", len(files))))
