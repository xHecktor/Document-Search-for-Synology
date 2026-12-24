"""NAS conditions, chips and facet requests with fixed widget inputs."""
from PySide6.QtCore import Qt, QTimer, QObject
from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget
from ...errors import SearchError
from dataclasses import replace
from math import ceil
from time import monotonic
from ..workers import Task
from dataclasses import dataclass
from typing import Any
from PySide6.QtCore import QObject,Signal
from .runtime import Runtime
from .tasks import TaskBus
from .dialogs import Dialogs
from .state import FilterState, LegacyServices, defined
from .requests import invoke


class FiltersTexts(QObject):
    pass


FACET_REFRESH_MS = 500


@dataclass
class FiltersControls:
    dialog_parent: QWidget
    chip_bar: Any
    filter_button: Any
    filter_scroll: Any
    filter_timer: Any
    filters: Any
    layout_settings: Any
    model: Any
    nas_filters: Any
    preview: Any
    proxy: Any
    search_state: Any
    status: Any
    table: Any


class FiltersController(QObject):
    prepare_query_requested=Signal(object)
    prepared_query_requested=Signal(object)
    queue_preview_requested=Signal(object)
    refresh_saved_state_requested=Signal(object)
    selected_requested=Signal(object)
    update_load_controls_requested=Signal(object)

    def __init__(self,runtime: Runtime,tasks: TaskBus,controls: FiltersControls,dialogs: Dialogs,services: LegacyServices,filter_state: FilterState):
        super().__init__()
        self.runtime=runtime;self.tasks=tasks;self.controls=controls;self.dialogs=dialogs;self.services=services
        self.filter_state=filter_state
        self._facets_at = float('-inf')
        self._facet_query = None
        self.facet_timer = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self.facet_timer.timeout.connect(lambda: self.refresh_facets(coalesce=True))


    def filters_changed(self):
        if defined(self.services, 'batch'):
            self.services.batch.invalidate()
        self.prepare_query()

    def condition_dialog(self, conditions, *, single, anchor=None):
        from ..criteria_dialog import CriteriaDialog
        dialog = CriteriaDialog(conditions, self.controls.dialog_parent, directory=self.controls.nas_filters.directory, known=self.controls.nas_filters.known, single=single, anchor=anchor, settings=self.controls.layout_settings)
        dialog.directory_requested.connect(self.load_directory)
        self.controls.nas_filters.active_editor = dialog
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            self.controls.nas_filters.active_editor = None
        return dialog.conditions() if accepted else None

    def focus_storage(self):
        self.controls.dialog_parent.activateWindow()
        self.controls.filter_button.setChecked(True)
        self.controls.filter_scroll.show()
        self.controls.filter_scroll.ensureWidgetVisible(self.controls.filters.shares)
        self.controls.filters.shares.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.controls.filters.shares.setFocus()
        QTimer.singleShot(0, self.controls.filters.shares, self.controls.filters.shares.setFocus)

    def edit_kind(self):
        from ..special_condition import SpecialConditionRow
        from PySide6.QtWidgets import QDialogButtonBox
        dialog = QDialog(self.controls.dialog_parent)
        dialog.setWindowTitle(FiltersTexts.tr("Search filters: result type"))
        layout = QVBoxLayout(dialog)
        row = SpecialConditionRow(dict(special='kind', kind=self.controls.nas_filters.kind), removable=False)
        layout.addWidget(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(FiltersTexts.tr("Apply"))
        buttons.button(QDialogButtonBox.StandardButton.Ok).setDefault(True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(FiltersTexts.tr("Cancel"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        row.value.setFocus()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.controls.nas_filters.set_kind(row.value.currentData())

    def add_filter(self, field):
        if field == 'photos':
            self.edit_photos()
            return
        if field == 'kind':
            self.edit_kind()
            return
        if field == 'labels':
            self.services.drive.choose_labels()
            return
        from ...search.criteria import presented_operators
        key, label, operator = presented_operators(field)[0]
        if key == 'on':
            operator = 'atleast'
        values = self.condition_dialog([dict(field=field, operator=operator, value='', end='')], single=True, anchor=self.controls.chip_bar.add_button)
        if values:
            self.controls.nas_filters.add(values[0])

    def edit_chip(self, item):
        if item.key == 'photos':
            self.edit_photos()
            return
        if item.key == 'kind':
            self.edit_kind()
            return
        if item.key == 'labels':
            self.services.drive.choose_labels()
            return
        if item.key != 'criterion' or not item.editable:
            return
        condition = dict(self.controls.nas_filters.extra_criteria[item.index])
        if 'group' in condition:
            self.edit_all_filters()
            return
        anchor = next((c for c in self.controls.chip_bar.chips if c.item == item), None)
        values = self.condition_dialog([condition], single=True, anchor=anchor)
        if values:
            self.controls.nas_filters.replace_at(item.index, values[0])

    def edit_photos(self):
        from ..kit import CheckBox, Choice, DecisionDialog, Rating, TextField
        from ..photo_filters import photo_filter_form

        nas_filters = self.controls.nas_filters
        dialog = DecisionDialog(FiltersTexts.tr("Synology Photos"), FiltersTexts.tr("These search filters apply to Synology Photos. The search text is also sent to Universal Search."),
                                self.controls.dialog_parent, accept=FiltersTexts.tr("Apply"))
        places = sorted({value for hit, _ in self.controls.model.rows for value in hit.photo_places})
        albums = sorted({value for hit, _ in self.controls.model.rows for value in hit.photo_albums})
        form, fields = photo_filter_form(nas_filters.base, label_width=80, place_options=places)
        album = Choice(albums, editable=True)
        album.lineEdit().setMaxLength(512)
        album.setEditText(nas_filters.base.photo_album)
        form.add_row(FiltersTexts.tr("Album"), album)
        fields['photo_album'] = album
        topic = TextField(nas_filters.base.photo_concept)
        topic.setMaxLength(512)
        form.add_row(FiltersTexts.tr("Subject"), topic)
        fields['photo_concept'] = topic
        rating = Rating(nas_filters.base.photo_rating, editable=True)
        favorite = CheckBox(FiltersTexts.tr("Favorites only"))
        favorite.setChecked(nas_filters.base.photo_favorite)
        form.add_row(FiltersTexts.tr("Minimum rating"), rating)
        form.add_row('', favorite)
        service = getattr(self.runtime, 'service', None)
        read_options = getattr(service, 'photo_filter_options', None)
        if read_options is not None:
            from ..deferred import submit

            def present(values):
                for choice, options in ((fields['photo_place'], values[0]), (album, values[1])):
                    current = choice.currentText()
                    for value in options:
                        if choice.findText(value) < 0:
                            choice.addItem(value)
                    choice.setEditText(current)

            submit(dialog, 'photos_filter_options', read_options, present)
        dialog.section(FiltersTexts.tr("Search photos")).add(form)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            nas_filters.set_photos(photo_rating=rating.value(), photo_favorite=favorite.isChecked(),
                                   **{key: (field.currentText() if isinstance(field, Choice) else field.text()).strip()
                                      for key, field in fields.items()})


    def group_chips(self, indices):
        self.controls.chip_bar.clear_selection()
        self.controls.nas_filters.group(indices)

    def remove_chip(self, item):
        self.controls.chip_bar.clear_selection()
        if item.key == 'criterion':
            self.controls.nas_filters.remove_at(item.index)
        else:
            self.controls.nas_filters.remove_key(item.key)

    def edit_all_filters(self):
        from ..nas_query_dialog import NasQueryDialog
        try:
            query = self.prepared_query()
        except SearchError:
            query = self.controls.nas_filters.base
        query = replace(query, extra_criteria=tuple(self.controls.nas_filters.extra_criteria))
        dialog = NasQueryDialog(query, self.controls.dialog_parent, directory=self.controls.nas_filters.directory, known=self.controls.nas_filters.known, settings=self.controls.layout_settings, labels_connector=self.services.drive.connect_labels)
        dialog.directory_requested.connect(self.load_directory)
        self.controls.nas_filters.active_editor = dialog
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.controls.nas_filters.restore(dialog.query())
        finally:
            self.controls.nas_filters.active_editor = None

    def adopt_nas_filter(self, equivalent):
        """A facet or older local filter becomes a NAS chip (3.6a)."""
        if 'kind' in equivalent:
            self.controls.nas_filters.set_kind(equivalent['kind'])
        else:
            self.controls.nas_filters.add(equivalent['condition'])

    def apply_filters(self, filters):
        if defined(self.services, 'batch'):
            self.services.batch.invalidate()
        self.filter_state.pending_filters = filters
        self.refresh_saved_state()
        self.controls.search_state.set_filters(filters)
        self.controls.filter_timer.start()

    def commit_filters(self):
        self.controls.filter_timer.stop()
        if self.controls.nas_filters.base.where == 'folder' and (not (self.filter_state.pending_filters.share_prefix or self.filter_state.pending_filters.folders)):
            self.controls.nas_filters.base = replace(self.controls.nas_filters.base, where='everywhere')
            self.prepare_query()
        self.controls.proxy.set_filters(self.filter_state.pending_filters)
        self.refresh_facets()
        self.update_load_controls()
        self.queue_preview()

    def refresh_facets(self, *, coalesce=False, flush_pending=False):
        if self.tasks.closing or (flush_pending and not self.facet_timer.isActive()):
            return
        if coalesce:
            query = self.controls.search_state.active
            if query is not self._facet_query:
                # The first results of a new search need their filters immediately.
                self._facet_query = query
                self._facets_at = float('-inf')
            remaining = FACET_REFRESH_MS - (monotonic() - self._facets_at) * 1000
            if remaining > 0 or self.filter_state.facet_id is not None:
                # The timer also processes the last page if no subsequent page arrives.
                if not self.facet_timer.isActive():
                    self.facet_timer.start(ceil(remaining) if remaining > 0 else FACET_REFRESH_MS)
                return
        self.facet_timer.stop()
        from ...search.facets import counts
        from ..result_merging import projected_photo_rows
        self.controls.filters.availability.set_stale_counts(self.controls.proxy.stale_availability())
        self.filter_state.facet_revision += 1
        revision = self.filter_state.facet_revision
        predicate = self.controls.proxy.nas_predicate
        rows = tuple(row for row in projected_photo_rows(self.controls.model)
                     if predicate is None or predicate(row[0]))
        self._facets_at = monotonic() if rows else float('-inf')
        filters = self.controls.proxy.filters
        old = self.tasks.jobs.get(self.filter_state.facet_id)
        if old:
            old.cancelled.set()
        if len(rows) <= 1500:
            self.filter_state.facet_id = None
            self.controls.filters.set_facets(counts(rows, filters))
            return
        self.tasks.request_id += 1
        identifier = self.tasks.request_id
        self.filter_state.facet_id = identifier
        task = Task(identifier, 'facets', lambda event: (revision, counts(rows, filters, event)))
        task.signals.completed.connect(self.tasks.completed.emit)
        task.signals.failed.connect(self.tasks.failed.emit)
        task.signals.finished.connect(self.tasks.finished.emit)
        self.tasks.jobs[identifier] = task
        self.tasks.pool.start(task)

    def load_directory(self):
        if self.filter_state.directory_id is not None:
            return
        self.tasks.request_id += 1
        identifier = self.tasks.request_id
        self.filter_state.directory_id = identifier
        task = Task(identifier, 'directory', lambda event: self.runtime.service.directory(event))
        task.signals.completed.connect(self.tasks.completed.emit)
        task.signals.failed.connect(self.tasks.failed.emit)
        task.signals.finished.connect(self.tasks.finished.emit)
        self.tasks.jobs[identifier] = task
        self.controls.status.setText(FiltersTexts.tr("Reading DSM users and groups …"))
        self.tasks.pool.start(task)

    def set_label_catalog(self, rows):
        catalog = {row['label_id']: row for row in rows}
        self.controls.model.labels = catalog
        self.controls.filters.set_drive_label_catalog(catalog)
        self.controls.nas_filters.directory = dict(self.controls.nas_filters.directory, labels=catalog, labels_state='loaded')
        if defined(self.controls, 'search_state'):
            self.prepare_query()
        self.controls.table.viewport().update()
        if defined(self.services, 'tiles'):
            self.services.tiles.view.viewport().update()
        hit, _ = self.selected()
        if hit and hit.labels:
            from ...search.labels import label_names
            from ..preview.details import labels_caption
            for row in range(self.controls.preview.metadata.rowCount()):
                if self.controls.preview.metadata.item(row, 0).text() == labels_caption():
                    self.controls.preview.metadata.item(row, 1).setText(', '.join(label_names(hit.labels, catalog)))

    def label_catalog_failed(self):
        self.controls.nas_filters.directory = dict(self.controls.nas_filters.directory, labels_state='failed')
        self.prepare_query()

    def show_query_summary(self, query):
        from ...search import operator_status
        from ...search.nas_query import thaw
        markers = {}
        for item in query.summary_items(self.controls.nas_filters.directory):
            if item.key != 'criterion':
                continue
            condition = thaw(query.extra_criteria[item.index])
            members = condition.get('group') or [condition]
            tips = [operator_status.hint(m['field'], m['operator']) for m in members]
            tip = '\n'.join((t for t in tips if t))
            marker = ''
            if tip:
                marker = 'warning' if any((operator_status.status(m['field'], m['operator']) in (operator_status.SUSPICIOUS, operator_status.REFUTED) for m in members)) else 'open'
            if marker:
                markers['criterion', item.index] = (marker, tip)
        directory = dict(self.controls.nas_filters.directory, labels=self.controls.model.labels if hasattr(self.controls.model, 'labels') else {})
        from ..filter_picker import field_hint
        items = []
        for item in query.summary_items(directory):
            if item.key == 'criterion':
                condition = thaw(query.extra_criteria[item.index])
                members = condition.get('group') or [condition]
                hints = list(dict.fromkeys((field_hint(member['field']) for member in members if field_hint(member['field']))))
                item = replace(item, tooltip='\n'.join([item.tooltip, *hints]))
            items.append(item)
        self.controls.chip_bar.set_items(items, markers)

    def prepare_query(self,*args,**kwargs):
        return invoke(self.prepare_query_requested,*args,**kwargs)

    def prepared_query(self,*args,**kwargs):
        return invoke(self.prepared_query_requested,*args,**kwargs)

    def queue_preview(self,*args,**kwargs):
        return invoke(self.queue_preview_requested,*args,**kwargs)

    def refresh_saved_state(self,*args,**kwargs):
        return invoke(self.refresh_saved_state_requested,*args,**kwargs)

    def selected(self,*args,**kwargs):
        return invoke(self.selected_requested,*args,**kwargs)

    def update_load_controls(self,*args,**kwargs):
        return invoke(self.update_load_controls_requested,*args,**kwargs)

    def completed(self, identifier, kind, value):
        if kind == 'facets':
            if identifier == self.filter_state.facet_id:
                revision, facets = value
                if revision == self.filter_state.facet_revision:
                    self._facets_at = monotonic()
                    self.controls.filters.set_facets(facets)
                self.filter_state.facet_id = None
            return True
        if kind == 'directory':
            if identifier == self.filter_state.directory_id:
                self.filter_state.directory_id = None
                self.controls.nas_filters.directory = {**self.controls.nas_filters.directory, **value, 'labels': self.controls.model.labels}
                editor = self.controls.nas_filters.active_editor
                if editor:
                    editor.refresh_directory(value)
                self.controls.status.setText(FiltersTexts.tr("DSM names loaded; owners and groups can be selected in the condition editor."))
            return True
        return False

    def failed(self, identifier, kind, text, expired):
        if kind == 'facets':
            if identifier == self.filter_state.facet_id:
                self.filter_state.facet_id = None
            return True
        if kind == 'directory':
            if identifier == self.filter_state.directory_id:
                self.filter_state.directory_id = None
                self.controls.status.setText(text + FiltersTexts.tr(" Manual search conditions are still available."))
            return True
        return False
