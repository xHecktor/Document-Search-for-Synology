import threading,time,unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication,QDialog
from document_search.search.models import SearchHit

class SessionWorkspaceTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def fixture(self):
  from tests.test_ui import UiTests
  f=UiTests();f.app=self.app;f.setUp();self.addCleanup(f.tearDown);return f
 def populate(self,f):
  from tests.test_client import page,hit
  w=f.window;w.config=replace(w.config,page_size=100);w.service.config=w.config
  f.transport.responses=[page([hit(f'Synthetic {i}.pdf',share=f'/home/Drive/Synthetic {i}.pdf') for i in range(75)])];w.search_input.setText('synthetic');w.start_search();f.wait(lambda:not w.jobs and not w.prefetch_pending);self.assertEqual(w.model.rowCount(),75);w.table.setCurrentIndex(w.proxy.index(1,0));self.app.processEvents();return w
 def test_session_check_and_recovery_preserve_cached_rows_selection_and_preview(self):
  f=self.fixture();w=self.populate(f);w.preview_timer.stop();before=(list(w.model.rows),w.table.currentIndex(),w.preview.title.text())
  flow=w.search_flow_part
  flow.connection_changed('checking','Verbindung wird geprüft','checking');self.assertFalse(flow.offline);self.assertTrue(w.tiles.stack.isVisible());self.assertEqual(w.table.currentIndex(),before[1])
  flow.connection_changed('error','DSM nicht erreichbar','offline');self.assertTrue(w.connection_notice.isVisible());self.assertTrue(w.tiles.stack.isVisible());self.assertEqual(w.model.rows,before[0]);self.assertEqual(w.preview.title.text(),before[2])
  flow.connection_changed('connected','Verbunden','connected');self.assertTrue(w.tiles.stack.isVisible());self.assertTrue(w.connection_notice.isHidden());self.assertEqual(w.table.currentIndex(),before[1])
 def test_keepalive_does_not_stop_loading_or_claim_foreground_action(self):
  f=self.fixture();w=self.populate(f);flow=w.search_flow_part;started=threading.Event();release=threading.Event()
  try:
   with patch.object(flow,'stop_loading') as stop:
    flow.start('session_check',lambda cancelled:(started.set(),release.wait(3)))
    f.wait(started.is_set);stop.assert_not_called();self.assertIsNone(w.action_id);self.assertEqual(w.model.rowCount(),75)
  finally:release.set();f.wait(lambda:not w.jobs)
 def test_unrelated_settings_keep_service_rows_scroll_selection_and_document(self):
  f=self.fixture();w=self.populate(f);w.preview_timer.stop();service=w.service;before=(list(w.model.rows),w.table.currentIndex(),w.table.verticalScrollBar().value(),w.preview.title.text())
  from document_search.ui.dialogs import SettingsDialog
  dialog=SettingsDialog(w.config,w);self.addCleanup(dialog.close);dialog.config=replace(w.config,history_limit=314);w.settings_dialog=dialog
  with patch.object(w._runtime,'service_factory') as factory:w.finish_settings(dialog,QDialog.DialogCode.Accepted);factory.assert_not_called()
  self.assertIs(w.service,service);self.assertEqual(w.model.rows,before[0]);self.assertEqual(w.table.currentIndex(),before[1]);self.assertEqual(w.table.verticalScrollBar().value(),before[2]);self.assertEqual(w.preview.title.text(),before[3])
 def test_only_server_or_account_change_clears_rows(self):
  for field,value,clear in (('timeout_seconds',29,False),('dsm_url','https://other.example.invalid',True),('username','other-synthetic',True)):
   with self.subTest(field=field):
    f=self.fixture();w=self.populate(f);old=w.service;dialog=__import__('document_search.ui.dialogs',fromlist=['SettingsDialog']).SettingsDialog(w.config,w);self.addCleanup(dialog.close);dialog.config=replace(w.config,**{field:value});w.settings_dialog=dialog
    with patch.object(w._runtime,'service_factory',return_value=old) as factory:w.finish_settings(dialog,QDialog.DialogCode.Accepted);factory.assert_called_once()
    self.assertEqual(w.model.rowCount()==0,clear)
 def test_related_column_visibility_preserves_automatic_and_user_widths(self):
  f=self.fixture();w=f.window;columns=w.table._kit_columns
  # Reset inherited Qt settings, then exercise the actual switch both ways.
  columns.reset();self.app.processEvents();self.assertFalse(columns.user_sized)
  w.expand_check.setChecked(True);self.app.processEvents();self.assertFalse(columns.user_sized)
  w.expand_check.setChecked(False);self.app.processEvents();self.assertFalse(columns.user_sized)
  columns._dragging=True;w.table.setColumnWidth(1,123);columns._dragging=False;self.assertTrue(columns.user_sized)  # reproduce dragging with the mouse
  w.expand_check.setChecked(True);self.app.processEvents();self.assertEqual(w.table.columnWidth(1),123)
 def test_three_headers_and_splitters_keep_geometry_after_75_hits(self):
  f=self.fixture();w=f.window;w.resize(1680,1000)
  for _ in range(8):self.app.processEvents()
  def geometry():return tuple((widget.mapTo(w,widget.rect().topLeft()).toTuple(),widget.size().toTuple()) for widget in (w.filters.pane_header,w.results_heading.pane_header,w.preview.pane_header,w.splitter.handle(1),w.right_splitter.handle(1)))
  self.assertEqual(w.size().toTuple(),(1680,1000));self.assertIn('No file selected.',w.preview.message.text())
  before=geometry();self.populate(f)
  for _ in range(8):self.app.processEvents()
  self.assertEqual(geometry(),before);self.assertEqual({item[1][1] for item in before[:3]},{40});self.assertEqual(w.splitter.handleWidth(),6);self.assertEqual(w.right_splitter.handleWidth(),6);self.assertTrue(w.batch.all_button.isVisible())

if __name__=='__main__':unittest.main()
