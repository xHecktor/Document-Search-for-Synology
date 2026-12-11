"""Expected cancellation stays out of diagnostics and acceptance failures."""
import threading
import unittest
from unittest.mock import Mock,patch
from PySide6.QtWidgets import QApplication
from document_search.errors import UserCancelled,ConfigurationError
from document_search.ui.workers import Task


class Cancellation0402(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def run_task(self,operation,*,cancel_first=False):
        task=Task(123,'mapping_wizard',operation);signals={}
        for name in ('completed','failed','exception_raised','finished'):
            signals[name]=Mock();getattr(task.signals,name).connect(signals[name])
        if cancel_first:task.cancelled.set()
        with patch('document_search.ui.workers.failure') as failure,patch('document_search.ui.workers.event') as event:
            task.run()
        return task,signals,failure,event
    def test_expected_cancellation_is_quiet_and_always_finishes(self):
        def cancel(event):event.set();raise UserCancelled()
        task,signals,failure,event=self.run_task(cancel)
        failure.assert_not_called()
        for name in ('completed','failed','exception_raised'):signals[name].assert_not_called()
        signals['finished'].assert_called_once_with(123)
        self.assertTrue(task.cancelled.is_set());self.assertIsNone(task.operation)
        self.assertTrue(event.call_args.kwargs['cancelled'])
    def test_transfer_cancellation_keeps_feedback_when_worker_not_cancelled(self):
        from document_search.transfers import TransferCancelled
        def cancel(event):raise TransferCancelled()
        task,signals,failure,_=self.run_task(cancel)
        self.assertFalse(task.cancelled.is_set());failure.assert_called_once()
        self.assertIn('Dateiübertragung abgebrochen',signals['failed'].call_args.args[2])
    def test_late_failure_after_dialog_cancellation_is_quiet(self):
        for error in (ConfigurationError('synthetic'),OSError(5,'synthetic')):
            def cancel(event):event.set();raise error
            task,signals,failure,_=self.run_task(cancel)
            failure.assert_not_called();signals['exception_raised'].assert_not_called();signals['failed'].assert_not_called();signals['finished'].assert_called_once()
    def test_real_failure_remains_visible(self):
        def fail(event):raise ConfigurationError('synthetic')
        _,signals,failure,_=self.run_task(fail)
        failure.assert_called_once();signals['exception_raised'].assert_called_once();signals['failed'].assert_called_once()
    def test_cancelled_queue_never_runs_operation(self):
        operation=Mock();_,signals,failure,_=self.run_task(operation,cancel_first=True)
        operation.assert_not_called();failure.assert_not_called();signals['finished'].assert_called_once()
