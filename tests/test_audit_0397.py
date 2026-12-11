"""21g: five visible result rows, no collapsed slack, persisted desired heights."""
import unittest,tempfile
from pathlib import Path
from PySide6.QtCore import QSettings,Qt,QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from document_search.ui.pdf_audit_dialog import PdfAuditDialog

class Audit0397Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def dialog(self):
  temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
  settings=QSettings(temp.name+'/ui.ini',QSettings.Format.IniFormat)
  dialog=PdfAuditDialog(Path(temp.name)/'audit.sqlite',settings);self.addCleanup(dialog.close);dialog.show();self.settle();return dialog
 def settle(self):
  for _ in range(10):self.app.processEvents()
 def test_three_sizes_keep_five_rows_and_collapsing_removes_space(self):
  d=self.dialog()
  for width,height in ((2000,1080),(1400,900),(1100,700)):
   d.resize(width,height);self.settle();d.fit_steps();self.settle()
   self.assertGreaterEqual(d.table.viewport().height(),5*d.table.verticalHeader().defaultSectionSize())
   expanded=d.sections[0].height();d.sections[0].set_expanded(False);self.settle()
   self.assertLess(d.sections[0].height(),expanded);self.assertLessEqual(d.sections[0].height(),64)
   d.sections[0].set_expanded(True);self.settle()
 def test_user_result_height_persists_across_resize_collapse_and_reset(self):
  d=self.dialog();d.resize(1400,900);self.settle()
  d.set_result_height(d.sections[1].height()+240);wish=d.result_height_wish
  self.assertEqual(d.settings.value('audit/result-height',type=int),wish)
  d.resize(1100,700);self.settle();d.sections[1].set_expanded(False);self.settle()
  self.assertLess(d.result_height_splitter.height(),80)
  d.sections[1].set_expanded(True);self.settle();self.assertEqual(d.sections[1].height(),wish)
  QTest.mouseDClick(d.result_height_handle,Qt.MouseButton.LeftButton);self.settle()
  self.assertIsNone(d.result_height_wish);self.assertFalse(d.settings.contains('audit/result-height'))
 def test_route_tabs_stay_fixed_and_drag_edge_keeps_growing(self):
  d=self.dialog();d.resize(1100,700);self.settle()
  y=d.ocr_route.mapTo(d.sections[2],QPoint()).y()
  d.ocr_route.setCurrentIndex(1);self.settle()
  self.assertEqual(d.ocr_route.mapTo(d.sections[2],QPoint()).y(),y)
  handle=d.result_height_handle;before=d.sections[1].height()
  QTest.mousePress(handle,Qt.MouseButton.LeftButton,pos=handle.rect().center())
  bottom=d.workspace_scroll.viewport().mapToGlobal(QPoint(20,d.workspace_scroll.viewport().height()-1))
  d._height_drag['point']=bottom
  for _ in range(4):d.scroll_height_drag();self.settle()
  QTest.mouseRelease(handle,Qt.MouseButton.LeftButton)
  self.assertGreater(d.sections[1].height(),before);self.assertGreater(d.workspace_scroll.verticalScrollBar().value(),0)
 def test_legacy_preview_sizes_migrate_once_and_apply_after_final_resize(self):
  d=self.dialog();settings=d.settings;path=d.cache_path;d.close();settings.remove(d.result_splitter.key);settings.setValue('pdf_preview_splitter',[600,400])
  copy=PdfAuditDialog(path,settings);self.addCleanup(copy.close)
  copy.resize(900,520);copy.show();self.settle();copy.resize(2000,1080);self.settle()
  self.assertFalse(settings.contains('pdf_preview_splitter'))
  self.assertEqual(settings.value(copy.result_splitter.key),[600,400])
  self.assertGreater(copy.result_splitter.sizes()[0],copy.result_splitter.sizes()[1])
