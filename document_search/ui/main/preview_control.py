"""Preview selection, asynchronous requests and docking controls."""
from ...formatting import file_size, exact_size
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget
from document_search.ui.message_dialog import MessageBox
from ...errors import SearchError
from ..workers import Task
from dataclasses import dataclass
from typing import Any
from PySide6.QtCore import QObject,Signal
from .runtime import Runtime
from .tasks import TaskBus
from .dialogs import Dialogs
from .state import PreviewState, SearchProgress, LegacyServices, optional, defined
from .requests import invoke
from ..selection_keeper import hit_identity


class PreviewControlTexts(QObject):
    pass


@dataclass
class PreviewControls:
    dialog_parent: QWidget
    layout_settings: Any
    preview: Any
    preview_button: Any
    preview_position_actions: Any
    preview_position_combo: Any
    preview_timer: Any
    right_splitter: Any


class PreviewController(QObject):
    office_text_ready=Signal(object)
    selected_requested=Signal(object)
    selected_rows_requested=Signal(object)

    def __init__(self,runtime: Runtime,tasks: TaskBus,controls: PreviewControls,dialogs: Dialogs,services: LegacyServices,preview_state: PreviewState, search_progress: SearchProgress):
        super().__init__()
        self.runtime=runtime;self.tasks=tasks;self.controls=controls;self.dialogs=dialogs;self.services=services
        self.preview_state=preview_state
        self.photos_id = None
        self.search_progress=search_progress
        self.office_text_ready.connect(self.present_office_text)
        self.controls.preview.information_changed.connect(self.save_information_mode)

    def save_information_mode(self,mode):
        from dataclasses import replace
        if mode==self.runtime.config.preview_information:return
        config=replace(self.runtime.config,preview_information=mode)
        if self.runtime.settings_store is not None:
            try:self.runtime.settings_store.save(config)
            except (SearchError,OSError) as error:
                from ...diagnostics import failure
                failure('preview_information',error)
                return
        self.runtime.config=config
        self.runtime.service.config=config


    def set_preview_position(self, position):
        if position not in {'right', 'bottom'} or position == self.preview_state.preview_position:
            return
        if self.preview_state.preview_dialog is None:
            self.controls.right_splitter.save()
        self.controls.layout_settings.setValue('zoom_' + self.preview_state.preview_position, self.controls.preview.zoom.currentData())
        self.controls.layout_settings.setValue('zoom_percent_' + self.preview_state.preview_position, self.controls.preview.zoom_percent.value())
        self.preview_state.preview_position = position
        self.controls.preview.set_layout(position)
        mode = self.controls.layout_settings.value('zoom_' + position, 'page' if position == 'right' else 'width')
        self.controls.preview.restore_zoom(mode, self.controls.layout_settings.value('zoom_percent_' + position, 100, type=int))
        for value, action in self.controls.preview_position_actions.items():
            action.setChecked(value == position)
        self.controls.right_splitter.setOrientation(Qt.Orientation.Horizontal if position == 'right' else Qt.Orientation.Vertical)
        self.controls.right_splitter.key='splitters/layout_'+position
        state = self.controls.layout_settings.value(self.controls.right_splitter.key)
        if state:
            self.controls.right_splitter.setSizes([int(v) for v in state])
        else:
            self.controls.right_splitter.setSizes([700, 450] if position == 'right' else [540, 300])
        self.controls.preview_position_combo.setCurrentIndex(self.controls.preview_position_combo.findData(position))
        self.controls.layout_settings.setValue('preview_position', position)

    def detach_preview(self):
        if self.preview_state.preview_dialog:
            self.preview_state.preview_dialog.showMaximized()
            self.preview_state.preview_dialog.raise_()
            return
        self.controls.right_splitter.save()
        from ..workspace_window import WorkspaceDialog
        dialog = WorkspaceDialog(self.controls.dialog_parent)
        dialog.setWindowTitle(PreviewControlTexts.tr("Document preview"))
        dialog.setWindowFlags(dialog.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint)
        dialog.resize(1050, 900)
        layout = QVBoxLayout(dialog)
        layout.addWidget(self.controls.preview)
        self.preview_state.preview_dialog = dialog
        dialog.finished.connect(self.dock_preview)
        self.controls.preview_button.setChecked(True)
        self.controls.preview.show()
        dialog.show()

    def dock_preview(self, *args):
        dialog = self.preview_state.preview_dialog
        if dialog is None:
            return
        self.preview_state.preview_dialog = None
        dialog.layout().removeWidget(self.controls.preview)
        self.controls.right_splitter.insertWidget(1, self.controls.preview)
        state = self.controls.layout_settings.value(self.controls.right_splitter.key)
        if state:
            self.controls.right_splitter.setSizes([int(v) for v in state])
        self.controls.preview.setVisible(self.controls.preview_button.isChecked())
        dialog.hide()
        dialog.deleteLater()

    def cancel_preview_jobs(self):
        self.controls.preview_timer.stop()
        if defined(self.services, 'open_preview'):
            self.services.open_preview.stop()
        task = self.tasks.jobs.get(self.preview_state.preview_id)
        if task:
            task.cancelled.set()
        self.preview_state.preview_id = None
        task = self.tasks.jobs.get(self.preview_state.highlight_id)
        if task:
            task.cancelled.set()
        self.preview_state.highlight_id = None
        task = self.tasks.jobs.get(self.photos_id)
        if task:
            task.cancelled.set()
        self.photos_id = None

    def clear_preview(self):
        self.cancel_preview_jobs()
        self.controls.preview.set_online(False)
        self.controls.preview.clear_details()
        self.controls.preview.show_message(self.controls.preview.empty_message())

    def toggle_preview(self, visible):
        self.controls.preview.setVisible(visible)
        if self.preview_state.preview_dialog:
            self.preview_state.preview_dialog.setVisible(visible)
        self.clear_preview()
        self.controls.dialog_parent.centralWidget().layout().activate()
        self.controls.dialog_parent.layout().activate()
        if visible:
            self.queue_preview()

    def queue_preview(self, *args):
        hit = self.selected()[0] if self.controls.preview_button.isChecked() else None
        if hit is None:
            self.clear_preview()
            return
        self.cancel_preview_jobs()
        self.prepare_preview(hit)
        self.controls.preview_timer.start()

    def prepare_preview(self, hit):
        preview = self.controls.preview
        preview.set_online(False)
        preview.info.select_hit(hit, hit.variant_text or optional(self.search_progress, 'keyword', ''), loading=True)
        preview.show_message(PreviewControlTexts.tr("Loading preview …"), state='loading')
        preview.configure_toolbar()

    def present_details(self, hit, path):
        from ..result_merging import photo_companions
        companions = photo_companions(self.controls.dialog_parent.model, hit)
        preview = self.controls.preview
        if preview.info.storage_hit == hit:
            preview.populate_metadata(hit, path, companions=companions)
        else:
            keyword = hit.variant_text or optional(self.search_progress, 'keyword', '')
            preview.show_details(hit, path, keyword, companions=companions)

    def refresh_photo_companions(self):
        from ..result_merging import photo_companions

        hit, _ = self.selected()
        info = self.controls.preview.info
        if hit is not None and getattr(info, 'storage_hit', None) == hit:
            info.update_photo_companions(photo_companions(self.controls.dialog_parent.model, hit))

    def start_preview(self):
        hit, path = self.selected()
        if not hit or not self.controls.preview_button.isChecked():
            return
        preview = self.controls.preview
        if preview.info.storage_hit != hit or preview.preview_state != 'loading':
            self.prepare_preview(hit)
        self.present_details(hit, path)
        preview.full_preview_button.setText(PreviewControlTexts.tr("Load full preview"))
        if path is None and (not hit.is_dir):
            size = file_size(hit.size)
            self.controls.preview.full_preview_button.setText(PreviewControlTexts.tr("Load preview (%1)").replace("%1", size))
        if self.preview_state.highlight_id is None:
            self.start_highlight(preview.info.snippet_offset)
        if hit.is_dir:
            self.controls.preview.show_message(PreviewControlTexts.tr("Folder selected. Press Enter or double-click to open."))
            return
        if not hit.readable:
            self.controls.preview.show_message(PreviewControlTexts.tr("You do not have permission to read the preview."))
            return
        service = self.runtime.service_for_hit(hit)
        self.load_photos_details(service, hit)
        if callable(getattr(type(service),'preview_progressive',None)):
            identifier=self.tasks.request_id+1;generation=self.search_progress.query_generation
            self.start_document_task('preview',hit,lambda event:service.preview_progressive(hit,event,lambda preview:self.office_text_ready.emit((service,generation,hit,identifier,preview))))
        else:
            self.start_document_task('preview', hit, lambda event: service.preview(hit, event))

    def load_photos_details(self, service, hit):
        from ...photos.api import photo_location

        if self.runtime.demo or not callable(getattr(type(service), 'photos_details', None)):
            return
        if photo_location(hit, service.config.username) is None:
            return
        previous = self.tasks.jobs.get(self.photos_id)
        if previous:
            previous.cancelled.set()
        self.tasks.request_id += 1
        self.photos_id = self.tasks.request_id
        def read(event):
            from ...errors import UserCancelled
            from ...photos.api import photo_notice

            try:
                details = service.photos_details(hit, event)
            except UserCancelled:
                raise
            except SearchError as error:
                return hit_identity(hit), hit.account_id, (), None, photo_notice(error)
            rows = details.rows() if details is not None else ()
            notice = ('' if rows else PreviewControlTexts.tr("Synology Photos has no additional information about this image.")
                      if details is not None else PreviewControlTexts.tr("This image is unavailable in Photos."))
            return hit_identity(hit), hit.account_id, rows, details.coordinates if details else None, notice

        task = Task(self.photos_id, 'photos_details', read)
        self.tasks.start_photos_task(task)

    def present_office_text(self,value):
        service,generation,hit,identifier,preview=value
        task=self.tasks.jobs.get(identifier)
        if self.tasks.closing or task is None or task.cancelled.is_set() or self.runtime.service_for_hit(hit) is not service or generation!=self.search_progress.query_generation or identifier!=self.preview_state.preview_id or self.selected()[0]!=hit:return
        from ..office_preview import defer
        defer(self.controls.preview,lambda:self.controls.preview.show_preview(preview,hit.name),
            lambda:not self.tasks.closing and self.runtime.service_for_hit(hit) is service and generation==self.search_progress.query_generation and identifier==self.preview_state.preview_id and identifier in self.tasks.jobs and not self.tasks.jobs[identifier].cancelled.is_set() and self.selected()[0]==hit)

    def start_document_task(self, kind, hit, operation):
        from ..office_preview import begin
        begin(self.controls.preview)
        self.tasks.request_id += 1
        identifier = self.tasks.request_id
        self.preview_state.preview_id, self.preview_state.preview_name = (identifier, hit.name)
        self.preview_state.preview_target = hit_identity(hit)
        from ..activity import row_key
        self.services.activity.record('preview_request', row_key=row_key(hit), source=hit.source, request=identifier, state=kind)
        self.controls.preview.set_state('loading')
        task = Task(identifier, kind, operation)
        task.signals.completed.connect(self.tasks.completed.emit)
        task.signals.failed.connect(self.tasks.failed.emit)
        task.signals.finished.connect(self.tasks.finished.emit)
        self.tasks.jobs[identifier] = task
        self.tasks.pool.start(task)

    def online_preview_controls(self, hit, *, busy=False, preparing=False):
        from ...preview.policy import preview_acquisition_limit
        reason = ''
        try:
            limit = preview_acquisition_limit(hit.name)
            if hit.size is not None and hit.size > limit:
                reason = PreviewControlTexts.tr("The file exceeds the technical preview limit.")
        except SearchError as error:
            reason = str(error)
        self.controls.preview.set_online(True, eligible=not reason, reason=reason, busy=busy, preparing=preparing)

    def start_full_preview(self):
        hit, _ = self.selected()
        if not self.runtime.demo:
            if hit and (not hit.is_dir) and hit.readable and (not self.tasks.closing):
                self.services.files.act(hit, 'preview')
            return
        if hit and (self.selected()[1] is None or not self.selected()[1].is_local or self.selected()[1].availability.value == 'cached') and (not hit.is_dir):
            self.services.files.act(hit, 'preview')
            return
        if not hit or self.tasks.closing or (not self.controls.preview.online) or (self.preview_state.preview_id is not None) or (not self.controls.preview.full_preview_button.isEnabled()):
            return
        service = self.runtime.service_for_hit(hit)
        self.online_preview_controls(hit, busy=True, preparing=True)
        self.start_document_task('preview_prepare', hit, lambda event: service.prepare_full_preview(hit, event))

    def request_full_preview_from_menu(self):
        hit, path = self.selected()
        if not self.runtime.demo:
            if hit and (not hit.is_dir) and hit.readable and (not self.tasks.closing):
                self.services.files.act(hit, 'preview')
            return
        if hit and (path is None or not path.is_local or path.availability.value == 'cached') and (not hit.is_dir):
            self.services.files.act(hit, 'preview')
            return
        from ...drive.paths import Availability
        if not hit or not hit.readable or hit.is_dir or (not path) or (path.availability != Availability.ONLINE):
            return
        self.controls.preview_button.setChecked(True)
        self.cancel_preview_jobs()
        self.prepare_preview(hit)
        self.present_details(hit, path)
        self.online_preview_controls(hit)
        self.start_full_preview()

    def confirm_full_preview(self, identifier, request):
        hit, _ = self.selected()
        generation = self.search_progress.query_generation
        if hit is None:
            return
        if self.tasks.closing or identifier != self.preview_state.preview_id or generation != self.search_progress.query_generation or (hit != self.selected()[0]):
            return
        self.preview_state.preview_id = None
        service = self.runtime.service_for_hit(hit)
        self.online_preview_controls(hit, busy=True)
        self.start_document_task('preview_full', hit, lambda event: service.preview_full(hit, request, event))

    def cancel_full_preview(self):
        task = self.tasks.jobs.get(self.preview_state.preview_id)
        if task:
            task.cancelled.set()
        self.preview_state.preview_id = None
        hit, _ = self.selected()
        if hit and self.controls.preview.online:
            self.controls.preview.show_message(PreviewControlTexts.tr("Preview canceled. Windows may continue downloading the file."))
            self.online_preview_controls(hit)

    def start_highlight(self, offset=0):
        hit, _ = self.selected()
        if not hit or not hit.readable or hit.is_dir or (not self.controls.preview_button.isChecked()):
            return
        if hit.source != 'universal' or not hit.doc_id or (not hit.nas_path):
            if 0 <= offset < len(hit.snippets):
                self.controls.preview.show_fragment({'text': hit.snippets[offset], 'total': len(hit.snippets)}, offset)
            return
        old = self.tasks.jobs.get(self.preview_state.highlight_id)
        if old:
            old.cancelled.set()
        self.tasks.request_id += 1
        identifier = self.tasks.request_id
        self.preview_state.highlight_id = identifier
        service = self.runtime.service_for_hit(hit)
        keyword = hit.variant_text or optional(self.search_progress, 'keyword', '')

        def highlight(event):
            from ...errors import ApiError
            try:
                return (service.highlight(hit, keyword, offset, event), offset)
            except ApiError as error:
                if error.code != 120:
                    raise
                return ({'exact_unavailable': True}, offset)
        task = Task(identifier, 'highlight', highlight)
        task.signals.completed.connect(self.tasks.completed.emit)
        task.signals.failed.connect(self.tasks.failed.emit)
        task.signals.finished.connect(self.tasks.finished.emit)
        self.tasks.jobs[identifier] = task
        self.tasks.pool.start(task)

    def trace_selection(self, *args):
        from ..activity import row_key
        hit, _ = self.selected()
        self.services.activity.record('selection', row_key=row_key(hit), source=hit.source if hit else '', count=len(self.selected_rows()), state='selected' if hit else 'empty')

    def selected(self,*args,**kwargs):
        return invoke(self.selected_requested,*args,**kwargs)

    def selected_rows(self,*args,**kwargs):
        return invoke(self.selected_rows_requested,*args,**kwargs)

    def completed(self, identifier, kind, value):
        if kind == 'photos_details':
            if identifier == self.photos_id:
                self.photos_id = None
                current, _ = self.selected()
                key, account, rows, coordinates, notice = value
                if current and hit_identity(current) == key and current.account_id == account:
                    from ..photo_map import embedded_map_available, show_on_map

                    owner = self.controls.dialog_parent
                    map_action = (lambda: show_on_map(owner, coordinates)) if coordinates and embedded_map_available() else None
                    self.controls.preview.info.show_photos_details(rows, coordinates=coordinates,
                                                                  show_on_map=map_action,
                                                                  map_provider=self.runtime.config.photos_map_provider,
                                                                  notice=notice)
            return True
        if kind == 'highlight':
            if identifier == self.preview_state.highlight_id:
                self.preview_state.highlight_id = None
                fragment, offset = value
                if fragment.get('exact_unavailable'):
                    self.controls.preview.disable_exact_highlights()
                else:
                    self.controls.preview.show_fragment(fragment, offset)
            return True
        if kind == 'preview_prepare':
            if identifier == self.preview_state.preview_id:
                self.confirm_full_preview(identifier, value)
            return True
        if kind in {'preview', 'preview_full'}:
            if identifier == self.preview_state.preview_id:
                self.preview_state.preview_id = None
                current, _ = self.selected()
                if current is None or hit_identity(current) != self.preview_state.preview_target:
                    self.services.activity.record('preview_discarded', request=identifier, state='stale_selection')
                    return True
                self.controls.preview.show_preview(value, self.preview_state.preview_name)
                self.controls.preview.set_online(False)
                if value.online:
                    self.online_preview_controls(current)
                    if not self.runtime.demo:
                        from ...transfers import duration_label
                        manager = getattr(self.runtime.service_for_hit(current), 'transfer_manager', None)
                        seconds = manager.estimate(value.transfer_route, value.size) if manager else None
                        label = PreviewControlTexts.tr("Load preview")
                        if value.size is not None:
                            size = file_size(value.size)
                            if seconds is None:
                                label = PreviewControlTexts.tr("Load preview (%1)").replace("%1", size)
                            else:
                                label = PreviewControlTexts.tr("Load preview (%1, %2)").replace(
                                    "%1", size).replace("%2", duration_label(seconds))
                        self.controls.preview.full_preview_button.setText(label)
                elif value.mapping_notice:
                    self.controls.preview.set_online(False, reason=value.mapping_notice, mapping_required=True)
            return True
        return False

    def failed(self, identifier, kind, text, expired):
        if kind == 'photos_details':
            if identifier == self.photos_id:
                self.photos_id = None
            return True
        if kind == 'highlight':
            if identifier == self.preview_state.highlight_id:
                self.preview_state.highlight_id = None
                self.controls.preview.info.set_nas_error(text)
            return True
        if kind in {'preview', 'preview_prepare', 'preview_full'}:
            if identifier == self.preview_state.preview_id:
                self.preview_state.preview_id = None
                self.controls.preview.show_message(text, state='error')
                if kind != 'preview':
                    hit, _ = self.selected()
                    if hit:
                        self.online_preview_controls(hit)
            return True
        return False
