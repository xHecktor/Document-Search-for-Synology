"""Warm the imports needed on the first search and preview after the window is usable."""
from importlib import import_module
import sys
from time import perf_counter

from PySide6.QtCore import QObject, QTimer, Slot

from ... import diagnostics
from ..workers import Task


SEARCH_PREVIEW_MODULES = (
    'document_search.photos.search',
    'document_search.ui.main.search_name_spellings',
    'document_search.search.interpretation',
    'document_search.search.operator_status',
    'document_search.search.count_presentation',
    'document_search.preview.policy',
    'document_search.ui.office_preview',
    'document_search.ui.workspace_window',
)
# In the order the windows need them, so that a window opened meanwhile never meets a half imported module.
AUDIT_MODULES = tuple('document_search.' + name for name in (
    'ui.pdf_audit_dialog', 'ui.pdf_audit_state', 'ocr.recycle', 'ui.pdf_audit_build', 'ui.pdf_audit_run_results',
    'ui.pdf_audit_preview', 'ui.pdf_audit_pages', 'ocr.engines', 'ui.ocr_languages', 'ocr.options',
    'ui.pdf_audit_filters', 'ui.ocr_placement', 'ui.replacement_policy', 'ui.pdf_audit_exchange', 'ocr.abbyy_tasks',
    'ui.abbyy_task_form', 'ui.pdf_audit_ocr', 'ui.ocr_recovery', 'ui.pdf_audit_scan', 'ui.pdf_audit_results',
    'ui.splitter_metrics', 'ui.font_steps',
))
SETTINGS_MODULES = tuple('document_search.' + name for name in (
    'ui.dialogs', 'ui.settings_pages', 'ui.settings_session', 'drive.browser_profiles', 'config.nas_devices',
    'ui.settings_nas', 'auth.credential_metadata', 'ui.credential_panel', 'ui.settings_accounts',
    'drive.account_bindings', 'drive.smb_owner', 'ui.settings_search', 'ocr.capacity', 'ui.settings_dictionaries',
    'photos.inventory', 'ui.settings_processing', 'ocr.timing', 'ui.processing_tasks', 'ocr.abbyy_values',
    'ocr.abbyy_usage', 'ui.component_table', 'ui.abbyy_task_panel', 'search.hunspell', 'ui.settings_programs',
    'ui.settings_diagnosis', 'ui.splitter_metrics',
))


class PreloadReply(QObject):
    """Lives in the interface thread, so ``ready`` is called there."""

    def __init__(self, tasks, ready):
        super().__init__(tasks)
        self.tasks, self.ready = tasks, ready

    @Slot(int)
    def finished(self, _identifier):
        self.deleteLater()
        if not self.tasks.closing:
            self.ready()


def schedule_initial_window_tasks(window):
    from ..network_location import QUIET_START_MS

    QTimer.singleShot(0, window, window.finish_initial_preview_layout)
    QTimer.singleShot(0, window, window.network_location.start)
    QTimer.singleShot(QUIET_START_MS, window, lambda: preload_search_modules(window._tasks))
    QTimer.singleShot(2 * QUIET_START_MS, window,
                      lambda: preload_settings(window._tasks))


def preload_search_modules(tasks):
    preload_modules(tasks, 'search_preload', SEARCH_PREVIEW_MODULES)


def settings_modules_missing():
    return any(name not in sys.modules for name in SETTINGS_MODULES)


def preload_settings(tasks, ready=None):
    preload_modules(tasks, 'settings_preload', SETTINGS_MODULES, ready, then=load_spelling_library)


def load_spelling_library():
    """"Programs and updates" shows its state; the first loading reads several files."""
    from ...search.hunspell import library
    library()


def warm_fonts():
    from ..font_steps import warm_font_files
    warm_font_files()


def preload_modules(tasks, kind, names, ready=None, *, then=None):
    """Import on a worker: reading modules from the drive must not stop the interface.

    ``ready`` runs in the interface thread, also after a failed import; the window then reports the error itself."""
    if tasks.closing:
        return

    def warm(cancelled):
        started = perf_counter()
        count = 0
        for name in names:
            if cancelled.is_set():
                return
            try:
                import_module(name)
                count += 1
            except Exception as error:
                diagnostics.failure(kind, error, name=name)
        if then is not None and not cancelled.is_set():
            try:
                then()
            except Exception as error:
                diagnostics.failure(kind, error)
        diagnostics.event(kind, count=count, elapsed_ms=round((perf_counter() - started) * 1000, 2))

    tasks.request_id += 1
    task = Task(tasks.request_id, kind, warm)
    if ready is not None:
        reply = PreloadReply(tasks, ready)
        task.signals.finished.connect(reply.finished)
    tasks.connect_task(task)
    tasks.pool.start(task, -1)
