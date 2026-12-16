"""Qt worker tasks with cancellation and safe error messages."""

import threading
from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from ..errors import SearchError, SessionExpired
from ..diagnostics import event, failure, REQUEST
from .. import external


class TaskEvents(QObject):
    """Announces every new task, e.g. to the Testlauf runner that records task errors.

    While ``unobserved`` is above zero (a text snapshot runs, see ``snapshot_isolation``), new tasks are
    marked ``observed = False`` and not announced: their errors belong to invented windows.
    """
    created = Signal(object)

    def __init__(self):
        super().__init__()
        self.unobserved = 0


TASK_EVENTS = TaskEvents()


class WorkerTexts(QObject):
    pass


class TaskSignals(QObject):
    progress = Signal(int, str, object)
    completed = Signal(int, str, object)
    failed = Signal(int, str, str, bool)
    exception_raised = Signal(int, str, object)
    finished = Signal(int)
    # The worker sends the error; ``failed`` carries its text, made in the thread of this object (the GUI).
    error = Signal(int, str, object, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.error.connect(self._fail)

    @Slot(int, str, object, bool)
    def _fail(self, identifier, kind, exc, expired):
        if isinstance(exc, SearchError):
            text = str(exc)
        else:
            text = WorkerTexts.tr("The action could not be completed. Check the settings and Windows access.")
        self.failed.emit(identifier, kind, text, expired)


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
        self.observed = not TASK_EVENTS.unobserved
        if self.observed:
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
                self.signals.error.emit(self.identifier, self.kind, exc, isinstance(exc, SessionExpired))
        except Exception as exc:
            if self.cancelled.is_set():return
            failure(self.kind, exc, request=self.identifier)
            self.signals.exception_raised.emit(self.identifier, self.kind, exc)
            if not self.cancelled.is_set():
                self.signals.error.emit(self.identifier, self.kind, exc, False)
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
