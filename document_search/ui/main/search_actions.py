"""Search generations, paging, counts and task lifecycle orchestration."""
from ..theme import set_enabled
from ... import diagnostics
from PySide6.QtCore import QTimer, QObject
from dataclasses import dataclass
from typing import Any, Callable
from .search_context import SearchContext
from .state import optional
from .tools import LOG_FOLDER_PATH_ONLY



class SearchActionsTexts(QObject):
    pass


@dataclass
class SearchActionsControls:
    dialog_parent: Any
    model: Any
    status: Any

    @classmethod
    def from_controls(cls, controls):
        from dataclasses import fields
        return cls(**{field.name: getattr(controls, field.name) for field in fields(cls)})



@dataclass(frozen=True)
class SearchActionsActions:
    busy: Callable[..., object]
    clear_preview: Callable[..., object]
    connection_checked: Callable[..., object]
    observe_connection_error: Callable[..., object]
    resume_loading: Callable[..., object]
    session_expired: Callable[..., object]
    set_connection_status: Callable[..., object]
    show_offline: Callable[..., object]
    start: Callable[..., object]
    is_offline: Callable[..., object]


class SearchActions:
    def __init__(self, controls, context: SearchContext, actions: SearchActionsActions):
        self.controls = controls
        self.busy = actions.busy
        self.clear_preview = actions.clear_preview
        self.connection_checked = actions.connection_checked
        self.dialogs = context.dialogs
        self.observe_connection_error = actions.observe_connection_error
        self.resume_loading = actions.resume_loading
        self.runtime = context.runtime
        self.search_progress = context.search_progress
        self.services = context.services
        self.session_expired = actions.session_expired
        self.set_connection_status = actions.set_connection_status
        self.show_offline = actions.show_offline
        self.start = actions.start
        self.tasks = context.tasks
        self.is_offline = actions.is_offline


    def complete_action(self, identifier, kind, value):
        if kind in {'session_check','session_evidence'}:
            if kind=='session_check':self.set_connection_status('connected');self.connection_checked.emit()
            return
        if kind == 'open':
            self.services.open_preview.opened(identifier)
        if identifier != self.tasks.action_id:
            return
        self.tasks.action_id = None
        if kind != 'fetch':
            labels = {
                'session_check': SearchActionsTexts.tr("Current API session confirmed."),
                'session_evidence': SearchActionsTexts.tr("DSM version retrieved for automatic session monitoring."),
                'forget_device': SearchActionsTexts.tr("Local device trust and the saved password were removed. Revoke device trust in DSM as well if needed."),
                'login': SearchActionsTexts.tr("Signed in. You can start searching."),
                'logout': SearchActionsTexts.tr("Signed out; local session removed."),
                'open': SearchActionsTexts.tr("Windows open request sent."),
                'connection': SearchActionsTexts.tr("HTTPS connection and required API versions confirmed."),
                'shortcut': SearchActionsTexts.tr("Desktop shortcut created. Double-click it to start the app."),
                'logs': SearchActionsTexts.tr("Log folder opened."),
            }
            self.controls.status.setText(labels.get(kind, SearchActionsTexts.tr("Action completed.")))
            if kind == 'connection' and self.dialogs.settings_dialog:
                self.dialogs.settings_dialog.connection_status.setText(labels[kind])
            if kind in {'shortcut', 'logs'} and self.dialogs.settings_dialog:
                self.dialogs.settings_dialog.update_status.setText(labels[kind])
            if kind in {'login', 'session_check', 'connection'} and (not self.runtime.demo):
                self.connection_checked.emit()
            if kind in {'login', 'logout'}:
                self.set_connection_status('connected' if kind == 'login' else 'logged_out')
            if kind == 'session_check':self.set_connection_status('connected')
            if kind in {'login','connection'}:
                self.start('session_evidence', lambda event: self.runtime.service.restore_keepalive_evidence(self.runtime.settings_store.path, event))
            if kind == 'login':
                if self.services.storage.matches_dialog():
                    self.services.storage.refresh()
                result = self.runtime.service.sessions().last_auth_result or {}
                if result.get('device_requested') and (not (result.get('device_registered') or result.get('device_used'))):
                    self.controls.status.setText(SearchActionsTexts.tr("Signed in; DSM did not return device trust. Automatic sign-in remains off."))
            if kind == 'login' and self.search_progress.stalled_offset is not None:
                self.resume_loading()
            if kind == 'logout':
                self.search_progress.native_counts = None
                self.search_progress.count_id = None
                self.search_progress.count_state = 'not_requested'
                self.search_progress.count_error = ''
                self.search_progress.count_canceled = False
                self.search_progress.count_resume = None
                self.search_progress.end_state = 'not_observed'
                self.search_progress.empty_probe = None
                self.search_progress.last_results = None
                self.search_progress.stalled_offset = None
                self.search_progress.server_warning = False
                self.controls.model.clear()
                self.clear_preview()
        self.busy(self.tasks.action_id is not None)

    def fail_action(self, identifier, kind, text, expired):
        if kind in {'session_check','session_evidence'}:
            if expired:self.session_expired(kind)
            elif kind == 'session_check':
                from .connection import session_code
                code = session_code(self.runtime.service.sessions())
                self.set_connection_status('password_rejected' if code == 'password_rejected' else 'offline', detail=text)
            return
        if kind == 'open':
            self.controls.status.setText(text);self.controls.status.show()
            if identifier == self.tasks.action_id:
                self.tasks.action_id=None;self.busy(False)
            if expired:self.session_expired(kind)
            return
        if kind == 'fetch':
            if identifier != self.search_progress.fetch_id:
                return
            self.search_progress.fetch_id = None
            self.search_progress.fetched_variants.add(self.search_progress.variant_index)
            self.search_progress.loading = False
            self.search_progress.paused = True
            self.search_progress.stalled_offset = self.search_progress.fetch_offset
            self.search_progress.universal_error = text
            from ...search.result_memory import NAS_END_MINIMUM
            loaded = sum(hit.source == 'universal' for hit, _ in self.controls.model.rows)
            if not expired and loaded >= NAS_END_MINIMUM:
                # Abnahme L, Punkt 7 (Entwurf laden-speicher-0530 D): die Seite scheitert auch nach der
                # vorhandenen Wiederholung; ab 1.000 Treffern dieser Quelle hört das Laden auf, keine
                # weiteren Versuche, kein „Erneut versuchen“.
                self.search_progress.nas_end = loaded
                self.search_progress.stalled_offset = None
                self.search_progress.universal_error = ''
                self.search_progress.step_done = False
                diagnostics.event('search_end_nas', cache_count=loaded, offset=self.search_progress.fetch_offset)
        elif identifier != self.tasks.action_id:
            return
        else:
            self.tasks.action_id = None
        if kind == 'logs' and text == LOG_FOLDER_PATH_ONLY:
            text = SearchActionsTexts.tr("Open the log folder using the path shown.")
        if kind=='fetch':self.observe_connection_error(text)
        self.controls.status.setText(text)
        if kind == 'fetch' and '(code 1600)' in str(text).casefold():
            # Teil N4: vorübergehender Fehler der Universal Search (Wissenssammlung).
            self.controls.status.setText(SearchActionsTexts.tr("Universal Search reported error 1600. Loaded results are retained; “Retry” repeats the request from the same position."))
        if kind in {'office_probe', 'office_install'} and self.dialogs.settings_dialog:
            self.dialogs.settings_dialog.office_status.setText(text)
            set_enabled(self.dialogs.settings_dialog.office_install_button, True, SearchActionsTexts.tr("LibreOffice is being checked or set up."))
        if kind == 'connection' and self.dialogs.settings_dialog:
            self.dialogs.settings_dialog.connection_status.setText(text)
        if kind in {'shortcut', 'logs'} and self.dialogs.settings_dialog:
            self.dialogs.settings_dialog.update_status.setText(text)
        if kind == 'logout':
            self.search_progress.last_results = None
            self.search_progress.stalled_offset = None
            self.search_progress.server_warning = False
            self.controls.model.clear()
            self.clear_preview()
            self.controls.status.setText(SearchActionsTexts.tr("Local session removed; DSM sign-out could not be confirmed."))
        if expired:
            self.session_expired(kind)
        self.busy(self.tasks.action_id is not None)
        if self.is_offline():self.show_offline()

    def finished(self, identifier):
        task = self.tasks.jobs.pop(identifier, None)
        if task and task.kind == 'installer_download' and optional(self.dialogs, 'update_dialog', None):
            self.dialogs.update_dialog.refresh()
        self.services.open_preview.contexts.pop(identifier, None)
        if self.tasks.closing and (not self.tasks.jobs):
            QTimer.singleShot(0, self.controls.dialog_parent, self.controls.dialog_parent.close)
