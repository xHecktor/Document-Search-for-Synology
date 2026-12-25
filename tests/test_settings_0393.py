import unittest
from PySide6.QtWidgets import QApplication,QLabel,QPushButton,QSplitter
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.kit import Form,Section,NumberField,Link

class SearchSettingsTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def dialog(self):
  from tests.main_parts_fixture import composition
  # Wide enough for the label next to the field; when narrow, the form stacks (kit.Form, checked in 0.40.0).
  window=composition(self);dialog=SettingsDialog(window.config,window);self.addCleanup(dialog.close);dialog.tabs.set_page('search');dialog.resize(1200,dialog.height());dialog.show();self.app.processEvents();return dialog
 def test_binding_search_rows_and_disclosure(self):
  dialog=self.dialog();page=dialog.tabs.stack.currentWidget();texts={label.text() for label in page.findChildren(QLabel) if label.isVisibleTo(page)}|{button.text() for button in page.findChildren(QPushButton) if button.isVisibleTo(page)}
  for expected in ('Search history','Open my searches …','At most entries','Keep (days)','Edited terms','Manage …','Shared with me','Load step, memory for results'):self.assertIn(expected,texts)
  for retired in ('Anzahl','Tage','Suchverlauf …'):self.assertNotIn(retired,texts)
  self.assertIsInstance(dialog.dictionary_load,Link);self.assertFalse(dialog.save_button.isEnabled())
  nav=dialog.tabs.navigation;self.assertIs(nav.parentWidget(),dialog.tabs)
  self.assertFalse(nav.horizontalScrollBar().isVisible())
  self.assertGreaterEqual(nav.width(),max(nav.fontMetrics().horizontalAdvance(nav.item(i).text()) for i in range(nav.count()))+24)
  row=next(form.row_of(dialog.remembered_count) for form in page.findChildren(Form) if form.row_of(dialog.remembered_count))
  self.assertTrue(row.field.wordWrap());self.assertFalse(row.field.geometry().intersects(row.action.geometry()))
  self.assertTrue(page.findChildren(Form));performance=next(section for section in page.findChildren(Section) if section.title_label.text()=='Performance');self.assertFalse(performance.expanded);self.assertIsInstance(dialog.history_limit,NumberField);self.assertEqual(dialog.history_limit.width(),90)

 def test_navigation_fits_longest_entry_after_font_change(self):
  from PySide6.QtGui import QFont
  dialog=self.dialog();font=QFont(dialog.tabs.navigation.font());font.setPointSize(17);dialog.tabs.navigation.setFont(font)
  dialog.hide();dialog.show();self.app.processEvents();nav=dialog.tabs.navigation
  self.assertEqual(nav.minimumWidth(),nav.maximumWidth())
  self.assertGreaterEqual(nav.width(),max(nav.fontMetrics().horizontalAdvance(nav.item(i).text()) for i in range(nav.count()))+24)
  self.assertFalse(nav.horizontalScrollBar().isVisible())

if __name__=='__main__':unittest.main()
