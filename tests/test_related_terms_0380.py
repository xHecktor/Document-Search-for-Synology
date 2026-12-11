"""Synthetic dictionary, migration, provenance and bounded search behavior."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
import io
import zipfile
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.search.related_terms import TermsStore,Thesaurus,word_forms,MAX_DOWNLOAD
from document_search.search.expansion import SearchExpansionPlanner
from document_search.search.nas_query import NasQuery
from document_search.search.models import SearchHit,SearchPage
from document_search.errors import ConfigurationError

class RelatedLogicTests(unittest.TestCase):
 def test_productive_word_forms_and_filename_savings(self):
  for word,expected in [('Impfung','Impfungen'),('Rechnung','Rechnungen'),('Kündigung','Kündigungen'),('Versicherung','Versicherungen'),('Arbeitsvertrag','Arbeitsverträge'),('Impfnachweis','Impfnachweise'),('Frau','Frauen'),('Lehrerin','Lehrerinnen')]:
   self.assertIn(expected,word_forms(word))
  self.assertIn('Arbeitsvertraege',word_forms('Arbeitsvertrag'))
  self.assertNotIn('Rechnungen',word_forms('Rechnung',filename=True))
  self.assertIn('Verträge',word_forms('Vertrag',filename=True))
 def test_small_dictionary_filters_register_phrases_and_ranks_success(self):
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');dictionary=Thesaurus(Path(folder)/'dict.txt')
   dictionary.lookup=dictionary.parse('# OpenThesaurus\nRechnung;Beleg;Abrechnung;Quittung;Faktura;Zettel (ugs.);Schuldschein (veraltet);böser Ausdruck (vulgär);zwei Worte\n')
   self.assertEqual(len(dictionary.terms('Rechnung')),4)
   self.assertNotIn('Zettel',dictionary.terms('Rechnung'));self.assertNotIn('Schuldschein',dictionary.terms('Rechnung'))
   store.record('Rechnung','Quittung',10);self.assertEqual(dictionary.terms('Rechnung',store)[0],'Quittung')
   saved=store.path.read_text(encoding='utf-8');self.assertNotIn('Rechnung',saved);self.assertNotIn('Quittung',saved)
 def test_zip_format_size_and_atomic_replacement(self):
  with tempfile.TemporaryDirectory() as folder:
   dictionary=Thesaurus(Path(folder)/'dictionary.txt')
   buffer=io.BytesIO()
   with zipfile.ZipFile(buffer,'w') as archive:
    archive.writestr('openthesaurus.txt','# OpenThesaurus LGPL\nRechnung;Beleg\n');archive.writestr('LICENSE.txt','Synthetic LGPL license')
   dictionary.install_zip(buffer.getvalue());self.assertEqual(dictionary.terms('Rechnung'),('Beleg',))
   before=dictionary.path.read_bytes()
   with self.assertRaises(ConfigurationError):dictionary.install_zip(b'bad archive'*20)
   self.assertEqual(dictionary.path.read_bytes(),before)
   dictionary.remove();self.assertFalse(dictionary.path.exists())
 def test_migration_additions_exclusions_quotes_and_first_switch(self):
  with tempfile.TemporaryDirectory() as folder:
   old=Config.from_settings({'synonym_groups':[['Rechnung','Beleg'],['Auto','Kfz']],'disabled_synonym_groups':['impfung'],'expand_default':True})
   path=Path(folder)/'terms.json';store=TermsStore(path,old)
   self.assertIn('Beleg',store.entry('Rechnung')['added']);self.assertIn('Rechnung',store.entry('Beleg')['added'])
   self.assertIn('Impfpass',store.entry('Impfung')['excluded']);self.assertTrue(old.expand_default)
   store.exclude('Rechnung','Beleg',True);self.assertIn('Beleg',TermsStore(path,old).entry('Rechnung')['excluded'])
   query=NasQuery.from_dict({'text':'Rechnung Kundenname','expand':True,'exact_terms':['Kundenname']})
   self.assertEqual(query.text,'Rechnung "Kundenname"');self.assertEqual(query.exact_terms,())
   planned=SearchExpansionPlanner(store=store).plan(query)
   self.assertTrue(all('"Kundenname"' in v.query.text for v in planned))
   self.assertTrue(next(v for v in planned if v.related_word=='Beleg').excluded)
   self.assertLessEqual(len(planned),8)
 def test_inherited_suggestions_do_not_precheck_and_manual_additions_do(self):
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'terms.json'
   store=TermsStore(path,Config())
   query=NasQuery(text='Rechnung',expand=True)
   def selected():
    planner=SearchExpansionPlanner(store=TermsStore(path),all_suggestions=True)
    return {v.related_word:not v.excluded for v in planner.plan(query)[1:]}
   self.assertEqual(selected(),{'Rechnungen':True,'Rechnungsbeleg':False})
   store.add('Rechnung','Rechnungsbeleg')
   self.assertEqual(selected(),{'Rechnungsbeleg':True,'Rechnungen':True})

 def test_own_words_first_and_exact_queries_unchanged(self):
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');store.add('Rechnung','Beleg')
   planner=SearchExpansionPlanner(store=store)
   planned=planner.plan(NasQuery(text='Rechnung',expand=True))
   self.assertEqual(planned[1].related_word,'Beleg')
   self.assertIn('Rechnungen',[v.related_word for v in planned])
   self.assertEqual(len(planner.plan(NasQuery(text='"Rechnung"',expand=True))),1)
   # Auftrag 44 O3 (1): Ausdrücke werden im Baum erweitert, nur noch Phrasen bleiben unverändert.
   ored=planner.plan(NasQuery(text='Rechnung OR Beleg',expand=True))
   self.assertIn('Rechnungen OR Beleg',[v.query.text for v in ored[1:]])

class RelatedUiTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_switch_is_independent_and_mode_has_only_search_modes(self):
  from tests.main_parts_fixture import composition
  w=composition(self)
  self.assertEqual(w.expand_check.text(),'Ähnliche Begriffe')
  self.assertFalse(any('Ähnliche' in a.text() for a in w.mode.menu_.actions()))
  # Teil R7: ausgeblendet und dauerhaft an; gemerkt wird der Zustand weiter, wenn er sich ändert.
  self.assertTrue(w.expand_check.isChecked());self.assertTrue(w.expand_check.isHidden())
  w.expand_check.setChecked(False);w.expand_check.setChecked(True);self.assertTrue(w.layout_settings.value('search/related',False,type=bool))
 def test_overlap_counts_all_terms_and_hiding_keeps_original_matches(self):
  from document_search.ui.related_terms_panel import RelatedTermsPanel
  from document_search.ui.results_model import ResultsModel,ResultsProxy
  from document_search.search.expansion import SearchVariant
  model=ResultsModel();proxy=ResultsProxy();proxy.setSourceModel(model)
  original=SearchHit('test.pdf','/share/test.pdf','',False,variant_matches=(0,1))
  extra=SearchHit('beleg.pdf','/share/beleg.pdf','',False,variant_index=1,variant_matches=(1,))
  model.append_rows([(original,None),(extra,None)])
  panel=RelatedTermsPanel();self.addCleanup(panel.deleteLater);self.addCleanup(panel.close);variants=(SearchVariant(NasQuery(text='Rechnung'),('Rechnung',)),SearchVariant(NasQuery(text='Beleg'),('Beleg',),1,1000,'Rechnung','Beleg'))
  panel.present(variants,__import__('document_search.ui.main.related_flow',fromlist=['variant_counts']).variant_counts(model.rows));self.assertEqual(panel.checks[0][1].text(),'1');self.assertEqual(panel.checks[1][1].text(),'2')
  proxy.inner.excluded_variants={1};proxy.inner.invalidateFilter();proxy.rebuild()
  self.assertEqual(proxy.visible_hits,1)

class RelatedAcceptanceTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_own_words_across_all_query_words_precede_productive_forms(self):
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');store.add('Rechnung','Beleg');store.add('Versicherung','Police')
   variants=SearchExpansionPlanner(store=store).plan(NasQuery(text='Rechnung Versicherung',expand=True))
   self.assertEqual([v.related_word for v in variants[1:3]],['Beleg','Police'])
 def test_few_hits_show_link_without_probe_and_zero_term_never_requeries(self):
  from tests.test_ui import UiTests
  from tests.test_client import page,hit
  from document_search.search.expansion import SearchVariant
  from document_search.ui.main.search_flow import SearchFlow
  from unittest.mock import patch
  fixture=UiTests();fixture.app=self.app;fixture.setUp();self.addCleanup(fixture.tearDown)
  w=fixture.window;flow=w.search_flow_part
  w.expand_check.setChecked(False)  # Hinweis nur mit zurückgeholtem, ausgeschaltetem Knopf (Teil R7)
  fixture.transport.responses=[page([hit('Original.pdf',share='/home/Drive/Original.pdf')])]
  fixture.search('Rechnung')
  query=w.search_state.active.query
  # Teil M2, Punkt 4: keine Probesuche, nur „Nur <n> Treffer ·“ mit Link.
  kinds=[]
  with patch.object(w.service,'search') as search,patch.object(flow.related,'related_task',side_effect=lambda *a,**k:kinds.append(a)):
   SearchFlow.maybe_probe_related(flow)
   self.app.processEvents()
   search.assert_not_called();self.assertEqual(kinds,[])
  self.assertFalse(any(getattr(job,'kind','')=='related_probe' for job in w.jobs.values()))
  self.assertEqual(w.search_bar.few_text.text(),'Nur 1 Treffer ·')
  self.assertEqual(w.few_notice.text_value(),'Ähnliche Begriffe einschalten')
  self.assertFalse(w.few_notice.isHidden())
  self.assertFalse(hasattr(flow.search_progress,'related_probe'))
  flow.search_progress.search_variants=(SearchVariant(query,(query.text,)),)
  # A fetched term with no matches stays known when toggled off and on.
  zero=SearchVariant(replace(query,text='Quittung'),('Quittung',),1,1000,'Rechnung','Quittung')
  flow.search_progress.search_variants=(*flow.search_progress.search_variants,zero)
  flow.complete_related(0,'related_single',(flow.search_progress.query_generation,(zero,),[]))
  with patch.object(w.service,'search') as search:
   flow.toggle_related_term(1,False);flow.toggle_related_term(1,True);search.assert_not_called()
 def test_adding_term_preserves_quoted_name_and_uses_first_unquoted_word(self):
  from tests.test_ui import UiTests
  from tests.test_client import page,hit
  from unittest.mock import patch
  fixture=UiTests();fixture.app=self.app;fixture.setUp();self.addCleanup(fixture.tearDown)
  fixture.transport.responses=[page([hit('Original.pdf')])]
  fixture.search('"Erika" Impfung')
  flow=fixture.window.search_flow_part
  with patch.object(flow.related,'related_task') as request:
   flow.add_related_term('Nachweis');request.assert_called_once()
  variant=flow.search_progress.search_variants[-1]
  self.assertEqual(variant.source_word,'Impfung');self.assertEqual(variant.query.text,'"Erika" Nachweis')
  self.assertNotIn('Nachweis',fixture.window._runtime.related.entry('Erika')['added'])
