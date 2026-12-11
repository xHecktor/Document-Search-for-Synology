"""Observe metadata after an explicit shell open; never request hydration here."""

import time
from PySide6.QtCore import QObject, QTimer
from .workers import Task


class OpenPreviewRefresh(QObject):
    def __init__(self, window, clock=time.monotonic):
        super().__init__(window)
        self.window, self.clock = window, clock
        self.contexts = {}
        self.hit = None
        self.pending = None
        self.deadline = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.poll)

    def remember(self, identifier, hit):
        self.stop()
        self.contexts[identifier] = hit

    def opened(self, identifier):
        hit = self.contexts.pop(identifier, None)
        if hit is None or not self.current(hit):
            return
        self.hit = hit
        self.deadline = self.clock() + 120
        self.poll()

    def current(self, hit):
        window = self.window
        return (not window.closing and window.selected()[0] == hit)

    def stop(self):
        self.timer.stop()
        self.contexts.clear()
        if self.pending is not None:
            task = self.window.jobs.get(self.pending)
            if task:
                task.cancelled.set()
        self.pending = None
        self.hit = None

    def poll(self):
        if (self.hit is None or not self.current(self.hit)
                or self.clock() >= self.deadline):
            self.stop()
            return
        if self.pending is not None:
            return
        window = self.window
        hit = self.hit
        runtime = getattr(window, '_runtime', None)
        service = runtime.service_for_hit(hit) if runtime is not None else window.service
        window.request_id += 1
        self.pending = window.request_id
        def inspect(event):
            invalidate=getattr(service.resolver,'invalidate_metadata',None)
            if callable(invalidate):invalidate()
            return service.resolver.resolve(hit.share_path)
        task = Task(self.pending, 'open_preview_status', inspect)
        task.signals.completed.connect(self.completed)
        task.signals.failed.connect(self.failed)
        task.signals.finished.connect(window.finished)
        window.jobs[self.pending] = task
        window.pool.start(task)

    def completed(self, identifier, kind, path):
        if identifier != self.pending:
            return
        self.pending = None
        if self.hit is None or not self.current(self.hit):
            self.stop()
            return
        if path is not None and path.content_available:
            window, hit = self.window, self.hit
            self.stop()
            # Resolve by hit identity; a status sort may have moved the row
            # since the shell open started.
            window.files.update_path(hit, path, keep_visible=True)
            # Clear any older online preview before starting the normal reader.
            if window.preview_button.isChecked():
                window.clear_preview()
                window.start_preview()
        else:
            self.timer.start()

    def failed(self, identifier, kind, text, expired):
        if identifier == self.pending:
            self.stop()
