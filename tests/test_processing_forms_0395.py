import unittest
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.ui.dialogs import SettingsDialog
from document_search.ui.kit import Form

class ProcessingFormTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_settings_have_distinct_labelled_rows_with_help_and_units(self):
  dialog=SettingsDialog(Config());self.addCleanup(dialog.close);dialog.resize(1180,900);dialog.tabs.set_page('processing');dialog.show();self.app.processEvents()
  page=dialog.tabs.stack.currentWidget();forms=page.findChildren(Form)
  def row(control):return next(form.row_of(control) for form in forms if form.row_of(control))
  self.assertIs(row(dialog.ocr_default_mode).help,dialog.ocr_mode_help)
  self.assertIs(row(dialog.ocr_pdfa).help,dialog.ocr_option_status)
  self.assertIsNot(row(dialog.ocr_max_mb),row(dialog.ocr_timeout_seconds))
  self.assertEqual(row(dialog.ocr_max_mb).label.text(),'Dateigröße höchstens')
  self.assertEqual(row(dialog.ocr_timeout_seconds).label.text(),'Zeitlimit je Datei')
  self.assertEqual(dialog.ocr_max_mb.suffix(),' MB');self.assertEqual(dialog.ocr_timeout_seconds.suffix(),' Sekunden')
  for form in forms:
   visible=[entry for entry in form.rows if entry.field.isVisibleTo(page)]
   for i,entry in enumerate(visible):
    if entry.help and entry.help.isVisibleTo(page):self.assertFalse(entry.field.geometry().intersects(entry.help.geometry()))
    for other in visible[i+1:]:self.assertFalse(entry.field.geometry().intersects(other.field.geometry()))
