import unittest
from dataclasses import replace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from document_search.search.models import SearchHit,SearchPage
from document_search.search.service import SearchResults
from document_search.search.expansion import SearchVariant

class LiveFilterTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def fixture(self):
  from tests.test_ui import UiTests
  from tests.test_client import page,hit
  fixture=UiTests();fixture.app=self.app;fixture.setUp();self.addCleanup(fixture.tearDown);fixture.transport.responses=[page([hit('Original.pdf')])];fixture.search('Rechnung');fixture.window.expand_check.setChecked(True);fixture.window.search_flow_part.related.previewing=False;return fixture
 def test_local_toggles_preserve_overlap_and_never_request(self):
  fixture=self.fixture();w=fixture.window;flow=w.search_flow_part.related;query=w.search_state.active.query
  flow.search_progress.search_variants=(SearchVariant(query,(query.text,)),SearchVariant(replace(query,text='Beleg'),('Beleg',),1,1000,'Rechnung','Beleg'))
  w.model.clear();w.model.append_rows([(SearchHit('both.pdf','/both.pdf','',False,variant_matches=(0,1)),None),(SearchHit('only.pdf','/only.pdf','',False,variant_index=1,variant_matches=(1,)),None)]);w.proxy.rebuild()
  import copy
  before=copy.deepcopy(w._runtime.related.entries);flow.search_progress.fetched_variants.update((0,1));flow.refresh_related_panel();check=w.filters.related_panel.checks[1][0]
  with patch.object(w.service,'search') as search:
   check.click();self.assertEqual(w.proxy.visible_hits,1);self.assertFalse(check.parentWidget().isHidden());self.assertFalse(check.isChecked());self.assertIn('1 ausgeblendet durch Ähnliche Begriffe',w.result_status.summary.text())
   check.click();self.assertEqual(w.proxy.visible_hits,2);self.assertTrue(check.isChecked());self.assertNotIn('ausgeblendet durch Ähnliche Begriffe',w.result_status.summary.text());search.assert_not_called()
  self.assertEqual(w._runtime.related.entries,before)
 def test_explicit_reserve_fetch_is_one_job_with_bounded_pages_and_number(self):
  fixture=self.fixture();w=fixture.window;flow=w.search_flow_part.related;flow.set_online(True)
  result=SearchResults(SearchPage((SearchHit('extra.pdf','/extra.pdf','',False),),1,0,None),(None,),'Quittung','all')
  with patch.object(w.service,'search',side_effect=[result,replace(result,page=SearchPage((),1,1,100),paths=())]) as search:
   flow.search_related_term('Rechnung','Quittung');flow.search_related_term('Rechnung','Quittung');fixture.wait(lambda:not w.jobs)
   self.assertEqual(search.call_count,2);self.assertTrue(all(call.kwargs['size']==100 for call in search.call_args_list));variant=flow.search_progress.search_variants[-1];self.assertIn(variant.index,flow.search_progress.fetched_variants);self.assertFalse(flow.single_inflight)
   flow.refresh_related_panel();self.assertEqual(w.filters.related_panel.checks[variant.index][1].text(),'1')
   flow.toggle_related_term(variant.index,False);flow.toggle_related_term(variant.index,True);self.assertEqual(search.call_count,2)
 def test_typing_preview_uses_new_terms_after_300_ms_without_counts(self):
  from PySide6.QtTest import QTest
  fixture=self.fixture();w=fixture.window;flow=w.search_flow_part.related;store=w._runtime.related
  store.add('Schrank','Kommode');store.add('Tisch','Schreibtisch')
  w.search_input.setText('Schrank');fixture.wait(lambda: any(check.text()=='Kommode' for check,count in w.filters.related_panel.checks.values()))
  self.assertEqual(flow.preview_timer.interval(),300)
  self.assertIn('Kommode',[check.text() for check,count in w.filters.related_panel.checks.values()])
  self.assertTrue(all(count.text()=='' for check,count in w.filters.related_panel.checks.values()))
  w.search_input.setText('Tisch');fixture.wait(lambda: any(check.text()=='Schreibtisch' for check,count in w.filters.related_panel.checks.values()))
  labels=[check.text() for check,count in w.filters.related_panel.checks.values()]
  self.assertIn('Schreibtisch',labels);self.assertNotIn('Kommode',labels)
 def test_reserve_and_exclusion_widgets_survive_refresh_in_place(self):
  from document_search.ui.related_terms_panel import RelatedTermsPanel
  from document_search.search.nas_query import NasQuery
  from document_search.ui.kit import IconButton,Section
  panel=RelatedTermsPanel();self.addCleanup(panel.deleteLater);self.addCleanup(panel.close);variants=(SearchVariant(NasQuery(text='Tisch'),('Tisch',)),)
  remembered=[('Tisch',{'reserve':['Schreibtisch'],'excluded':['Bank']})]
  panel.present(variants,{0:1},remembered=remembered);line=panel.reserve_labels[0];excluded=panel.remembered_rows[0][3]
  panel.present(variants,{0:2},remembered=remembered)
  self.assertIs(panel.reserve_labels[0],line);self.assertIs(panel.remembered_rows[0][3],excluded)
  self.assertEqual(len(excluded.findChildren(IconButton)),1);self.assertFalse(line.isChecked())
 def test_restore_is_distinct_from_fetch(self):
  fixture=self.fixture();flow=fixture.window.search_flow_part.related;store=fixture.window._runtime.related;store.exclude('Rechnung','Quittung',True)
  with patch.object(fixture.window.service,'search') as search:
   flow.restore_term('Rechnung','Quittung');self.assertNotIn('Quittung',store.entry('Rechnung')['excluded']);search.assert_not_called()

if __name__=='__main__':unittest.main()
