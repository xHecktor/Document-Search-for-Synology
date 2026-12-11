"""Small read-only widget jobs on the existing application worker pool."""
import itertools
from PySide6.QtCore import QObject, QThreadPool, Slot
from shiboken6 import isValid
from .workers import Task

_ids = itertools.count(-1, -1)
_jobs = {}


class Reply(QObject):
    def __init__(self, widget, kind, callback, failed):
        super().__init__()
        self.widget, self.kind, self.callback, self.failed = widget, kind, callback, failed

    @Slot(int, str, object)
    def completed(self, identifier, kind, value):
        if isValid(self.widget): self.callback(value)

    @Slot(int, str, str, bool)
    def error(self, identifier, kind, text, expired):
        if isValid(self.widget):
            if self.failed: self.failed(text)
            else:
                from ..diagnostics import event
                event('ui_check_failed', kind=self.kind, state='error')

    @Slot(int)
    def finished(self, identifier):
        _jobs.pop(identifier, None)
        self.deleteLater()


def lane(widget, name):
    """Eigene Spur mit genau einem Thread: Aufträge laufen nacheinander (Runde S-b2: Prüfungen je Wort).

    Der Pool hängt am Fenster, damit das Beenden (``findChildren(QThreadPool)``) auf ihn wartet."""
    window = widget.window() if widget is not None and isValid(widget) else None
    key = f'lane-{name}'
    pool = window.findChild(QThreadPool, key) if window is not None else _lanes.get(key)
    if pool is None:
        pool = QThreadPool(window)
        pool.setObjectName(key)
        pool.setMaxThreadCount(1)
        if window is None:
            _lanes[key] = pool
    return pool


_lanes = {}


def submit(widget, kind, operation, callback, failed=None, *, pool=None):
    owner = widget
    while pool is None and owner is not None and not hasattr(owner, 'pool'): owner = owner.parentWidget()
    if pool is None:
        pool = owner.pool if owner is not None else QThreadPool.globalInstance()
    task = Task(next(_ids), kind, operation)
    reply = Reply(widget, kind, callback, failed)
    task.signals.completed.connect(reply.completed)
    task.signals.failed.connect(reply.error)
    task.signals.finished.connect(reply.finished)
    _jobs[task.identifier] = (task, reply)
    from .latency import track_widget_task
    track_widget_task(widget,task)
    pool.start(task)
    return task
