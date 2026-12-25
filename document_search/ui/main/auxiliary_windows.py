"""Windows opened from the main window: similar terms, NAS check and setup; Office preview warm-up."""


from ... import diagnostics


from dataclasses import dataclass
from typing import Any

@dataclass
class AuxiliaryWindowsControls:
    entry_open_setup_assistant: Any
    entry_edit_settings: Any
    dialog_parent: Any
    expand_check: Any
    model: Any
    prepare_query: Any
    search_input: Any
    start_search: Any


class AuxiliaryWindows:
    def __init__(self, controls, dialogs, runtime, tasks):
        self.controls = controls
        self.dialogs = dialogs
        self.runtime = runtime
        self.tasks = tasks

    def warm_office_results(self, parent, first, last):
        if self.runtime.office_warm_requested or self.tasks.closing or self.runtime.demo:
            return
        from ...preview.reader import OFFICE_TYPES
        from pathlib import Path
        if not any((('.' + hit.extension.lower().lstrip('.') if hit.extension else Path(hit.name).suffix.lower()) in OFFICE_TYPES for hit, _ in self.controls.model.rows[first:last + 1])):
            return
        self.runtime.office_warm_requested = True
        executable = self.runtime.config.office_executable

        def operation(cancelled):
            import time
            from ...preview.office import find_office
            from ...preview.office_service import SERVICE
            from ...data_paths import data_root
            started = time.perf_counter()
            program = find_office(executable)
            if program is None:
                return False
            root = data_root()
            root.mkdir(parents=True, exist_ok=True)
            result = SERVICE.warm(program, root, cancelled)
            diagnostics.event('office_service_start', outcome='ready' if result else 'unavailable', elapsed_ms=round((time.perf_counter() - started) * 1000, 2))
            return result
        from ..workers import Task
        self.tasks.request_id += 1
        task = Task(self.tasks.request_id, 'office_warm', operation)
        self.tasks.connect_task(task)
        self.tasks.pool.start(task)

    def manage_related_terms(self, parent=None):
        from time import perf_counter
        from ..latency import OpenMeasurement
        from ..terms_dialog import TermsDialog
        started = perf_counter()
        owner = parent or self.controls.dialog_parent
        dialog = getattr(owner, '_terms_dialog', None)
        if dialog is None:
            flow = getattr(self.controls.dialog_parent, 'search_flow_part', None)
            dialog = TermsDialog(self.runtime.related, self.runtime.dictionary, owner,
                                 request_words=flow.related.request_vocabulary if flow is not None else None)
            if flow is not None:
                flow.dictionary_changed.connect(dialog.refresh)
            # "Manage dictionaries …" opens Settings › Search.
            dialog.manage_dictionaries.connect(lambda: self.controls.entry_edit_settings(page='search'))
            dialog.search_requested.connect(lambda word: (self.controls.search_input.setText(word), self.controls.expand_check.setChecked(True), self.controls.start_search()))
            owner._terms_dialog = dialog
        dialog.setModal(False)
        OpenMeasurement(dialog, 'related_terms', started)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def open_nas_check(self):
        from ..nas_check_dialog import NasCheckDialog
        dialog = getattr(self.dialogs, 'nas_check_dialog', None)
        if dialog is None:
            dialog = NasCheckDialog(self.runtime.service, self.runtime.settings_store.path, self.runtime.config, self.controls.dialog_parent, keyword=self.controls.search_input.text())
            dialog.status_updated.connect(lambda entry: self.controls.prepare_query())
            dialog.finished.connect(lambda result: setattr(self.dialogs, 'nas_check_dialog', None))
            self.dialogs.nas_check_dialog = dialog
        dialog.show()
        dialog.raise_()

    def open_setup_assistant(self, selected=(), *, step=0, inspect_only=False):
        from ..setup_assistant import SetupAssistant
        from shiboken6 import isValid

        if not step and not selected and not inspect_only and self.setup_complete():
            return self.open_setup_overview()
        dialog = getattr(self.dialogs, 'setup_assistant', None)
        if dialog is not None and isValid(dialog) and not dialog.closed and not inspect_only:
            if selected:
                for key, box in dialog.boxes.items():
                    box.setChecked(key in selected)
            if step and dialog.pending is None:
                dialog.go_to(step if self.connection_configured() else 0, force=True)
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
            return dialog
        dialog = SetupAssistant(self.controls.dialog_parent, selected, step=step, inspect_only=inspect_only)
        if not inspect_only:
            self.dialogs.setup_assistant = dialog
        dialog.show()
        dialog.raise_()
        return dialog

    def connection_configured(self):
        return bool(self.runtime.config.dsm_url and self.runtime.config.username)

    def setup_complete(self):
        """Finished in the assistant, or signed in without it."""
        owner = self.controls.dialog_parent
        return self.connection_configured() and (
            owner.layout_settings.value('setup/completed', False, type=bool)
            or owner.last_connection_check is not None and owner.connection.presentation.state == 'connected')

    def open_setup_overview(self):
        from ..setup_overview import SetupOverview
        from shiboken6 import isValid

        overview = getattr(self.dialogs, 'setup_overview', None)
        if overview is None or not isValid(overview) or overview.closed:
            overview = SetupOverview(self.controls.dialog_parent)
            self.dialogs.setup_overview = overview
        overview.show()
        overview.raise_()
        overview.activateWindow()
        return overview

    def open_setup_extras(self, selected=()):
        return self.controls.entry_open_setup_assistant(selected, step=3)
