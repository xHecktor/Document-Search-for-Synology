"""Warm the imports needed on the first search and preview after the window is usable."""
from importlib import import_module
from time import perf_counter

from PySide6.QtCore import QTimer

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


def schedule_initial_window_tasks(window):
    from ..network_location import QUIET_START_MS

    QTimer.singleShot(0, window, window.finish_initial_preview_layout)
    QTimer.singleShot(0, window, window.network_location.start)
    QTimer.singleShot(QUIET_START_MS, window, lambda: preload_search_modules(window._tasks))


def preload_search_modules(tasks):
    if tasks.closing:
        return

    def warm(cancelled):
        started = perf_counter()
        count = 0
        for name in SEARCH_PREVIEW_MODULES:
            if cancelled.is_set():
                return
            try:
                import_module(name)
                count += 1
            except Exception as error:
                diagnostics.failure('search_preload', error, name=name)
        diagnostics.event('search_preload', count=count, elapsed_ms=round((perf_counter() - started) * 1000, 2))

    tasks.request_id += 1
    task = Task(tasks.request_id, 'search_preload', warm)
    tasks.connect_task(task)
    tasks.pool.start(task, -1)
