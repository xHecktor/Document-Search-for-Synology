"""Completion is connected before a fast metadata worker can finish."""
import unittest
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication,QWidget
from document_search.ui.storage_refresh import StorageRefresh

class RefreshLifetimeTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_completion_before_return_does_not_leave_a_stale_task(self):
  window=QWidget();window.demo=True;self.addCleanup(window.close);calls=[]
  def action(kind,operation,ready,*,finished):
   calls.append(kind);finished();return object()
  window.drive=SimpleNamespace(action=action);refresh=StorageRefresh(window)
  for _ in range(2):refresh.start(lambda event:[],lambda value:None);self.assertIsNone(refresh.task)
  self.assertEqual(calls,['storage_metadata_refresh']*2)
 def test_running_task_is_retained_until_its_own_completion(self):
  window=QWidget();window.demo=True;self.addCleanup(window.close);callbacks=[];task=object()
  def action(kind,operation,ready,*,finished):callbacks.append(finished);return task
  window.drive=SimpleNamespace(action=action);refresh=StorageRefresh(window);refresh.start(lambda event:[],lambda value:None);self.assertIs(refresh.task,task);callbacks[0]();self.assertIsNone(refresh.task)
