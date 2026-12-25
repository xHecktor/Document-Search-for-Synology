"""Close the main window: stop requests, save the state and wait for running work."""


from PySide6.QtWidgets import QDialog


from dataclasses import dataclass
from typing import Any

@dataclass
class ShutdownControls:
    connection: Any
    dialog_parent: Any
    dock_preview: Any
    filter_timer: Any
    findChildren: Any
    keepalive_timer: Any
    layout_settings: Any
    model: Any
    preview: Any
    preview_button: Any
    preview_timer: Any
    result_columns: Any
    right_splitter: Any
    saveGeometry: Any
    splitter: Any
    table: Any


class Shutdown:
    def __init__(self, controls, preview_state, services, tasks, dialogs):
        self.controls = controls
        self.preview_state = preview_state
        self.services = services
        self.dialogs = dialogs
        self.tasks = tasks

    def save_close_settings(self):
        self.controls.layout_settings.setValue('preview_visible', self.controls.preview_button.isChecked())
        if self.preview_state.preview_dialog:
            self.controls.dock_preview()
        self.controls.layout_settings.setValue('geometry', self.controls.saveGeometry())
        self.controls.result_columns.save()
        self.controls.layout_settings.setValue('columns', self.controls.table.horizontalHeader().saveState())
        self.controls.layout_settings.setValue('visible_columns', [i for i in range(self.controls.model.columnCount()) if not self.controls.table.isColumnHidden(i)])
        self.controls.layout_settings.setValue('preview_position', self.preview_state.preview_position)
        self.controls.layout_settings.setValue('zoom', self.controls.preview.zoom.currentData())
        self.controls.layout_settings.setValue('zoom_' + self.preview_state.preview_position, self.controls.preview.zoom.currentData())
        self.controls.layout_settings.setValue('zoom_percent', self.controls.preview.zoom_percent.value())
        self.controls.layout_settings.setValue('zoom_percent_' + self.preview_state.preview_position, self.controls.preview.zoom_percent.value())
        self.controls.layout_settings.setValue('details_visible', self.controls.preview.details_button.isChecked())
        self.controls.splitter.save()
        self.controls.right_splitter.save()
        self.controls.preview.splitter.save()
        self.controls.layout_settings.sync()

    def cancel_close_tasks(self):
        photo_map = getattr(getattr(self.services, 'tiles', None), 'photo_map', None)
        if photo_map is not None:
            photo_map.shutdown()
            if photo_map.detached is not None:
                photo_map.detached.close()
        self.controls.keepalive_timer.stop()
        cached=getattr(self.dialogs,'cached_settings_dialog',None)
        if cached is not None:cached.cancel_preparation()
        for task in self.tasks.jobs.values():
            task.cancelled.set()
        trial = getattr(self.dialogs, 'session_trial_run', None)
        if trial:
            trial.jobs.cancel()
        nas_check = getattr(self.dialogs, 'nas_check_dialog', None)
        if nas_check:
            nas_check.cancel()
        cached_audit = self.dialogs.cached_pdf_audit_dialog
        if cached_audit is not None:cached_audit.cancel_preparation()
        audit = getattr(self.dialogs, 'pdf_audit_dialog', None)
        if audit:
            audit.pause()
            audit.exchange.stop_polling()
        runner = getattr(self.dialogs, 'setup_programs', None)
        if runner and runner.running:
            runner.stop()
        self.services.transfers.close()
        self.services.tool_updates.close()
        self.services.tiles.stop()
        self.services.storage_refresh.timer.stop()
        self.services.activity.stop()
        self.controls.connection.input.stop()
        self.services.result_tooltips.stop()
        self.services.batch.cancel()
        self.services.open_preview.stop()
        self.controls.preview_timer.stop()
        self.controls.filter_timer.stop()
        self.controls.preview.clear_document()
        for dialog in self.controls.findChildren(QDialog):
            if dialog.isVisible():
                dialog.close()
