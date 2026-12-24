"""Remembered terms stay inline and resetting requires confirmation."""
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QPushButton,QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox
from document_search.ui.related_terms_panel import RelatedTermsPanel
from document_search.search.expansion import SearchVariant
from document_search.search.nas_query import NasQuery

class InlineTermsTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_excluded_terms_are_muted_and_restore_emits_their_source_word(self):
  panel=RelatedTermsPanel();self.addCleanup(panel.deleteLater);self.addCleanup(panel.close);restored=[];panel.restore_requested.connect(lambda word,term:restored.append((word,term)))
  variants=(SearchVariant(NasQuery(text='Rechnung'),('Rechnung',)),SearchVariant(NasQuery(text='Beleg'),('Beleg',),1,1000,'Rechnung','Beleg'))
  panel.present(variants,{0:2,1:1},{1},remembered=[('Rechnung',{'added':['Beleg','Quittung'],'excluded':['Beleg','Faktura']})])
  self.assertNotIn(1,panel.checks)
  rows={term:(excluded,line) for word,term,excluded,line in panel.remembered_rows};self.assertTrue(rows['Beleg'][0]);self.assertTrue(rows['Faktura'][0]);self.assertNotIn('Quittung',rows) # permitted unplanned terms have their own inline reserve rows
  from document_search.ui.kit import IconButton
  next(button for button in rows['Beleg'][1].findChildren(IconButton) if button.icon_name=='rotate').click();self.assertEqual(restored,[('Rechnung','Beleg')])
  panel.present(variants,{0:2,1:1},{1},remembered=[])
  self.assertFalse(panel.checks[1][0].parentWidget().isHidden())
 def test_settings_reset_is_confirmed_and_persists_without_a_management_window(self):
  from tests.test_ui import UiTests
  from document_search.ui.dialogs import SettingsDialog
  from document_search.search.related_terms import TermsStore
  fixture=UiTests();fixture.app=self.app;fixture.setUp();self.addCleanup(fixture.tearDown)
  window=fixture.window;store=window._runtime.related;store.add('Synthetic','SyntheticAdded');store.exclude('Synthetic','SyntheticExcluded',True)
  dialog=SettingsDialog(window.config,window);self.addCleanup(dialog.close)
  with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No):dialog.reset_remembered_terms()
  self.assertIn('SyntheticAdded',store.entry('Synthetic')['added'])
  with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):dialog.reset_remembered_terms()
  self.assertEqual(store.entries,{});self.assertEqual(TermsStore(store.path).entries,{})
  self.assertEqual(dialog.remembered_count.text(),'0 search word(s), 0 of them own word(s)');self.assertFalse(hasattr(dialog,'edit_synonyms'))
