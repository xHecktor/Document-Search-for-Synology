"""Filter universes, uninterrupted free input and source evidence."""
import unittest
from dataclasses import replace
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from document_search.ui.result_filter_panel import ResultFilterPanel
from document_search.search.facets import counts
from document_search.search.models import SearchHit
from document_search.search.result_filters import ResultFilters
from document_search.search.match_source import classify_source

class Filter0398Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_free_endings_survive_live_facets(self):
  for text,expected in [('doc','doc'),('doc, pdf','doc, pdf'),('.DOCX','docx')]:
   panel=ResultFilterPanel(None);self.addCleanup(panel.close)
   panel.changed.connect(lambda f,p=panel:p.set_facets(counts([],f)))
   QTest.keyClicks(panel.extensions,text);QTest.qWait(450)
   self.assertEqual(panel.current.extensions,expected);self.assertEqual(panel.extensions.text(),text)
 def test_zero_context_preserves_current_search_universe(self):
  hit=SearchHit('Beispiel.pdf','/team/A/Beispiel.pdf','',False,extension='pdf',match_source='content')
  f=ResultFilters(match_source='name',folders=('/team/A',))
  data=counts([(hit,None)],f);self.assertEqual(data['extensions'],{'pdf':0});self.assertEqual(data['shares'],{'team':0});self.assertEqual(data['sources']['content'],1)
  panel=ResultFilterPanel(None);self.addCleanup(panel.close);panel.restore(f);panel.set_facets(data)
  self.assertIn('pdf',panel.extension_groups['documents'].available);self.assertIn('team',panel.shares.available)
 def test_sources_normalize_name_and_allow_overlap(self):
  self.assertEqual(classify_source('Mo\u0308bel.PDF','MÖBEL',content=True),'both')
  self.assertEqual(classify_source('Büro.pdf','büro OR arbeit'),'name')
  self.assertEqual(classify_source('Dokument.pdf','anderes'),'unknown')
 def test_zip_control_range_is_repaired_after_diagnostics(self):
  from document_search.search.encoding import repair_zip_snippet
  self.assertEqual(repair_zip_snippet('M\x94belwerkstatt B\x81rostuhl é'),'Möbelwerkstatt Bürostuhl é')
 def test_captured_dates_start_empty_and_disabled(self):
  panel=ResultFilterPanel(None);self.addCleanup(panel.close)
  self.assertFalse(panel.captured_from.isEnabled());self.assertEqual(panel.captured_from.date(),panel.captured_from.minimumDate())
  panel.captured_enabled.click();self.assertTrue(panel.captured_from.isEnabled());self.assertEqual(panel.values().captured_from,'')

 def test_later_variant_combines_name_and_content_evidence_without_duplicate(self):
  from types import SimpleNamespace
  from document_search.ui.results_model import ResultsModel
  from document_search.search.coordinator import SearchResultCache
  from document_search.search.models import SearchPage
  model=ResultsModel();model.cache=SearchResultCache()
  hit=SearchHit('Arbeitstisch.pdf','/team/Arbeitstisch.pdf','',False,extension='pdf',match_source='content')
  for item in (hit,replace(hit,match_source='name',variant_index=1)):
   model.append(SimpleNamespace(page=SearchPage((item,),1,0,20),paths=(None,)))
  self.assertEqual(model.rowCount(),1);self.assertEqual(model.rows[0][0].match_source,'both')

 def test_typing_a_loaded_ending_does_not_clear_the_entry(self):
  hit=SearchHit('Example.pdf','/team/Example.pdf','',False,extension='pdf')
  panel=ResultFilterPanel(None);self.addCleanup(panel.close)
  panel.set_facets(counts([(hit,None)],ResultFilters()))
  panel.changed.connect(lambda f:panel.set_facets(counts([(hit,None)],f)))
  QTest.keyClicks(panel.extensions,'pdf');QTest.qWait(450)
  self.assertEqual(panel.extensions.text(),'pdf');self.assertEqual(panel.current.extensions,'pdf')

 def test_empty_date_placeholder_and_calendar_survive_application_theme(self):
  from document_search.i18n import using_region
  from document_search.ui.theme import apply_theme
  with using_region('en_US'):
   panel=ResultFilterPanel(None);self.addCleanup(panel.close)
  self.assertEqual(panel.date_from.lineEdit().text(),'MM/DD/YYYY')
  self.assertEqual(panel.date_from.lineEdit().placeholderText(),'MM/DD/YYYY')
  apply_theme(panel)
  self.assertEqual(panel.values().date_from,'')

 def test_source_uses_positive_phrases_and_every_query_term(self):
  self.assertEqual(classify_source('Park.pdf','Rechnung -Park'),'unknown')
  self.assertEqual(classify_source('Rechnung.pdf','"Rechnung bezahlt"'),'unknown')
  self.assertEqual(classify_source('Rechnung bezahlt.pdf','"Rechnung bezahlt"'),'name')
  self.assertEqual(classify_source('Suchwort.pdf',' '.join(['alpha'+str(i) for i in range(21)]+['Suchwort'])),'name')

 def test_listed_folder_prefix_commits_to_tree_after_editing(self):
  panel=ResultFilterPanel(None);self.addCleanup(panel.close)
  hit=SearchHit('Example.pdf','/home/Drive/Büro/Example.pdf','',False,extension='pdf')
  panel.set_facets(counts([(hit,None)],ResultFilters()))
  panel.share_prefix.setText('/home');self.assertEqual(panel.share_prefix.text(),'/home')
  panel.share_prefix.setText('/home/Drive/Büro');panel.share_prefix.editingFinished.emit()
  self.assertEqual(panel.share_prefix.text(),'');self.assertEqual(panel.values().folders,('/home/Drive/Büro',));self.assertEqual(panel.values().share_prefix,'')
 def test_tree_and_unlisted_path_replace_each_other(self):
  panel=ResultFilterPanel(None);self.addCleanup(panel.close)
  hit=SearchHit('Example.pdf','/team/Example.pdf','',False,extension='pdf')
  panel.set_facets(counts([(hit,None)],ResultFilters()))
  panel.share_prefix.setText('/outside');panel.shares.checkboxes['team'].click()
  self.assertEqual(panel.values().shares,('team',));self.assertEqual(panel.share_prefix.text(),'')
  panel.share_prefix.setText('/elsewhere')
  self.assertEqual(panel.values().shares,());self.assertEqual(panel.values().share_prefix,'/elsewhere')
 def test_visible_type_selection_replaces_hidden_legacy_kind(self):
  panel=ResultFilterPanel(None);self.addCleanup(panel.close)
  panel.restore(ResultFilters(kind='directories'))
  hit=SearchHit('Example.pdf','/team/Example.pdf','',False,extension='pdf')
  panel.set_facets(counts([(hit,None)],panel.current))
  self.assertTrue(panel.kind.isHidden())
  panel.extension_groups['documents'].checkboxes['pdf'].click()
  self.assertEqual(panel.values().kind,'all');self.assertEqual(panel.values().extensions,'pdf')

 def test_free_ending_replaces_hidden_legacy_kind(self):
  panel=ResultFilterPanel(None);self.addCleanup(panel.close)
  panel.restore(ResultFilters(kind='directories'));panel.extensions.setText('pdf');QTest.qWait(450)
  self.assertEqual(panel.values().kind,'all');self.assertEqual(panel.values().extensions,'pdf')
