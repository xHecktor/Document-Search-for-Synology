import json,tempfile,time,unittest
from pathlib import Path
from PySide6.QtWidgets import QApplication
from document_search.search.related_terms import TermsStore,Thesaurus
from document_search.ui.terms_dialog import DictionaryModel,TermsDialog

class TermsTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_schema1_migrates_to_schema2_without_losing_exclusions_or_scores(self):
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'terms.json';path.write_text(json.dumps({'schema':1,'entries':{'urlaub':{'word':'Urlaub','added':['Ferien'],'excluded':['Reise']}},'scores':{'synthetic':5}}), encoding='utf-8')
   store=TermsStore(path);store.add_word('Eigenwort');restored=TermsStore(path)
   self.assertEqual(restored.entry('Urlaub')['excluded'],['Reise']);self.assertEqual(restored.own_words,{'eigenwort':'Eigenwort'});self.assertEqual(restored.scores,{'synthetic':5});self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['schema'],2)
 def test_virtual_dictionary_150000_build_and_search_under_150ms(self):
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');dictionary=Thesaurus(Path(folder)/'dict.txt');dictionary.lookup={f'wort{index:06}':['Quittung' if index%10000==0 else 'Begriff'] for index in range(150000)}
   start=time.perf_counter();model=DictionaryModel(dictionary,store);elapsed=time.perf_counter()-start
   self.assertLess(elapsed,.15);self.assertEqual(len(model.rows),150000);self.assertIsNone(model.haystacks)
   start=time.perf_counter();model.refilter('Quittung');self.assertLess(time.perf_counter()-start,.15);self.assertEqual(model.rowCount(),15)
 def test_dictionary_filter_keeps_phrase_casefold_and_live_added_terms(self):
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');dictionary=Thesaurus(Path(folder)/'dict.txt');dictionary.lookup={'urlaub':['Ferien','Auszeit'],'größe':['Maß']};model=DictionaryModel(dictionary,store)
   model.refilter('laub fer');self.assertEqual(model.rows,('urlaub',))
   model.refilter('GRÖSSE');self.assertEqual(model.rows,('größe',))
   store.add('Urlaub','Reise');model.refilter('Reise',1);self.assertEqual(model.rows,('urlaub',))
   model.refilter('laub fer',1);self.assertEqual(model.rows,('urlaub',))
 def test_manager_changes_same_live_store_and_rejects_duplicate_terms(self):
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');dictionary=Thesaurus(Path(folder)/'dict.txt');dictionary.lookup={'urlaub':['Ferien','Reise']}
   changes=[];store.changed.connect(lambda:changes.append(True));dialog=TermsDialog(store,dictionary);self.addCleanup(dialog.close);dialog.select('urlaub')
   dialog.new_term.setText('Ferien');dialog.add_term();self.assertTrue(dialog.term_notice.text());self.assertFalse(store.entries)
   dialog.new_term.setText('Auszeit');dialog.add_term();self.assertEqual(store.entry('urlaub')['added'],['Auszeit']);self.assertTrue(changes)

 def test_manager_selects_new_word_after_background_index_update(self):
  from PySide6.QtTest import QTest
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json')
   dictionary=Thesaurus(Path(folder)/'dict.txt',background=True)
   dictionary.lookup={'anderes':['Weitere']}
   dialog=TermsDialog(store,dictionary)
   self.addCleanup(dialog.close)
   self.assertEqual(dialog.model.rowCount(),0)
   dialog.show()
   dialog.new_word.setText('Eigenwort')
   dialog.add_word()
   deadline=time.monotonic()+5
   while dialog.current_word!='eigenwort' and time.monotonic()<deadline:
    QTest.qWait(10)
   self.assertEqual(dialog.current_word,'eigenwort')
   self.assertEqual(dialog.model.rows,('anderes','eigenwort'))

 def test_observed_zero_is_known_but_no_measurement_stays_blank(self):
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');store.record('Urlaub','Ferien',0)
   self.assertTrue(store.has_score('Urlaub','Ferien'));self.assertFalse(store.has_score('Urlaub','Reise'))
   self.assertTrue(TermsStore(store.path).has_score('Urlaub','Ferien'))
 def test_new_query_preview_edits_new_word_without_fetching_old_variant(self):
  from types import SimpleNamespace
  from unittest.mock import Mock
  from PySide6.QtCore import QThreadPool
  from PySide6.QtWidgets import QLineEdit,QLabel,QPushButton
  from document_search.ui.main.related_flow import RelatedFlow,RelatedControls
  from document_search.ui.main.state import SearchProgress
  from document_search.ui.main.tasks import TaskBus
  from document_search.ui.related_terms_panel import RelatedTermsPanel
  from document_search.search.expansion import SearchExpansionPlanner
  from document_search.search.nas_query import NasQuery
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');dictionary=Thesaurus(Path(folder)/'dict.txt');dictionary.lookup={'urlaub':['Ferien']}
   from dataclasses import replace
   from document_search.config.settings import Config
   from document_search.ui.main.runtime import Runtime
   runtime=Runtime(Config(),None,None,None,related=store,dictionary=dictionary)
   panel=RelatedTermsPanel();self.addCleanup(panel.deleteLater);self.addCleanup(panel.close);controls=RelatedControls(panel,SimpleNamespace(expand_check=Mock(isChecked=lambda:True),related_count=0),QPushButton(),SimpleNamespace(rows=[]),Mock(),SimpleNamespace(active=SimpleNamespace(query=NasQuery(text='Rechnung',expand=True))),QLineEdit('Urlaub'),QLabel())
   tasks=TaskBus(QThreadPool());flow=RelatedFlow(runtime,tasks,controls,SearchProgress());flow.preview_related();index=next(v.index for v in flow.preview_variants if v.related_word=='Ferien');flow.toggle_related_term(index,False)
   self.assertIsNone(store.choice('Urlaub','Ferien'))
   runtime.config=replace(runtime.config,remember_related_choices=True)
   flow.toggle_related_term(index,True)
   self.assertIs(store.choice('Urlaub','Ferien'),True)
   flow.toggle_related_term(index,False)
   self.assertIs(store.choice('Urlaub','Ferien'),False)
   self.assertFalse(store.entry('Rechnung')['excluded']);self.assertFalse(tasks.jobs)

 def test_own_term_accepts_the_binding_template_name_with_year(self):
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');store.add_word('ZOR');dictionary=Thesaurus(Path(folder)/'dict.txt');dictionary.lookup={};dialog=TermsDialog(store,dictionary);self.addCleanup(dialog.close);dialog.select('zor');dialog.new_term.setText('Zor 2001');dialog.add_term();self.assertEqual(store.entry('ZOR')['added'],['Zor 2001'])

 def test_summary_omits_zero_changes_and_origin_heading_fit(self):
  from document_search.ui.terms_dialog import word_summary
  from document_search.ui.theme import apply_theme
  from PySide6.QtCore import Qt
  with tempfile.TemporaryDirectory() as folder:
   store=TermsStore(Path(folder)/'terms.json');dictionary=Thesaurus(Path(folder)/'dict.txt');dictionary.lookup={'urlaub':['Ferien','Reise']}
   self.assertEqual(word_summary(store.entry('urlaub'),dictionary,'urlaub'),'Ferien, Reise')
   store.add('Urlaub','Auszeit');self.assertEqual(word_summary(store.entry('urlaub'),dictionary,'urlaub'),'1 hinzugefügt')
   store.exclude('Urlaub','Ferien',True);self.assertEqual(word_summary(store.entry('urlaub'),dictionary,'urlaub'),'1 hinzugefügt · 1 ausgeschlossen')
   dialog=TermsDialog(store,dictionary);self.addCleanup(dialog.close);dialog.select('urlaub');dialog.show();apply_theme(dialog);self.app.processEvents()
   self.assertFalse(dialog.table.showGrid())
   self.assertGreaterEqual(dialog.table.columnWidth(1),dialog.table.horizontalHeader().fontMetrics().horizontalAdvance('Treffer zuletzt')+16)
   # Auftrag 44 B: die Gruppe „Eigene Begriffe“ nennt die Herkunft; eigene Begriffe bleiben fett.
   row=next(i for i in range(dialog.table.rowCount()) if dialog.term_at(i)==('Auszeit','own'))
   self.assertTrue(dialog.table.item(row,0).font().bold())
   self.assertIn('Eigene Begriffe',[dialog.table.item(i,0).text().split('   ')[0] for i in range(dialog.table.rowCount()) if not dialog.term_at(i)[0]])
