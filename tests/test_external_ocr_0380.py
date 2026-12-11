"""Generated PDFs only; automatic matching, guards and owned-file cleanup."""
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from dataclasses import replace
from document_search.ocr.exchange import ExchangeStore
from document_search.pdf_audit.analyzer import analyze
from document_search.config.settings import Config
from tests.test_pdf_audit import fixture

class ExternalOcrTests(unittest.TestCase):
 def setUp(self):
  temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup);self.root=Path(temporary.name);self.event=threading.Event()
  self.store=ExchangeStore(self.root/'app'/'external.sqlite');self.addCleanup(self.store.close)
 def export(self,name='Synthetic.pdf',**kwargs):
  source=fixture(self.root/name,'scan');job=self.store.export((analyze(source),),self.root/'export',self.event,structure='flat',analyzer=lambda path,event:analyze(path),**kwargs)
  return source,job
 def inspect(self,job):return self.store.inspect(job['id'],self.event,analyzer=lambda path,event:analyze(path))
 def test_same_folder_unchanged_is_waiting_replaced_copy_is_ready(self):
  source,job=self.export();self.assertEqual(self.inspect(job)[0].status,'unchanged')
  fixture(Path(job['root'])/source.name,'text');self.assertEqual(self.inspect(job)[0].status,'ready')
 def test_default_suffixes_and_case_are_matched_in_priority_order(self):
  for suffix in ['_OCR','-OCR',' OCR',' (2)']:
   with self.subTest(suffix=suffix):
    source,job=self.export('S'+str(len(self.store.jobs()))+'.pdf');root=Path(job['root'])
    fixture(root/(source.stem+suffix+'.PDF'),'text');row=self.inspect(job)[0]
    self.assertEqual(row.status,'ready');self.assertTrue(row.result.endswith(suffix+'.PDF'))
 def test_all_exports_keep_their_result_folder_and_cleanup_only_owned_files(self):
  out=self.root/'results';out.mkdir();source,job=self.export(result_directory=out)
  fixture(out/'Synthetic_OCR.pdf','text');foreign=out/'unrelated.txt';foreign.write_text('keep', encoding='utf-8')
  outputs=self.store.import_results(job['id'],self.event,analyzer=lambda path,event:analyze(path))
  self.assertEqual(outputs[0].status,'created',outputs[0].message)
  self.assertTrue((self.root/'Synthetic_OCR.pdf').exists());self.assertTrue(foreign.exists());self.assertTrue(out.is_dir());self.assertTrue(Path(job['root']).is_dir())
  self.assertFalse((out/'Synthetic_OCR.pdf').exists());self.assertFalse((Path(job['root'])/'Synthetic.pdf').exists());self.assertEqual(self.store.jobs(),())
 def test_changed_original_and_wrong_page_count_never_import(self):
  source,job=self.export();fixture(Path(job['root'])/source.name,'mixed')
  self.assertEqual(self.inspect(job)[0].status,'error')
  fixture(Path(job['root'])/source.name,'text');fixture(source,'text');before=source.read_bytes()
  self.assertEqual(self.inspect(job)[0].status,'conflict')
  self.assertEqual(self.store.import_results(job['id'],self.event,analyzer=lambda path,event:analyze(path)),());self.assertEqual(source.read_bytes(),before)
 def test_each_placement_writes_the_path_shown_by_the_shared_example(self):
  from document_search.ocr.placement import target_path
  for mode in ('adjacent','subfolder','folder','replace'):
   with self.subTest(mode=mode):
    (self.root/mode/'Steuer').mkdir(parents=True)
    source=fixture(self.root/mode/'Steuer'/'Rechnung.pdf','scan')
    base=source.parent.parent
    job=self.store.export((analyze(source),),self.root/('handoff-'+mode),self.event,roots=(str(base),),analyzer=lambda path,event:analyze(path))
    fixture(Path(job['root'])/mode/'Steuer'/'Rechnung.pdf','text')
    config=Config(ocr_placement=mode,ocr_destination_directory=str(self.root/'Ablage'),ocr_preserve_structure=True)
    expected=target_path(source,config,roots=(str(base),))
    output=self.store.import_results(job['id'],self.event,placement=config,replace_source=mode=='replace',recycle_original=False,analyzer=lambda path,event:analyze(path))[0]
    self.assertEqual(output.status,'replaced' if mode=='replace' else 'created',output.message)
    self.assertEqual(Path(output.output),expected)
    self.assertEqual(analyze(expected).status,'text')
 def test_replacement_uses_disposal_option_and_migrates_abbyy(self):
  source,job=self.export();fixture(Path(job['root'])/source.name,'text')
  original=source.read_bytes()
  with patch('document_search.ocr.recycle.availability',return_value=(True,'Synthetic trash')), patch('document_search.ocr.recycle.recycle_original') as recycler:
   output=self.store.import_results(job['id'],self.event,replace_source=True,recycle_original=False,analyzer=lambda path,event:analyze(path))[0]
   recycler.assert_not_called()
  self.assertEqual(output.status,'replaced',output.message);self.assertEqual(analyze(source).status,'text');self.assertEqual(Path(output.backup).read_bytes(),original);self.assertEqual(list(source.parent.glob('*.bak')),[Path(output.backup)])
  self.assertEqual(Config.from_settings({'ocr_engine':'abbyy'}).ocr_engine,'auto')
  from document_search.ocr.engines import CHOICES,ENGINES
  self.assertNotIn('abbyy',ENGINES);self.assertNotIn('abbyy',dict((key,title) for title,key in CHOICES))
 def test_export_collisions_do_not_overwrite_or_leak_manifest_into_hotfolder(self):
  source,job=self.export();before=(Path(job['root'])/source.name).read_bytes()
  another=self.store.export((analyze(source),),Path(job['root']),self.event,structure='flat',analyzer=lambda path,event:analyze(path))
  self.assertEqual((Path(job['root'])/source.name).read_bytes(),before)
  self.assertEqual(len(list(Path(job['root']).glob('*.pdf'))),2)
  self.assertEqual(list(Path(job['root']).glob('*.json')),[])

class ExternalUiTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  from PySide6.QtWidgets import QApplication
  cls.app=QApplication.instance() or QApplication([])
 def wait(self,predicate):
  from PySide6.QtTest import QTest
  end=time.monotonic()+15
  while not predicate() and time.monotonic()<end:self.app.processEvents();QTest.qWait(10)
  self.assertTrue(predicate())
 def test_polling_finds_results_from_all_jobs_without_a_check_button(self):
  from PySide6.QtCore import QSettings
  from document_search.ui.pdf_audit_dialog import PdfAuditDialog
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=fixture(root/'Synthetic.pdf','scan')
   dialog=PdfAuditDialog(root/'app'/'audit.sqlite',QSettings(str(root/'layout.ini'),QSettings.Format.IniFormat));dialog.show()
   self.addCleanup(dialog.close);panel=dialog.exchange;panel.folder.setText(str(root/'export'));dialog.ocr_route.setCurrentIndex(1)
   self.wait(lambda:dialog.worker is None and panel.poll_worker is None)
   dialog.model.add(analyze(source));dialog.model.change_marks((str(source),),True)
   panel.export();self.wait(lambda:dialog.worker is None and len(panel.jobs)==1 and panel.poll_worker is None)
   fixture(root/'export'/'Synthetic_OCR.pdf','text');panel.poll();self.wait(lambda:panel.poll_worker is None and bool(panel.rows) and panel.rows[0].status=='ready')
   self.assertFalse(hasattr(panel,'inspect_button'));self.assertFalse(hasattr(panel,'finish_button'));self.assertFalse(hasattr(panel,'job_list'))
   panel.import_results();self.wait(lambda:dialog.worker is None and panel.poll_worker is None)
   self.assertTrue((root/'Synthetic_OCR.pdf').exists());self.assertEqual(panel.jobs,())
   panel.stop_polling();self.wait(lambda:panel.poll_worker is None);dialog.close()
