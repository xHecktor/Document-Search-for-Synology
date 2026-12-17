"""Independent Drive tasks and user-facing places, without blocking Finder."""
from .kit import Button, ListWidget
from document_search import external
from ..errors import SearchError
from dataclasses import replace
from .activity import timed_ui
from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QDialog, QListWidgetItem, QDialogButtonBox
from .kit import Section, Hint, ButtonRow, Banner, EmptyState, icons
from .dialog_kit import dialog_layout,section as content_section,StandardButtons
from .workers import Task
from .results_model import SECTION_ROLE


# Compared with the casefolded error text: "(Code 1600)" in German, "(code 1600)" in English.
UNIVERSAL_1600 = '(code 1600)'



class DriveControllerTexts(QObject):
    pass


def drive_end_reason(result):
    from ..search.result_memory import NAS_END_MINIMUM

    if result.complete:
        return ""
    if result.kind == 'memory':
        return 'memory'
    if (result.kind in {'timeout', 'network', 'http'} or result.code is not None) and len(result.hits) >= NAS_END_MINIMUM:
        return 'nas_end'
    return ""


class DriveController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.revision = 0
        self.task = None
        self.running = False
        self.status = ""
        self.incomplete = False
        self.end_reason = ""
        self.end_message = ""
        self.available = None
        self.enabled = False
        self.sections_override = None
        self.complete = False
        self.outcome = "noch nicht angefragt"
        self.label_dialog = None
        self.selection_snapshot = None
        window.table.clicked.connect(self.toggle_section)
        window.proxy.modelAboutToBeReset.connect(self.capture_selection)
        window.proxy.modelReset.connect(self.restore_selection)
    def source_note(self, query):
        from ..drive.query import translate
        from ..errors import ConfigurationError
        try:
            translation = translate(query, self.window.nas_filters.directory)
        except ConfigurationError:
            # While typing, the search field may contain an unfinished operator
            # or quote. Its normal syntax notice handles that; source text must
            # still be renderable without raising in a Qt signal callback.
            translation = translate(replace(query, text=""), self.window.nas_filters.directory)
        if query.labels:
            note = DriveControllerTexts.tr("only in Synology Drive, because labels are available only there")
            if translation.unsupported:
                note += DriveControllerTexts.tr("; the “%1” filters are unavailable in Drive, results hidden").replace("%1", ", ".join(translation.unsupported))
            return note
        note = DriveControllerTexts.tr("in your files (Universal Search)")
        if query.where == "shared":
            return DriveControllerTexts.tr("only in “Shared with me” (Synology Drive), saved search scope")
        if query.where != "everywhere" or not self.include_shared or self.available is False:
            return note
        if translation.unsupported:
            return DriveControllerTexts.tr("%1; “Shared with me” omitted: %2 is unavailable in Drive").replace("%2", ", ".join(translation.unsupported)).replace("%1", note)
        return DriveControllerTexts.tr("in your files (Universal Search) and in “Shared with me” (Synology Drive)")

    def shared_omitted(self, query):
        if query is None or query.labels or query.where != "everywhere" or not self.include_shared or self.available is False:
            return False
        from ..drive.query import translate
        from ..errors import ConfigurationError
        try:
            return bool(translate(query, self.window.nas_filters.directory).unsupported)
        except ConfigurationError:
            return False

    def cancel(self):
        self.revision += 1
        if self.task:
            self.task.cancelled.set()
        if self.running:
            self.status = DriveControllerTexts.tr("incomplete: canceled")
            self.incomplete = True
            self.complete = False
            self.outcome = "abgebrochen"
        self.running = False
        self.task = None

    def start(self, query):
        self.cancel()
        self.enabled = not self.window.demo and (bool(query.labels) or bool(query.text) and (
            query.where == "shared" or query.where == "everywhere" and self.include_shared))
        self.status = ""
        self.incomplete = False
        self.end_reason = ""
        self.end_message = ""
        self.complete = False
        self.outcome = "noch nicht angefragt"
        if not self.enabled:
            self.update_sections()
            return
        self.running = True
        self.outcome = "laufend"
        self.available = getattr(self.window.service, "drive_available", None)
        self.status = DriveControllerTexts.tr("loading …")
        revision = self.revision
        w = self.window
        service = w.service
        account_search = getattr(getattr(w, '_runtime', None), 'account_search', None)
        directory = dict(w.nas_filters.directory)
        # Abnahme L, Punkt 6: Drive prüft nach jeder Seite die gemeinsame Speichergrenze des Suchstarts.
        memory = getattr(getattr(w, '_search_progress', None), 'memory', None)
        stop = memory.drive_stop() if memory is not None else None
        from ..search.route_diagnostics import summarized_routes
        @summarized_routes
        def operation(cancelled, task):
            if account_search is not None:
                return account_search.drive_search(query, cancelled, directory, stop=stop)
            available, result, warnings = service.drive_search(query, cancelled, directory=directory,
                progress=lambda hits: task.signals.progress.emit(task.identifier, "drive", (revision, service.drive_rows(hits))),
                stop=stop)
            # PathResolver may inspect local placeholder metadata. This final
            # mapping belongs on the worker too, including exclusion results
            # which deliberately emit no provisional pages.
            return available, result, warnings, service.drive_rows(result.hits)
        self.task = self.spawn("drive", operation)
        self.task.revision = revision
        self.task.signals.progress.connect(self.progress)
        self.task.signals.completed.connect(self.completed)
        self.task.signals.failed.connect(self.failed)
        self.update_sections()
        w.pool.start(self.task)

    @property
    def include_shared(self):
        override=getattr(self.window,'history_drive_shared',None)
        return self.window.config.include_drive_shared if override is None else override

    def spawn(self, kind, operation):
        w = self.window
        w.request_id += 1
        task = Task(w.request_id, kind, lambda cancelled: operation(cancelled, task))
        w.jobs[task.identifier] = task
        task.signals.finished.connect(w.finished)
        return task

    def current(self, identifier):
        return self.task is not None and self.task.identifier == identifier

    def progress(self, identifier, kind, value):
        revision, rows = value
        if self.current(identifier) and revision == self.revision and not self.window.closing:
            self.available = True
            self.window.model.append_rows(rows)
            self.update_sections()
            self.window.refresh_facets(coalesce=True)

    @timed_ui
    def completed(self, identifier, kind, value):
        if not self.current(identifier) or self.window.closing:
            return
        self.running = False
        self.available, result, warnings, rows = value
        self.complete = bool(self.available and result.complete)
        self.outcome = "vollständig" if self.complete else "begrenzt" if self.available else "nicht verfügbar"
        runtime = getattr(self.window, '_runtime', None)
        peer_catalog = {}
        if runtime is not None and runtime.account_search is not None:
            for _, service in runtime.account_search.accounts:
                for label in getattr(service, '_drive_labels', None) or ():
                    peer_catalog[label['label_id']] = label
        labels = getattr(self.window.service, "_drive_labels", None) or ()
        self.window.set_label_catalog(labels)
        self.window.filters.set_drive_label_catalog({**peer_catalog, **{row['label_id']: row for row in labels}})
        self.incomplete = bool(self.available and not result.complete)
        self.end_reason = drive_end_reason(result)
        if self.end_reason == "memory":
            self.end_message = DriveControllerTexts.tr("incomplete: memory limit reached, narrow the search")
        elif self.end_reason == "nas_end":
            from ..search.result_memory import number
            self.end_message = DriveControllerTexts.tr("incomplete: the NAS returns no more results after %1, narrow the search").replace("%1", number(len(result.hits)))
        else:
            self.end_message = ""
        self.status = (self.end_message or DriveControllerTexts.tr("incomplete: %1").replace("%1", result.reason)
                       if self.incomplete else self.outcome_caption())
        if warnings:
            self.status += " · " + "; ".join(warnings)
        self.update_sections()
        self.window.model.append_rows(rows)
        self.window.refresh_facets(coalesce=True)
        self.window.update_load_controls()
        self.window.prepare_query()

    def failed(self, identifier, kind, message, expired):
        if not self.current(identifier) or self.window.closing:
            return
        self.running = False
        self.status = DriveControllerTexts.tr("incomplete: %1").replace("%1", message)
        self.incomplete = True
        self.complete = False
        self.outcome = "fehlgeschlagen"
        self.update_sections()
        self.window.update_load_controls()

    def outcome_caption(self):
        return {
            "noch nicht angefragt": DriveControllerTexts.tr("not requested"),
            "nicht verfügbar": DriveControllerTexts.tr("not available"),
            "vollständig": DriveControllerTexts.tr("complete"),
            "begrenzt": DriveControllerTexts.tr("limited"),
            "abgebrochen": DriveControllerTexts.tr("canceled"),
            "fehlgeschlagen": DriveControllerTexts.tr("failed"),
            "laufend": DriveControllerTexts.tr("in progress"),
        }.get(self.outcome, "")

    @property
    def sections_enabled(self):
        if self.sections_override is not None:
            return self.sections_override
        window = self.window
        state = getattr(window, 'search_state', None)
        query = state.active.query if state is not None and state.active else None
        photos = bool(query is not None and query.photos) or any(
            hit.source == 'photos' for hit, _ in getattr(getattr(window, 'model', None), 'rows', ()))
        default = self.enabled and self.available is True or photos
        if getattr(self.window, 'testlauf_active', False):
            return default
        return self.window.layout_settings.value('result_sections', default, type=bool)

    def set_sections_preference(self, checked, *, save=True):
        if save:
            self.window.layout_settings.setValue('result_sections', checked)
        else:
            self.sections_override = checked
        self.update_sections()

    def update_sections(self, *, presentation=None):
        w = self.window
        if not hasattr(w, "model"):
            return
        view = presentation if presentation is not None else w.count_presentation()
        photos_status = getattr(getattr(w, '_search_progress', None), 'photos_status', '')
        universal = view.universal_state if view.universal_applicable else ''
        error = getattr(getattr(w, '_search_progress', None), 'universal_error', '')
        if universal and UNIVERSAL_1600 in str(error).casefold():
            # Teil N4: vorübergehender Fehler der Universal Search, Wiederholen über „Erneut versuchen“.
            universal = DriveControllerTexts.tr("Universal Search reported error 1600")
        statuses = {'universal': universal,
                    'drive': self.outcome_caption() if self.enabled and self.available is not False else '',
                    'photos': photos_status}
        query = w.search_state.active.query if w.search_state.active else w.nas_filters.base
        sections = self.sections_enabled
        drive_title = DriveControllerTexts.tr("Synology Drive") if query.labels else DriveControllerTexts.tr("Shared with me")
        from .result_sections import section_visible
        open_sections = set()
        if universal and (view.universal_open or UNIVERSAL_1600 in str(error).casefold()):
            open_sections.add("universal")
        if self.enabled and self.available is not False and section_visible(0, self.outcome):
            open_sections.add("drive")
        photos_outcome = getattr(getattr(w, "_search_progress", None), "photos_outcome", "")
        if photos_outcome not in {"", "complete", "empty"}:
            open_sections.add("photos")
        w.proxy.set_sections(sections, statuses, titles={"drive": drive_title}, open_sections=open_sections)
        w.update_results_heading()

    def capture_selection(self):
        from .selection_keeper import hit_identity

        w = self.window
        def key(hit):
            return (*hit_identity(hit), hit.variant_index)
        selected = {key(hit) for hit, path in w.selected_rows() if hit is not None}
        current, _ = w.selected()
        self.selection_snapshot = selected, key(current) if current else None

    def restore_selection(self):
        if not self.selection_snapshot:
            return
        from PySide6.QtCore import QItemSelectionModel
        from .selection_keeper import hit_identity
        selected, current = self.selection_snapshot
        self.selection_snapshot = None
        if not selected and current is None:
            return
        w = self.window
        selection = w.table.selectionModel()
        for source_row, (hit, path) in enumerate(w.model.rows):
            key = (*hit_identity(hit), hit.variant_index)
            if key not in selected and key != current:
                continue
            index = w.proxy.mapFromSource(w.model.index(source_row, 0))
            if index.isValid():
                if key in selected:
                    selection.select(index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
                if key == current:
                    selection.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)

    def toggle_section(self, index):
        if index.data(SECTION_ROLE):
            self.window.proxy.toggle_section(index)
            self.window.update_load_controls()

    def action(self, kind, operation, completed, *, pool=None, finished=None):
        task = self.spawn(kind, lambda cancelled, task: operation(cancelled))
        def ready(identifier, kind, value):
            if self.window.closing or task.cancelled.is_set():
                return
            context = external.permission.set(task.external_permission)
            try:
                completed(value)
            finally:
                external.permission.reset(context)
        task.signals.completed.connect(ready)
        task.signals.failed.connect(self.action_failed)
        task.signals.finished.connect(lambda identifier: self.window.update_load_controls() if not self.window.closing else None)
        if finished is not None:task.signals.finished.connect(lambda _:finished())
        (pool or self.window.pool).start(task)
        return task

    def action_failed(self, identifier, kind, text, expired):
        w = self.window
        if identifier == w.action_id:
            w.action_id = None
        if kind in {"drive_preview", "file_preview", "file_prepare"} and w.preview_id == identifier:
            w.preview_id = None
            w.preview.show_message(text,state="fehler")
            w.preview.set_online(True, reason=text)
        if expired:
            w.set_connection_status('expired')
        self.show_error(text)

    def show_error(self, text):
        self.window.status.setText(text)
        self.window.status.show()

    def browser_session_notice(self, application, hit=None):
        config = self.service_for_hit(hit).config if hit is not None and hit.account_id else self.window.config
        return (DriveControllerTexts.tr("%1 opened in the browser. Sign in there as “%2”, or DSM will report “Destination folder not found”.")
                .replace("%2", config.username).replace("%1", application))

    def service_for_hit(self, hit):
        runtime = getattr(self.window, '_runtime', None)
        return runtime.service_for_hit(hit) if runtime is not None else self.window.service

    def browser_opened(self, application, hit):
        self.window.statusBar().showMessage(self.browser_session_notice(application, hit),8000)

    def open_account_url(self, url, hit, application):
        from PySide6.QtCore import QUrl
        from ..drive.browser_profiles import launch_browser, plan_browser

        w = self.window
        runtime = getattr(w, '_runtime', None)
        if runtime is None:
            external.open_url(QUrl(url))
            self.browser_opened(application, hit)
            return
        config = self.service_for_hit(hit).config
        plan = plan_browser(config, url, runtime.settings_store.path.parent / 'browser-profiles')
        def opened(_=None):
            message = self.browser_session_notice(application, hit)
            w.statusBar().showMessage(' '.join(filter(None, (plan.notice, message))), 8000)

        if plan.arguments:
            external.dispatch('browser', url, lambda: self.action(
                'dsm_browser', lambda event: launch_browser(plan, event), opened,
            ))
        else:
            external.open_url(QUrl(url))
            opened()

    def can_open_photos(self, hit):
        from ..photos.api import photo_location

        try:
            service = self.service_for_hit(hit)
        except SearchError:
            return False
        if not hasattr(service, 'photos_spaces'):
            return False
        location = photo_location(hit, service.config.username)
        return location is not None and location[0] in service.photos_spaces()

    def photos_browser(self, hit):
        service = self.service_for_hit(hit)
        status = self.window.statusBar()
        status.showMessage(DriveControllerTexts.tr("Looking up the Synology Photos link …"))

        def ready(url):
            if url:
                self.open_account_url(url, hit, 'Synology Photos')
            else:
                status.showMessage(DriveControllerTexts.tr("Not found in Synology Photos (not indexed yet?)"), 8000)

        self.action('photos_browser_lookup', lambda event: service.photos_browser_url(hit, event), ready)

    def file_station(self,hit):
        from ..drive.browser import file_station_url

        self.open_account_url(file_station_url(self.service_for_hit(hit).config, hit.share_path), hit, 'File Station')

    def browser(self, hit):
        w=self.window;service=self.service_for_hit(hit)
        if hit.source!='drive' and not hit.share_path.startswith('/home/'):
            self.file_station(hit);return
        w.statusBar().showMessage(DriveControllerTexts.tr("Looking up the Drive link …"))
        def ready(result):
            if result.url:
                self.open_account_url(result.url, hit, 'Synology Drive')
                if result.outcome=='folder' and not hit.is_dir:w.statusBar().showMessage(DriveControllerTexts.tr("Found and opened only the folder in Drive. %1").replace("%1", self.browser_session_notice("Synology Drive", hit)),8000)
            else:
                from .message_dialog import MessageDialog,StandardButton
                box=MessageDialog(w, DriveControllerTexts.tr("Synology Drive"), DriveControllerTexts.tr("No unique match in Drive. Use “Show in File Station”."),StandardButton.Yes|StandardButton.Close,StandardButton.Close)
                box.buttons[StandardButton.Yes].setText(DriveControllerTexts.tr("Show in File Station"));box.exec()
                if box.chosen==StandardButton.Yes:self.file_station(hit)
        self.action('drive_browser_lookup',lambda event:service.browser_lookup(hit,event),ready)

    def download(self, hit, *, preview=False):
        self.window.files.act(hit,'preview' if preview else 'open')

    def folder(self, hit):
        dialog = QDialog(self.window)
        dialog.setProperty('diagnosticWindowTitle', "Folder contents")
        dialog.setWindowTitle(hit.name)
        dialog.resize(650, 450)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout=dialog_layout(dialog)
        notice=Banner(kind="info", text=DriveControllerTexts.tr("Loading folder contents …"));status=notice.text
        listing = ListWidget()
        layout.addWidget(notice)
        section=content_section(layout,DriveControllerTexts.tr("Folder contents"),expand=True);section.add(listing,1)
        empty=EmptyState(DriveControllerTexts.tr("No entries"),DriveControllerTexts.tr("Loading the folder contents …"),icon='folder');section.add(empty,1);listing.hide()
        close=Button(DriveControllerTexts.tr("Close"));close.clicked.connect(dialog.close);layout.addWidget(ButtonRow([close]))
        active = {"task": None, "generation": 0, "closed": False}
        service = self.service_for_hit(hit)
        def load(folder):
            active["generation"] += 1
            generation = active["generation"]
            if active["task"]:
                active["task"].cancelled.set()
            listing.clear()
            def ready(result):
                if active["closed"] or generation != active["generation"]:
                    return
                for child in result.hits:
                    if hasattr(service, 'own_hit'):
                        child = service.own_hit(child)
                    item=QListWidgetItem(child.name,listing);item.setIcon(icons.icon("folder" if child.is_dir else "file",listing))
                    item.setData(Qt.ItemDataRole.UserRole, child)
                listing.setVisible(bool(result.hits));empty.setVisible(not result.hits)
                loaded = len(result.hits)
                caption = (DriveControllerTexts.tr("%n loaded · complete", "", loaded) if result.complete
                           else DriveControllerTexts.tr("%n loaded · incomplete: %1", "", loaded)
                           .replace("%1", result.reason))
                status.setText(caption)
            from ..search.result_memory import ResultMemory, effective_memory_mb
            stop = ResultMemory(effective_memory_mb(service.config)).drive_stop()
            active["task"] = self.action("drive_folder", lambda event: service.drive_api(event).list_children(folder.doc_id[6:], stop=stop), ready)
        def opened(item):
            child = item.data(Qt.ItemDataRole.UserRole)
            if child.is_dir:
                load(child)
            else:
                self.download(child)
        listing.itemActivated.connect(opened)
        def closed(*args):
            active["closed"] = True
            if active["task"]:
                active["task"].cancelled.set()
        dialog.destroyed.connect(closed)
        dialog.show()
        load(hit)

    def connect_labels(self, widget):
        """Populate a shared picker on workers, with stale/destroyed guards."""
        from shiboken6 import isValid
        widget.catalog_generation = 0
        def load(force=False):
            widget.catalog_generation += 1
            generation = widget.catalog_generation
            widget.message.setText(DriveControllerTexts.tr("Loading labels …"))
            def ready(rows):
                if not isValid(widget) or generation != widget.catalog_generation:
                    return
                self.window.set_label_catalog(rows)
                widget.set_catalog(rows)
                self.window.prepare_query()
                widget.message.setText(DriveControllerTexts.tr("Labels are only available in Drive. AND checks each label separately."))
            task = self.spawn("drive_labels", lambda cancelled, task: self.window.service.drive_labels(cancelled, refresh=force))
            task.signals.completed.connect(lambda identifier, kind, rows: ready(rows))
            def failed(identifier,kind,text,expired):
                if isValid(widget) and generation==widget.catalog_generation:
                    widget.message.setText(text)
                    self.window.label_catalog_failed()
            task.signals.failed.connect(failed)
            self.window.pool.start(task)
        widget.refresh_requested.connect(lambda: load(True))
        widget.set_catalog(tuple(self.window.model.labels.values()) if getattr(self.window.model, "labels", None) else ())
        load()

    def choose_labels(self):
        if self.label_dialog:
            self.label_dialog.show()
            self.label_dialog.raise_()
            return
        from .special_condition import SpecialConditionRow
        dialog = QDialog(self.window)
        dialog.setWindowTitle(DriveControllerTexts.tr("Search filter: label"))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.label_dialog = dialog
        dialog.destroyed.connect(lambda: setattr(self, "label_dialog", None))
        layout=dialog_layout(dialog)
        base = self.window.nas_filters.base
        row = SpecialConditionRow(dict(special="labels", labels=base.labels, label_match=base.label_match), removable=False)
        section=content_section(layout,DriveControllerTexts.tr("Labels"),expand=True);section.add(row,1)
        dialog.label_list, dialog.label_match = row.value.listing, row.operator
        dialog.label_selection = row.value
        buttons = StandardButtons(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(DriveControllerTexts.tr("Apply"))
        buttons.button(QDialogButtonBox.StandardButton.Ok).setDefault(True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(DriveControllerTexts.tr("Cancel"))
        layout.addWidget(buttons)
        def accept():
            selected = row.value.values()
            if len(selected) > 100:
                row.value.message.setText(DriveControllerTexts.tr("Select no more than 100 labels."))
                return
            base = self.window.nas_filters.base
            where = "everywhere" if selected and not base.labels else "ordinary" if not selected and base.where == "mydrive" else base.where
            self.window.nas_filters.base = replace(base, labels=selected, label_match=row.operator.currentData(), where=where)
            self.window.nas_filters.changed.emit()
            dialog.accept()
        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)
        row.value.accepted.connect(accept)
        settings = self.window.layout_settings
        size = settings.value("label_picker/size")
        if size is not None:
            from .geometry import available_geometry
            area = available_geometry(dialog)
            dialog.resize(size.boundedTo(area.size()))
        dialog.finished.connect(lambda *_: settings.setValue("label_picker/size", dialog.size()))
        self.connect_labels(row.value)
        dialog.show()
        row.value.search.setFocus()
