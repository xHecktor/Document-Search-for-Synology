"""Shared task identifiers and events, with no UI or domain controller access."""
from PySide6.QtCore import QObject, QThreadPool, Signal


class TaskBus(QObject):
    completed=Signal(int,str,object)
    failed=Signal(int,str,str,bool)
    finished=Signal(int)

    def __init__(self,pool):
        super().__init__()
        self.pool=pool;self.jobs={};self.request_id=0
        self.action_id=None;self.closing=False
        self.photos_pool = QThreadPool(self)
        self.photos_pool.setMaxThreadCount(2)

    def connect_task(self,task):
        task.signals.completed.connect(self.completed.emit)
        task.signals.failed.connect(self.failed.emit)
        task.signals.finished.connect(self.finished.emit)
        self.jobs[task.identifier]=task

    def start_photos_task(self, task):
        self.connect_task(task)
        self.photos_pool.start(task)
