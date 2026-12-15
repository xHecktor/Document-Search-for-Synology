"""One cooperative diagnostic worker, independent of any concrete widgets.

Completion is delivered after QThread.finished, never while the worker still
uses its resources. Epochs reject queued progress/results after invalidation.
No terminate(), wait() or processEvents() is used in the GUI's cancellation path.
"""

from enum import Enum
import threading

from PySide6.QtCore import QObject, QThread, Signal, Slot
from ..errors import UserCancelled


class DiagnosticJobTexts(QObject):
    pass


# Keys of job errors; ``error_text`` makes the message in the GUI thread.
CANCELLED, NOT_RUNNABLE, INCOMPLETE, NOT_STARTED = "cancelled", "not_runnable", "incomplete", "not_started"


def error_text(key):
    """Displayed message of a job error key; other values pass unchanged."""
    texts = {
        CANCELLED: lambda: DiagnosticJobTexts.tr("Check cancelled. No sign-in or NAS change was triggered."),
        NOT_RUNNABLE: lambda: DiagnosticJobTexts.tr(
            "Check cannot run. Check the connection, the saved SID and local write permissions."),
        INCOMPLETE: lambda: DiagnosticJobTexts.tr("The check could not be completed."),
        NOT_STARTED: lambda: DiagnosticJobTexts.tr("The check job could not be started."),
    }
    return texts[key]() if key in texts else str(key)


class JobState(str, Enum):
    READY = "ready"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class _Worker(QThread):
    progress = Signal(int, int, int, str, str)

    def __init__(self, epoch, operation, cleanup, parent):
        super().__init__(parent)
        self.epoch, self.operation, self.cleanup = epoch, operation, cleanup
        self.cancelled = threading.Event()
        self.result, self.error = None, None

    def run(self):
        try:
            self.result = self.operation(
                self.cancelled,
                lambda value, total, key, status: self.progress.emit(self.epoch, value, total, key, status),
            )
        except UserCancelled:
            self.error = CANCELLED
        except Exception:
            self.error = NOT_RUNNABLE
        finally:
            try:
                if self.cleanup:
                    self.cleanup()
            except Exception:
                self.error = INCOMPLETE
            self.operation = self.cleanup = None


class DiagnosticJobs(QObject):
    progress = Signal(int, int, str, str)
    completed = Signal(object)
    # Error key; see ``error_text``.
    failed = Signal(str)
    state_changed = Signal(str)
    busy_changed = Signal(bool)
    settled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = JobState.READY
        self._worker = None
        self._epoch = 0
        self._finishing = False
        self._delivery_error = False

    @property
    def job(self):
        return self._worker

    @property
    def busy(self):
        return self._worker is not None or self._finishing

    def _state(self, value):
        self.state = value
        self.state_changed.emit(value.value)

    def start(self, operation, *, cleanup=None):
        if self.busy:
            return False
        self._epoch += 1
        worker = _Worker(self._epoch, operation, cleanup, self)
        self._worker = worker
        worker.progress.connect(self._progress)
        worker.finished.connect(self._finished)
        self._state(JobState.RUNNING)
        self.busy_changed.emit(True)
        try:
            worker.start()
        except Exception:
            self._finishing = True
            try:
                if cleanup:cleanup()
            finally:
                worker.operation = worker.cleanup = None
                self._worker = None
                worker.deleteLater()
                self._state(JobState.FAILED)
                self.failed.emit(NOT_STARTED)
                self._finishing = False
                self.busy_changed.emit(False)
                if not self.busy:self.settled.emit()
            return False
        return True

    @Slot(int, int, int, str, str)
    def _progress(self, epoch, value, total, key, status):
        if self._worker is not None and epoch == self._epoch and self.state == JobState.RUNNING:
            self.progress.emit(value, total, key, status)

    def cancel(self):
        if self._worker is not None:
            self._worker.cancelled.set()
            self._state(JobState.CANCELLING)

    def invalidate(self):
        """Old connection's messages must never change a new local proof/UI."""
        self._epoch += 1
        self.cancel()

    def reject_result(self):
        """The owning UI can reject a semantically incomplete result."""
        if self._finishing:
            self._delivery_error = True

    @Slot()
    def _finished(self):
        worker = self.sender()
        if worker is not self._worker:
            return
        self._finishing = True
        self._delivery_error = False
        current = worker.epoch == self._epoch
        cancelled = worker.cancelled.is_set()
        error, result = worker.error, worker.result
        self._worker = None
        try:
            if current:
                if error:
                    self.failed.emit(error)
                else:
                    self.completed.emit(result)
        finally:
            self._state(JobState.CANCELLED if cancelled or not current else JobState.FAILED if error or self._delivery_error else JobState.COMPLETED)
            worker.deleteLater()
            self._finishing = False
            self.busy_changed.emit(False)
            # A ready-state listener may already have started the next job.
            # Never deliver the previous job's settled notification into it.
            if not self.busy:self.settled.emit()
