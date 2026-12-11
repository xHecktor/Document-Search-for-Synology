"""Qt worker tasks with cancellation and safe error messages."""

import threading
from PySide6.QtCore import QObject, QRunnable, Signal

from ..errors import SearchError, SessionExpired
from ..diagnostics import event, failure, REQUEST
from .. import external


class TaskEvents(QObject):
    created = Signal(object)


TASK_EVENTS = TaskEvents()


class TaskSignals(QObject):
    progress = Signal(int, str, object)
    completed = Signal(int, str, object)
    failed = Signal(int, str, str, bool)
    exception_raised = Signal(int, str, object)
    finished = Signal(int)


class Task(QRunnable):
    def __init__(self, identifier, kind, operation):
        super().__init__()
        self.setAutoDelete(False)
        self.identifier, self.kind, self.operation = identifier, kind, operation
        self.cancelled = threading.Event()
        self.finished_event = threading.Event()
        self.signals = TaskSignals()
        self.external_permission = external.capture_permission()
        from .latency import track_task
        track_task(self)
        TASK_EVENTS.created.emit(self)

    def run(self):
        context = REQUEST.set(self.identifier)
        opening_context = external.permission.set(self.external_permission)
        if self.kind!='storage_metadata_refresh':event("task_start", kind=self.kind, request=self.identifier)
        try:
            if self.cancelled.is_set():
                return
            output = self.operation(self.cancelled)
            if not self.cancelled.is_set():
                self.signals.completed.emit(self.identifier, self.kind, output)
        except SearchError as exc:
            if self.cancelled.is_set():return
            failure(self.kind, exc, request=self.identifier)
            self.signals.exception_raised.emit(self.identifier, self.kind, exc)
            if not self.cancelled.is_set():
                self.signals.failed.emit(self.identifier, self.kind, str(exc), isinstance(exc, SessionExpired))
        except Exception as exc:
            if self.cancelled.is_set():return
            failure(self.kind, exc, request=self.identifier)
            self.signals.exception_raised.emit(self.identifier, self.kind, exc)
            if not self.cancelled.is_set():
                self.signals.failed.emit(self.identifier, self.kind, "Die Aktion konnte nicht abgeschlossen werden. Einstellungen und Windows-Zugriff prüfen.", False)
        finally:
            if self.kind!='storage_metadata_refresh':event("task_finish", kind=self.kind, request=self.identifier, cancelled=self.cancelled.is_set())
            REQUEST.reset(context)
            external.permission.reset(opening_context)
            self.operation = None  # Release any login closure and its temporary credentials.
            self.finished_event.set()
            self.signals.finished.emit(self.identifier)


_retiring_threads={}


def retire_thread(thread):
    """Keep the Python QThread wrapper alive through its deferred C++ deletion."""
    key=id(thread)
    _retiring_threads[key]=thread
    def forget():
        # Only the immutable key is captured; never hash or query a wrapper
        # while Qt is destroying its native object.
        _retiring_threads.pop(key,None)
    thread.destroyed.connect(forget)
    thread.deleteLater()
