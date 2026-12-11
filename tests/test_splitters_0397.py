"""Each splitter window reaches saved sizes after a small first show, without a click."""
import unittest,tempfile
from PySide6.QtCore import QSettings,Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from tests.main_parts_fixture import composition
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.terms_dialog import TermsDialog
from document_search.ui.document_preview import DocumentPreview
from document_search.search.models import SearchHit

class Splitters0397Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def settle(self):
  for _ in range(8):self.app.processEvents()
 def check_click_does_not_change_sizes(self,splitter):
  before=splitter.sizes();QTest.mouseClick(splitter.handle(1),Qt.MouseButton.LeftButton);self.settle();self.assertEqual(splitter.sizes(),before)
 def test_settings_component_splitter_and_legacy_key(self):
  w=composition(self);dialog=SettingsDialog(w.config,w);self.addCleanup(dialog.close)
  view=dialog.components;settings=w.layout_settings
  settings.remove(view.splitter.key);settings.setValue(view._state_key,[180,450])
  from document_search.ui.splitter_migration import migrate_splitter
  migrate_splitter(settings,view._state_key,view.splitter)
  dialog.tabs.set_page('programs');dialog.resize(950,680);dialog.show();self.settle();dialog.resize(1600,1000);self.settle()
  self.assertFalse(settings.contains(view._state_key));self.assertEqual(view.splitter.sizes()[0],180)
  self.check_click_does_not_change_sizes(view.splitter)
 def test_terms_window_keeps_fixed_left_column(self):
  w=composition(self);w.layout_settings.setValue('splitters/terms-manager',[360,740])
  dialog=TermsDialog(w._runtime.related,w._runtime.dictionary,w);self.addCleanup(dialog.close);dialog.splitter.settings=w.layout_settings
  dialog.resize(1100,640);dialog.show();self.settle();dialog.resize(1600,1000);self.settle()
  self.assertEqual(dialog.splitter.sizes()[0],360);self.check_click_does_not_change_sizes(dialog.splitter)
 def test_document_details_keep_saved_width_after_final_resize(self):
  with tempfile.TemporaryDirectory() as folder:
   settings=QSettings(folder+'/ui.ini',QSettings.Format.IniFormat);settings.setValue('splitters/main-preview/details',[700,300])
   pane=DocumentPreview(settings=settings);self.addCleanup(pane.close)
   pane.show_details(SearchHit('a.pdf','/team/a.pdf','',False,extension='pdf'),None,'a')
   pane.resize(600,600);pane.show();self.settle();pane.resize(1100,800);self.settle()
   self.assertEqual(pane.splitter.sizes()[1],300);self.check_click_does_not_change_sizes(pane.splitter)
