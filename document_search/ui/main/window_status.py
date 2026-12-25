"""States of the main window: buttons while busy, operators of this NAS and window layout."""


from ..theme import set_enabled


from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject


class WindowStatusTexts(QObject):
    pass


@dataclass
class WindowStatusControls:
    cancel_button: Any
    connection: Any
    connection_button: Any
    dialog_parent: Any
    filter_scroll: Any
    filters: Any
    login_button: Any
    logout_button: Any
    mode: Any
    search_button: Any
    search_input: Any
    settings_button: Any
    splitter: Any
    start_panel: Any
    startup_updates: Any
    tool_updates: Any
    update_load_controls: Any
    update_slow_query_notice: Any


class WindowStatus:
    def __init__(self, controls, progress, runtime, tasks, tool_state, dialogs):
        self.dialogs = dialogs
        self.controls = controls
        self.progress = progress
        self.runtime = runtime
        self.tasks = tasks
        self.tool_state = tool_state

    def refresh_connection_settings(self):
        dialog = getattr(self.dialogs, 'settings_dialog', None)
        if dialog is not None and 'connection' in dialog._built_pages:
            from ..settings_structure import refresh_connection
            refresh_connection(dialog)

    def load_operator_status(self):
        """Markings use this NAS's own check result when one is stored."""
        from ...search import operator_status
        entry = None
        if self.runtime.config.dsm_url:
            entry = operator_status.load_local(self.runtime.settings_store.path.with_name('operator-status.json'), operator_status.nas_key(self.runtime.config.dsm_url))
        operator_status.activate(entry)

    def poll_session(self):
        pending = any(task.kind in {'session_check', 'login', 'logout'} for task in self.tasks.jobs.values())
        self.controls.connection.poll_session(jobs_active=bool(self.tasks.jobs),
                                              prefetch_pending=self.progress.prefetch_pending,
                                              loading=self.progress.loading, closing=self.tasks.closing,
                                              session_check_pending=pending)

    def refresh_update_banner(self):
        self.controls.startup_updates.present(self.controls.tool_updates.states, self.tool_state.available_version if self.tool_state.update_state == 'available' else '', enabled=self.runtime.config.check_updates_on_start, complete=not self.controls.tool_updates.busy and self.tool_state.update_id is None)

    def busy(self, value):
        for widget in (self.controls.search_button, self.controls.search_input, self.controls.mode, self.controls.login_button, self.controls.logout_button, self.controls.settings_button, self.controls.connection_button):
            set_enabled(widget, not value)
        if not value:
            self.controls.update_slow_query_notice()
        set_enabled(self.controls.cancel_button, value or self.progress.loading or self.progress.prefetch_pending, WindowStatusTexts.tr("No cancellable job is running."))
        self.controls.update_load_controls()

    def fit_filter_pane(self):
        if not hasattr(self.controls, 'splitter'):
            return
        pane = self.controls.splitter.widget(0)
        pane.setMinimumWidth(min(470, max(220, self.controls.filters.minimumSizeHint().width() + self.controls.filter_scroll.verticalScrollBar().sizeHint().width())))

    def place_start_panel(self):
        self.controls.start_panel.updateGeometry()
