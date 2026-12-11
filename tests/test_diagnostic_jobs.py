"""Widget-independent lifecycle tests using real cooperative Qt threads."""

import threading
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QThread
from PySide6.QtTest import QTest, QSignalSpy
from PySide6.QtWidgets import QApplication
from document_search.ui.diagnostic_jobs import DiagnosticJobs, JobState


class DiagnosticJobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.jobs = DiagnosticJobs()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.jobs.cancel()
        self.wait(lambda: not self.jobs.busy)
        self.jobs.deleteLater()
        self.app.processEvents()

    def wait(self, predicate):
        until = time.monotonic()+5
        while not predicate() and time.monotonic() < until:
            QTest.qWait(5)
        self.assertTrue(predicate())

    def test_one_worker_progress_main_thread_and_actual_end_before_new_start(self):
        entered = threading.Event()
        threads, results = [], []
        self.jobs.progress.connect(lambda *args: threads.append(QThread.currentThread()))
        def run(cancelled, progress):
            progress(1, 2, "catalog", "observed")
            entered.set()
            cancelled.wait(2)
            return {"partial": cancelled.is_set()}
        self.jobs.completed.connect(lambda result: results.append((result,self.jobs.start(run))))
        self.assertTrue(self.jobs.start(run))
        self.assertFalse(self.jobs.start(run))
        self.wait(lambda: entered.is_set() and threads)
        self.assertIs(threads[0],self.app.thread())
        tick = []
        self.jobs.cancel()
        self.assertTrue(self.jobs.job.cancelled.is_set())
        self.assertEqual(self.jobs.state,JobState.CANCELLING)
        self.wait(lambda: not self.jobs.busy)
        self.assertEqual(results,[({"partial":True},False)])
        self.assertEqual(self.jobs.state,JobState.CANCELLED)
        self.assertTrue(self.jobs.start(lambda c,p: {"new":True}))
        self.wait(lambda: not self.jobs.busy)

    def test_invalidation_ignores_late_results_progress_and_old_epoch(self):
        entered = threading.Event()
        delivered = QSignalSpy(self.jobs.completed)
        progress = QSignalSpy(self.jobs.progress)
        def run(cancelled, notify):
            entered.set()
            cancelled.wait(2)
            notify(1,1,"old","passed")
            return {"old":True}
        self.jobs.start(run)
        self.wait(entered.is_set)
        old_epoch = self.jobs._epoch
        self.jobs.invalidate()
        self.wait(lambda: not self.jobs.busy)
        self.assertEqual(delivered.count(),0)
        self.assertEqual(progress.count(),0)
        self.jobs.start(lambda c,p: {"new":True})
        self.jobs._progress(old_epoch,1,1,"stale","passed")
        self.wait(lambda: not self.jobs.busy)
        self.assertEqual(delivered.count(),1)
        self.assertEqual(progress.count(),0)

    def test_exception_is_private_cleanup_always_runs_and_next_job_is_possible(self):
        cleanup = []
        failures = QSignalSpy(self.jobs.failed)
        def run(cancelled, progress):
            raise RuntimeError("private-password-and-path")
        self.jobs.start(run,cleanup=lambda: cleanup.append(True))
        self.wait(lambda: not self.jobs.busy)
        self.assertEqual(cleanup,[True])
        self.assertEqual(self.jobs.state,JobState.FAILED)
        self.assertEqual(failures.count(),1)
        self.assertNotIn("private",failures.at(0)[0])
        self.assertTrue(self.jobs.start(lambda c,p: {}))
        self.wait(lambda: not self.jobs.busy)

    def test_failed_thread_start_releases_measurement_guard_and_allows_retry(self):
        cleanup=[]
        with patch("document_search.ui.diagnostic_jobs._Worker.start",side_effect=RuntimeError("private")):
            self.assertFalse(self.jobs.start(lambda c,p:{},cleanup=lambda:cleanup.append(True)))
        self.assertEqual(cleanup,[True])
        self.assertFalse(self.jobs.busy)
        self.assertEqual(self.jobs.state,JobState.FAILED)
        self.assertTrue(self.jobs.start(lambda c,p:{}))
        self.wait(lambda:not self.jobs.busy)

    def test_terminal_state_cannot_reenter_and_old_settled_cannot_change_new_job(self):
        attempts=[];started=[];settled=QSignalSpy(self.jobs.settled)
        release=threading.Event()
        def state(value):
            if value=="completed":attempts.append(self.jobs.start(lambda c,p:{}))
        def ready(busy):
            if not busy and not started:
                started.append(self.jobs.start(lambda c,p:release.wait(2)))
        self.jobs.state_changed.connect(state)
        self.jobs.busy_changed.connect(ready)
        self.jobs.start(lambda c,p:{})
        self.wait(lambda:bool(started))
        self.assertEqual(attempts,[False])
        self.assertEqual(started,[True])
        self.assertEqual(self.jobs.state,JobState.RUNNING)
        self.assertEqual(settled.count(),0)
        release.set();self.wait(lambda:not self.jobs.busy)
        self.assertEqual(settled.count(),1)
