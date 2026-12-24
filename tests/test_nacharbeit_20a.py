"""Synthetic regressions for the review of 0.38.0."""
from contextlib import closing
import unittest
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont
from tests import test_auftrag14_ergebnisstatus as status_fixture
from document_search.i18n import using_region


class FooterRegressionTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_wrapped_counts_receive_their_height_at_column_spacing_boundaries(self):
  previous=QFont(self.app.font())
  try:
   for family in ('DejaVu Sans','Liberation Sans'):
    self.app.setFont(QFont(family,9))
    fixture=status_fixture.ResultStatusUiTests();fixture.app=self.app;fixture.setUp()
    try:
     w=fixture.configure();w.drive.running=False;w.update_load_controls()
     font=w.font();font.setPointSize(14);w.setFont(font)
     for widget in (w.result_status.summary,w.result_status.details_button,w.connection_button,w.transfers.button,w.results_heading):widget.setFont(font)
     for width in range(880,1030,2):
      w.resize(width,700);self.app.processEvents();w.set_connection_status('connected');self.app.processEvents()
      summary=w.result_status.summary
      self.assertGreaterEqual(summary.height(),summary.heightForWidth(summary.width()),(family,width,summary.width()))
    finally:fixture.tearDown()
  finally:self.app.setFont(previous)


class WordFormsReviewTests(unittest.TestCase):
 def test_expected_inflections_and_no_reported_nonsense(self):
  from document_search.search.related_terms import word_forms
  expected={'Haus':'Häuser','Strasse':'Strassen','Konto':'Konten','Datei':'Dateien','Vertrag':'Verträge','Rechnung':'Rechnungen','Kündigung':'Kündigungen','Impfung':'Impfungen','Versicherung':'Versicherungen','Arbeitsvertrag':'Arbeitsverträge','Brief':'Briefe','Lehrerin':'Lehrerinnen','Ergebnis':'Ergebnisse','Thema':'Themen'}
  forbidden={'Haüse','Hause','Hausen','Hauser','Hauss','Hauese','Müeller','Mueeller','Strässee','Strass','Straessee','Kontöe','Kontoee','Däteie','Daeteie','Vertragen','Vertrager','Ergebniße'}
  for word,form in expected.items():
   with self.subTest(word=word):
    forms=word_forms(word);self.assertIn(form,forms);self.assertLessEqual(len(forms),3);self.assertFalse(forbidden.intersection(forms),forms)
  self.assertEqual(word_forms('Mueller'),())
  self.assertEqual(word_forms('Haus')[0],'Häuser')
  self.assertTrue(all(form.casefold()!= 'rechnungen' for form in word_forms('Rechnung',filename=True)))
 def test_dictionary_filters_before_the_three_form_limit_and_accepts_spelling_equivalents(self):
  from document_search.search.related_terms import word_forms,Thesaurus
  from pathlib import Path
  import tempfile
  with tempfile.TemporaryDirectory() as folder:
   dictionary=Thesaurus(Path(folder)/'dictionary.txt')
   dictionary.lookup=dictionary.parse('Korb;Körbe\nHaus;Häuser\nMüller;Nachname\n')
   forms=word_forms('Korb',dictionary=dictionary)
   self.assertIn('Körbe',forms);self.assertIn('Koerbe',forms)
   self.assertNotIn('Körber',forms);self.assertNotIn('Körben',forms)
   self.assertEqual(word_forms('Mueller',dictionary=dictionary),('Müller',))
   self.assertEqual(word_forms('Datei',dictionary=dictionary),())


class ConnectionNoticeTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_disabled_search_is_painted_neutral_and_cached_rows_stay_visible_during_offline_and_recovery(self):
  from tests.main_parts_fixture import composition
  from document_search.ui.theme import apply_theme
  from document_search.search.models import SearchHit
  from PySide6.QtGui import QPalette,QColor
  from collections import Counter
  w=composition(self);w.search_input.setText('Rechnung')
  # This presentation-only test injects states independently of the valid
  # fixture session. Its periodic poll would legitimately restore Verbunden.
  w.keepalive_timer.stop()
  w.model.append_rows([(SearchHit('Alt.pdf','/Synthetisch/Alt.pdf','',False),None)])
  for dark in (False,True):
   palette=QPalette(w.palette());palette.setColor(QPalette.ColorRole.Window,QColor('#17212e' if dark else '#f3f5f8'));w.setPalette(palette);apply_theme(w)
   for state in ('signed_out','expired','offline'):
    with self.subTest(dark=dark,state=state):
     w.set_connection_status(state);w.prepare_query();self.app.processEvents()
     self.assertFalse(w.search_button.isEnabled());self.assertTrue(w.connection_notice.isVisible());self.assertTrue(w.tiles.stack.isVisible())
     self.assertIn('displayed results remain available',w.connection_notice.banner.text.text())
     self.assertNotEqual(w.result_status.summary.text(),state)
     image=w.search_button.grab().toImage();center=image.rect().center()
     self.assertNotEqual(image.pixelColor(center).name(),'#126b92')
     pixels=Counter(image.pixelColor(x,y).name() for x in range(image.width()//3,image.width()*2//3) for y in range(image.height()//4,image.height()*3//4))
     self.assertEqual(pixels.most_common(1)[0][0],'#17212e' if dark else '#f3f5f8')
  w.set_connection_status('connected');self.app.processEvents()
  self.assertFalse(w.connection_notice.isVisible());self.assertTrue(w.tiles.stack.isVisible());self.assertEqual(w.model.rowCount(),1)
  from unittest.mock import patch
  from tests.test_client import page,hit
  fixture_transport=w.service.client_factory(w.service.vault().session()).transport
  fixture_transport.responses=[page([hit('Neu.pdf')])]
  w.start_search()
  self.assertFalse(w.connection_notice.blocked);self.assertTrue(w.connection_notice.body_stack.isVisible())
  self.assertFalse(w.tiles.stack.isVisible());self.assertFalse(w.table.isVisible())

 def test_immediate_close_does_not_start_deferred_download_cleanup(self):
  from tests.main_parts_fixture import composition
  from unittest.mock import patch
  w=composition(self)
  with patch.object(w.drive,'action',wraps=w.drive.action) as action:
   w.close();self.app.processEvents()
   self.assertTrue(w.closing)
   self.assertNotIn('ablage_aufraeumen',[call.args[0] for call in action.call_args_list])


class SyntheticSearchCaptureTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_switch_counts_sentence_and_few_notice_use_real_workers(self):
  from tests.test_ui import UiTests
  from scripts.capture_synthetic import SyntheticTransport
  from document_search.ui.main.search_flow import SearchFlow
  fixture=UiTests();fixture.app=self.app;fixture.setUp();self.addCleanup(fixture.tearDown)
  w=fixture.window;transport=SyntheticTransport();fixture.transport.post=transport.post
  w._runtime.related.add('Rechnung','Beleg');w.expand_check.setChecked(True)
  fixture.search('Rechnung')
  # Teil M2/N2: der gemerkte Begriff „Beleg“ startet keine Zusatzsuche mehr (nur angehakt
  # im Menü des Wortes, als ODER); die Suche wird fertig statt auf Erweiterungen zu warten.
  self.assertEqual(w.model.rowCount(),32);self.assertFalse(w.search_flow_part.search_running())
  self.assertNotIn('Beleg',' '.join(str(request.get('keyword','')) for request in transport.requests))
  flow=w.search_flow_part;flow.maybe_probe_related=lambda:SearchFlow.maybe_probe_related(flow)
  w.expand_check.setChecked(False);fixture.search('Wartung')
  fixture.wait(lambda:w.few_notice.isVisible())
  # Teil M2, Punkt 4: keine Probesuche; Text und Link in der Zeile „Suchwörter“.
  from PySide6.QtTest import QTest
  requests=len(transport.requests);QTest.qWait(200)
  self.assertEqual(len(transport.requests),requests)
  self.assertEqual(w.search_bar.few_text.text(),'Only 2 result(s) ·')
  self.assertEqual(w.few_notice.text_value(),'Enable related terms')
  w.few_notice.clicked.emit()
  self.assertTrue(w.expand_check.isChecked());self.assertTrue(w.few_notice.isHidden())


class ObsoleteControlsTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_old_values_survive_without_creating_their_controls(self):
  from document_search.config.settings import Config
  from document_search.ui.dialogs import SettingsDialog
  config=Config(dsm_url='https://nas.example.invalid',username='synthetic',two_factor=True,default_mode='name',expand_default=True,spelling_enabled=False,suggest_few=False,session_minutes=7,dsm_idle_minutes=20,open_online_external_mb=83,result_view='tiles_medium',default_zoom='page',preview_default='right',info_visible=False,directories_first=True)
  dialog=SettingsDialog(config);self.addCleanup(dialog.close)
  for name in ('two_factor','mode','expand_default','suggest_few','session_minutes','dsm_idle_minutes','result_view','default_zoom','preview_default','info_visible','directories_first'):
   self.assertFalse(hasattr(dialog,name),name)
  result=dialog.collect()
  for name in ('two_factor','default_mode','expand_default','spelling_enabled','suggest_few','session_minutes','dsm_idle_minutes','result_view','default_zoom','preview_default','info_visible','directories_first'):
   self.assertEqual(getattr(result,name),getattr(config,name),name)
  self.assertFalse(hasattr(dialog, 'download_confirm_mb'))
  self.assertEqual(result.open_online_external_mb, 83)
  self.assertNotIn('Darstellung',[dialog.tabs.tabText(i) for i in range(dialog.tabs.count())])
 def test_reparent_then_hide_requires_a_documented_adapter_reason(self):
  import ast
  from pathlib import Path
  failures=[]
  root=Path(__file__).resolve().parents[1]/'document_search/ui'
  for path in root.rglob('*.py'):
   source=path.read_text(encoding='utf-8');lines=source.splitlines()
   for node in ast.walk(ast.parse(source)):
    for _,value in ast.iter_fields(node):
     if not isinstance(value,list):continue
     for first,second in zip(value,value[1:]):
      if not all(isinstance(x,ast.Expr) and isinstance(x.value,ast.Call) and isinstance(x.value.func,ast.Attribute) for x in (first,second)):continue
      a,b=first.value.func,second.value.func
      if a.attr=='setParent' and b.attr=='hide' and ast.dump(a.value)==ast.dump(b.value):
       reason='\n'.join(lines[max(0,first.lineno-3):first.lineno-1])
       if '# hidden-adapter: ' not in reason:failures.append(f'{path.name}:{first.lineno}')
  self.assertEqual(failures,[])


class DictionaryWordingTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_optional_dictionary_has_neutral_state_unknown_dates_and_direct_load_link(self):
  self.enterContext(using_region("de_DE"))
  from tests.main_parts_fixture import composition
  from document_search.ui.dialogs import SettingsDialog
  from unittest.mock import patch
  w=composition(self);dialog=SettingsDialog(w.config,w);self.addCleanup(dialog.close);dialog.show()
  table=dialog.extra_components;row=table.keys.index('dictionary')
  self.assertEqual(dialog.dictionary_status.word.text(),'Not loaded')
  self.assertEqual([table.table.item(row,col).text() for col in (1,2,3)],['–','–','Not loaded'])
  from PySide6.QtCore import Qt,QPoint
  from PySide6.QtTest import QTest
  dialog.tabs.set_page('search');self.app.processEvents();QTest.mouseClick(dialog.dictionary_load,Qt.MouseButton.LeftButton,pos=QPoint(8,dialog.dictionary_load.height()//2));self.assertEqual(dialog.tabs.widget(dialog.tabs.currentIndex()).property('pageKey'),'programs')
  from io import BytesIO
  from zipfile import ZipFile
  archive=BytesIO()
  with ZipFile(archive,'w') as files:
   files.writestr('OpenThesaurus.txt','Haus;Häuser\n')
   files.writestr('LICENSE.txt','Synthetischer Lizenztext')
  dictionary=w._runtime.dictionary;dictionary.install_zip(archive.getvalue())
  w.search_flow_part.dictionary_changed.emit();table.refresh()
  self.assertTrue(dialog.dictionary_status.word.text()=='Ready')
  self.assertEqual([table.table.item(row,col).text() for col in (1,2)],['–','–'])
  dictionary.install_zip(archive.getvalue(), source_date='2026-11-26')
  w.search_flow_part.dictionary_changed.emit();table.refresh()
  self.assertEqual([table.table.item(row,col).text() for col in (1,2)],['As of 26.11.2026'] * 2)
  self.assertFalse(dialog.dictionary_load.isHidden())


class AppDetailsReviewTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_running_app_is_ready_and_links_are_inside_common_form(self):
  from tests.main_parts_fixture import composition
  from document_search.ui.dialogs import SettingsDialog
  from document_search.ui.theme import STATE_ROLE
  from PySide6.QtCore import QPoint
  w=composition(self);dialog=SettingsDialog(w.config,w);self.addCleanup(dialog.close)
  dialog.tabs.set_page('programs');dialog.resize(1280,800);dialog.show();self.app.processEvents()
  table=dialog.extra_components;row=table.keys.index('synology');table.table.setCurrentCell(row,0)
  for state in (None,'current','available','offline','branch'):
   w.update_state=state;table.refresh();self.app.processEvents()
   self.assertEqual(table.table.item(row,3).text(),'Ready');self.assertEqual(table.table.item(row,3).data(STATE_ROLE),'ready')
   self.assertEqual(table.details.values['state'].text(),'Ready')
  links=(dialog.release,dialog.desktop_button,dialog.repository_link,dialog.licenses_link)
  from document_search.ui.kit import ButtonRow,Form
  self.assertTrue(all(isinstance(link.parentWidget(),ButtonRow) and dialog.app_links.isAncestorOf(link) for link in links))
  from document_search.ui.theme import LinkButton
  self.assertFalse(isinstance(dialog.desktop_button,LinkButton));self.assertFalse(isinstance(dialog.licenses_link,LinkButton))
  form=dialog.app_preferences.findChild(Form)
  self.assertIsNotNone(form.row_of(dialog.check_updates_on_start));self.assertIsNotNone(form.row_of(dialog.app_links))
  self.assertLess(dialog.check_updates_on_start.mapTo(form,QPoint()).y(),dialog.app_links.mapTo(form,QPoint()).y())
  self.assertFalse(hasattr(dialog,'update_install_button'))


class InternalOcrSpacingTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_active_form_height_returns_free_space_to_step_two(self):
  from document_search.ui.pdf_audit_dialog import PdfAuditDialog
  from PySide6.QtCore import QSettings
  from pathlib import Path
  import tempfile
  with tempfile.TemporaryDirectory() as folder:
   dialog=PdfAuditDialog(Path(folder)/'audit.sqlite',QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat));self.addCleanup(dialog.close)
   dialog.sections[0].set_expanded(False);dialog.sections[1].set_expanded(False);dialog.sections[2].set_expanded(True);dialog.ocr_route.setCurrentIndex(0)
   dialog.show()
   for width,height in ((1280,800),(1600,1000)):
    dialog.resize(width,height);self.app.processEvents()
    layout=dialog.internal_ocr.layout();row=dialog.ocr_button.parentWidget()
    previous=max(widget.y()+widget.height() for widget in (dialog.ocr_controls,dialog.ocr_options,dialog.whole_file_hint) if widget.isVisibleTo(dialog.internal_ocr))
    self.assertLessEqual(row.y()-previous,layout.spacing()+2)
    self.assertEqual(layout.stretch(layout.count()-1),0)
    self.assertLessEqual(dialog.ocr_stack.height(),dialog.internal_ocr.heightForWidth(dialog.workspace_scroll.viewport().width()-24)+2)


class ExportNamesReviewTests(unittest.TestCase):
 def test_free_name_and_collision_keep_their_abbyy_numbered_result_mapping(self):
  from document_search.ocr.exchange import ExchangeStore
  from document_search.pdf_audit.analyzer import analyze
  from tests.test_pdf_audit import fixture
  from pathlib import Path
  import tempfile,threading
  with tempfile.TemporaryDirectory() as folder, closing(ExchangeStore(Path(folder)/'app'/'exports.sqlite')) as store:
   root=Path(folder);(root/'source').mkdir();source=fixture(root/'source'/'Original.pdf','scan');event=threading.Event()
   jobs=[];names=[]
   for index in range(2):
    job=store.export((analyze(source),),root/'export',event,structure='flat',analyzer=lambda path,event:analyze(path))
    _,payload=store.job(job['id']);name=payload['entries'][0]['name'];names.append(name);jobs.append(job)
    if index==0:self.assertEqual(name,'Original.pdf')
    else:self.assertRegex(name,r'^Original \(SDS [0-9a-f]{8}\)\.pdf$')
   self.assertEqual((root/'export'/names[0]).read_bytes(),source.read_bytes())
   for job,name in zip(jobs,names):
    returned=root/'export'/(Path(name).stem+' (2).pdf');fixture(returned,'text')
    rows=store.inspect(job['id'],event,analyzer=lambda path,event:analyze(path))
    self.assertEqual(rows[0].status,'ready');self.assertEqual(rows[0].result,str(returned));self.assertEqual(rows[0].source,str(source))
 def test_case_insensitive_collision_never_overwrites_an_existing_file(self):
  from document_search.ocr.exchange import ExchangeStore
  from document_search.pdf_audit.analyzer import analyze
  from tests.test_pdf_audit import fixture
  from pathlib import Path
  import tempfile,threading
  with tempfile.TemporaryDirectory() as folder, closing(ExchangeStore(Path(folder)/'app'/'exports.sqlite')) as store:
   root=Path(folder);(root/'source').mkdir();source=fixture(root/'source'/'Original.pdf','scan');export=root/'export';export.mkdir()
   foreign=export/'ORIGINAL.PDF';foreign.write_bytes(b'synthetic foreign file')
   job=store.export((analyze(source),),export,threading.Event(),structure='flat',analyzer=lambda path,event:analyze(path))
   _,payload=store.job(job['id']);self.assertIn(' (SDS ',payload['entries'][0]['name']);self.assertEqual(foreign.read_bytes(),b'synthetic foreign file')


class RelatedFlowStructureTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_declared_inputs_counts_and_scheduling_work_without_a_main_window(self):
  from document_search.ui.main.related_flow import RelatedFlow,RelatedControls
  from document_search.ui.main.runtime import Runtime
  from document_search.ui.main.state import SearchProgress
  from document_search.ui.main.tasks import TaskBus
  from document_search.ui.related_terms_panel import RelatedTermsPanel
  from document_search.ui.results_model import ResultsModel,ResultsProxy
  from document_search.config.settings import Config
  from document_search.search.models import SearchHit
  from document_search.search.nas_query import NasQuery
  from document_search.search.related_terms import TermsStore
  from PySide6.QtWidgets import QLabel,QLineEdit,QPushButton
  from PySide6.QtCore import QThreadPool
  from types import SimpleNamespace
  from unittest.mock import Mock
  from pathlib import Path
  import tempfile
  with tempfile.TemporaryDirectory() as folder:
   config=Config();runtime=Runtime(config,None,Mock(),None,related=TermsStore(Path(folder)/'terms.json',config))
   runtime.related.add('Rechnung','Beleg')
   model=ResultsModel();proxy=ResultsProxy();proxy.setSourceModel(model);panel=RelatedTermsPanel()
   self.addCleanup(panel.deleteLater);self.addCleanup(panel.close)
   controls=RelatedControls(panel,SimpleNamespace(related_count=0,expand_check=__import__('unittest.mock',fromlist=['Mock']).Mock(isChecked=lambda:True)),QPushButton(),model,proxy,SimpleNamespace(active=None),QLineEdit('Rechnung'),QLabel())
   progress=SearchProgress();progress.query_context_id='synthetic'
   flow=RelatedFlow(runtime,TaskBus(QThreadPool()),controls,progress)
   query=NasQuery(text='Rechnung',expand=True)
   flow.prepare(query)
   self.assertEqual(len(progress.search_variants),1)
   flow.prepare_expansions(query,progress.query_generation)
   model.append_rows([(SearchHit('A.pdf','/Synthetisch/A.pdf','',False,variant_matches=(0,1)),None),(SearchHit('B.pdf','/Synthetisch/B.pdf','',False,variant_index=1,variant_matches=(1,)),None)])
   progress.fetched_variants.update((0,1))
   flow.refresh_related_panel();self.assertEqual(panel.checks[0][1].text(),'1');self.assertEqual(panel.checks[1][1].text(),'2')
   events=[];flow.schedule_requested.connect(lambda generation,offset:events.append((generation,offset)))
   self.assertTrue(flow.advance_variant());self.assertEqual(events,[(progress.query_generation,0)])
   self.assertEqual(progress.variant_index,2)
   runtime.service.search.assert_not_called()
  root=Path(__file__).resolve().parents[1]
  self.assertLessEqual(len((root/'document_search/ui/main/search_flow.py').read_text(encoding='utf-8').splitlines()),850)
  self.assertNotIn('MainWindow',(root/'document_search/ui/main/related_flow.py').read_text(encoding='utf-8'))


class ServiceCloseReviewTests(unittest.TestCase):
 def test_close_cleans_the_used_store_without_reopening_an_account(self):
  from document_search.search.service import DocumentService
  from document_search.config.settings import Config
  from unittest.mock import Mock
  used=Mock()
  service=DocumentService(Config(),download_store=used)
  service.storage=Mock(side_effect=AssertionError('Exit must not validate unsaved connection settings'))
  service.close()
  used.cleanup.assert_called_once_with(closing=True)
  service.storage.assert_not_called()


class DeferredThreadReviewTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_repeated_finished_threads_keep_wrappers_until_deferred_deletion(self):
  from PySide6.QtCore import QThread,QObject,Slot,QEvent
  from PySide6.QtTest import QTest
  from shiboken6 import isValid
  from document_search.ui.workers import retire_thread,_retiring_threads
  class EmptyThread(QThread):
   def run(self):pass
  class Receiver(QObject):
   @Slot()
   def finished(self):retire_thread(self.sender())
  receiver=Receiver()
  for _ in range(30):
   worker=EmptyThread(receiver);worker.finished.connect(receiver.finished);worker.start()
   self.assertTrue(worker.wait(3000))
   self.app.processEvents()
   self.app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
   self.assertFalse(isValid(worker))
   self.assertFalse(_retiring_threads)
