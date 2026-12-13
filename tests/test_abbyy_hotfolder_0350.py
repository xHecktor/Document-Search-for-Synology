"""Read-only synthetic HFTs and one-tick Hot Folder double, no ABBYY required."""
from dataclasses import replace
from datetime import datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.errors import ConfigurationError,UserCancelled
from document_search.ocr import abbyy_tasks as tasks
from document_search.ocr.abbyy_batch import Batch
from document_search.ocr.abbyy_usage import Usage
from document_search.ocr.engines import resolve
from document_search.ocr.discovery import OcrToolchain
from document_search.pdf_audit.analyzer import analyze
from document_search.self_test import portable_pdf
from tests.ocr_fixtures import pdf


def task_xml(incoming,outgoing,**changes):
    root=ET.Element('{'+tasks.NAMESPACE+'}hfTask',name='Synthetische Aufgabe',startType='everyMinute',status='ended')
    engine=ET.SubElement(root,'engineTask',fileSplitMode='documentOnFile')
    ET.SubElement(engine,'addImages',folderType='local',folderPath=str(incoming),processSubfolders='false')
    saves=ET.SubElement(engine,'saveStepsCollection')
    step=ET.SubElement(saves,'step',exportFormat='pdf',exportOptionsModification='PdfSearchable',exportName='[F]',savePath=str(outgoing))
    options=ET.SubElement(step,'exportOptions')
    pdf_options=ET.SubElement(options,'pdfOptions',exportMode='BPEM_ImageOnText',options='PDFEOA_UseMRC')
    ET.SubElement(pdf_options,'pictureOptions',jpegQuality='45')
    ET.SubElement(engine,'postProcessing',postProcessAction='nothing')
    for key,value in changes.items():
        for node in root.iter():
            if key in node.attrib:node.set(key,value)
    return ET.tostring(root,encoding='unicode')


class HotFolderDouble(threading.Thread):
    def __init__(self,incoming,outgoing,*,action='success',pages=1,include_paths=True):
        super().__init__(daemon=True);self.incoming,self.outgoing=incoming,outgoing
        self.action,self.pages,self.include_paths=action,pages,include_paths
        self.tick=threading.Event();self.done=threading.Event();self.seen=[];self.error=None
    def run(self):
        try:
            if not self.tick.wait(3):return
            self.seen=list(self.incoming.glob('sds-*.pdf'))
            for path in self.seen:
                if self.action=='error':continue
                target=self.outgoing/(path.stem+(' (2)' if self.action=='duplicate' else '')+'.pdf')
                if self.action=='damaged':target.write_bytes(b'broken')
                elif self.pages==1:target.write_bytes(portable_pdf())
                else:
                    from pypdf import PdfReader,PdfWriter
                    import io
                    w=PdfWriter()
                    for i in range(self.pages):w.add_page(PdfReader(io.BytesIO(portable_pdf())).pages[0])
                    with target.open('wb') as stream:w.write(stream)
            lines=['','==============================','EINGABEORDNER:  '+str(self.incoming),
                   'AUSGABEORDNER:  '+str(self.outgoing),'------------------------------',
                   '29.10.2026, 10:40:00    Wird ausgeführt...']
            if self.include_paths:
                lines.extend('29.10.2026, 10:40:01    '+('Fehler: Das Bilddateiformat wurde nicht erkannt: '+str(path) if self.action=='error' else 'Warnung ('+str(path)+', Seite 0): Synthetische Bildauflösung.') for path in self.seen)
            lines.extend(['29.10.2026, 10:40:05    Abgeschlossen.','------------------------------',
                          'Verarbeitete Seiten:    '+str(0 if self.action=='error' else len(self.seen)*self.pages)+'.',
                          '==============================',''])
            text='\r\n'.join(lines)
            (self.outgoing/'Hot Folder Log_synthetisch.txt').write_bytes(text.encode('utf-16'))
        except Exception as error:self.error=error
        finally:self.done.set()


class AbbyyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.incoming=self.root/'incoming';self.outgoing=self.root/'outgoing';self.taskdir=self.root/'tasks'
        for path in (self.incoming,self.outgoing,self.taskdir):path.mkdir()
        self.path=self.taskdir/'synthetic.xml';self.path.write_bytes(task_xml(self.incoming,self.outgoing).encode('utf-16'))
        self.config=Config(abbyy_task_name='Synthetische Aufgabe',ocr_engine='abbyy')
        self.event=threading.Event();self.clock=0.;self.stages=[];self.usage=Usage(self.root/'usage')
        self._enumeration=patch.object(tasks,'tasks',side_effect=lambda *args,**kwargs:tuple(tasks.read_task(path) for path in sorted(self.taskdir.glob('*.xml'))))
        self._enumeration.start();self.addCleanup(self._enumeration.stop)
        self.selector=lambda config,event:tasks.selected(config,event,directory=self.taskdir,is_running=lambda event:True)
        self.selector(self.config,self.event)
    def jobs(self,count=1):
        result=[]
        for i in range(count):
            path=self.root/f'input-{i}.pdf';path.write_bytes(portable_pdf())
            result.append(dict(key=str(path),input=path,output=self.root/f'collected-{i}.pdf',pages=1))
        return result
    def batch(self,worker=None,hook=None):
        def wait(seconds):
            self.clock+=1
            if hook:hook()
            if worker and not worker.tick.is_set():worker.tick.set();self.assertTrue(worker.done.wait(3));self.assertIsNone(worker.error)
        return Batch(self.config,self.event,self.stages.append,selector=self.selector,usage=self.usage,clock=lambda:self.clock,wait=wait)
    def double(self,**options):
        worker=HotFolderDouble(self.incoming,self.outgoing,**options);worker.start();self.addCleanup(lambda:(worker.tick.set(),worker.join(3)))
        return worker
    def test_valid_encodings_and_unreliable_saved_status_do_not_modify_task(self):
        for encoding in ('utf-16','utf-8'):
            self.path.write_bytes(task_xml(self.incoming,self.outgoing).encode(encoding));before=(self.path.stat().st_mtime_ns,hashlib.sha256(self.path.read_bytes()).hexdigest())
            task,all_tasks,warnings=self.selector(self.config,self.event)
            self.assertTrue(task.ready);self.assertTrue(task.lossy);self.assertEqual(task.jpeg,45);self.assertEqual(warnings,())
            self.assertEqual(before,(self.path.stat().st_mtime_ns,hashlib.sha256(self.path.read_bytes()).hexdigest()))
    def test_corrupt_nonselected_files_are_disabled_warned_and_unchanged(self):
        payloads=[b'',b'\0'*40,b'<broken',b'<wrong/>',task_xml(self.incoming,self.outgoing).replace('saveStepsCollection','unknown').encode(),b'<!DOCTYPE hfTask [<!ENTITY x "a">]><hfTask/>']
        for i,data in enumerate(payloads):(self.taskdir/f'bad-{i}.xml').write_bytes(data)
        before={p:(p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest()) for p in self.taskdir.iterdir()}
        task,all_tasks,warnings=self.selector(self.config,self.event)
        self.assertTrue(task.ready);self.assertEqual(sum(not t.valid for t in all_tasks),len(payloads));self.assertEqual(len(warnings),len(payloads))
        self.assertEqual(before,{p:(p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest()) for p in before})
    def test_each_unknown_mandatory_value_is_reported_not_assumed_valid(self):
        fields=('startType','folderType','processSubfolders','fileSplitMode','exportFormat','exportOptionsModification','exportMode','exportName','postProcessAction')
        for key in fields:
            with self.subTest(key=key):
                self.path.write_text(task_xml(self.incoming,self.outgoing,**{key:'unknown'}),encoding='utf-8')
                task,unused,unused_warn=self.selector(self.config,self.event)
                self.assertTrue(task.ready)
                if key!='postProcessAction':self.assertTrue(task.warnings)
                self.assertFalse(task.problems)
    def test_missing_process_write_rights_and_nested_output_prevent_readiness(self):
        task=tasks.read_task(self.path)
        self.assertIn('HotFolder.exe is not running',tasks.check_task(task,self.event,is_running=lambda event:False).problems)
        with patch.object(tasks,'writable',side_effect=PermissionError()):
            checked=tasks.check_task(task,self.event,is_running=lambda event:True)
            self.assertEqual(sum('readable and writable' in p for p in checked.problems),2)
        nested=self.incoming/'output';nested.mkdir()
        self.path.write_text(task_xml(self.incoming,nested),encoding='utf-8')
        self.assertFalse(self.selector(self.config,self.event)[0].ready)
    def test_success_collects_and_cleans_only_own_files_and_accounts_log(self):
        foreign_in=self.incoming/'foreign.txt';foreign_out=self.outgoing/'foreign.txt'
        foreign_in.write_bytes(b'foreign');foreign_out.write_bytes(b'foreign')
        jobs=self.jobs();worker=self.double();result=self.batch(worker).run(jobs)
        self.assertEqual(list(result.values()),[None]);self.assertTrue(Path(jobs[0]['output']).is_file());self.assertEqual(self.usage.total(),1)
        self.assertEqual(foreign_in.read_bytes(),b'foreign');self.assertEqual(foreign_out.read_bytes(),b'foreign')
        self.assertFalse(list(self.incoming.glob('sds-*')));self.assertFalse(list(self.outgoing.glob('sds-*')))
        data=json.loads((self.usage.root/'abbyy-usage.json').read_text(encoding='utf-8'));self.assertTrue(all(set(e)=={'time','pages'} for e in data['entries']))
        self.assertTrue(self.path.exists())
    def test_three_files_are_handed_off_together_in_one_tick(self):
        jobs=self.jobs(3);worker=self.double();result=self.batch(worker).run(jobs)
        self.assertEqual(len(worker.seen),3);self.assertTrue(all(value is None for value in result.values()));self.assertEqual(self.usage.total(),3)
        self.assertTrue(all(Path(job['output']).is_file() for job in jobs))
    def test_summary_only_log_in_empty_private_scope_is_accounted(self):
        jobs=self.jobs();worker=self.double(include_paths=False)
        self.batch(worker).run(jobs);self.assertEqual(self.usage.total(),1);self.assertFalse(list(self.outgoing.glob('Hot Folder Log*')))
    def test_explicit_error_log_never_publishes_and_reports_cause(self):
        jobs=self.jobs();worker=self.double(action='error');result=self.batch(worker).run(jobs)
        self.assertIn('Das Bilddateiformat wurde nicht erkannt',str(next(iter(result.values()))));self.assertFalse(Path(jobs[0]['output']).exists());self.assertEqual(self.usage.total(),0)
    def test_duplicate_damaged_and_wrong_page_count_are_not_collected(self):
        for action,pages in [('duplicate',1),('damaged',1),('success',2)]:
            before=self.usage.total()
            jobs=self.jobs();worker=self.double(action=action,pages=pages);result=self.batch(worker).run(jobs)
            self.assertEqual(self.usage.total(),before+pages)
            self.assertIsInstance(next(iter(result.values())),ConfigurationError);self.assertFalse(Path(jobs[0]['output']).exists())
            self.assertFalse(list(self.outgoing.glob('sds-*')))
    def test_not_picked_and_timeout_cleanup_and_never_claim_success(self):
        result=self.batch().run(self.jobs());self.assertIn('did not pick up',str(next(iter(result.values()))));self.assertGreaterEqual(self.clock,150)
        self.assertFalse(list(self.incoming.glob('sds-*')))
        self.clock=0
        def log():
            if self.clock==1:(self.outgoing/'Hot Folder Log_foreign.txt').write_text('foreign',encoding='utf-8')
        result=self.batch(hook=log).run(self.jobs());self.assertIn('time limit',str(next(iter(result.values()))))
        self.assertTrue((self.outgoing/'Hot Folder Log_foreign.txt').exists())
    def test_cancel_before_and_after_tick_keeps_no_own_results(self):
        self.event.set()
        with self.assertRaises(UserCancelled):self.batch().run(self.jobs())
        self.assertFalse(list(self.incoming.glob('sds-*')))
        self.event.clear();worker=self.double();jobs=self.jobs()
        def cancel():
            if worker.done.is_set():self.event.set()
        result=self.batch(worker,hook=cancel).run(jobs)
        self.assertIsInstance(next(iter(result.values())),UserCancelled);self.assertFalse(Path(jobs[0]['output']).exists());self.assertFalse(list(self.outgoing.glob('sds-*')))
    def test_quota_refuses_sum_before_any_handoff_and_retains_rolling_numbers_only(self):
        self.config=replace(self.config,abbyy_page_reserve=2)
        with self.assertRaisesRegex(ConfigurationError,'page reserve'):self.batch().run(self.jobs(3))
        self.assertFalse(list(self.incoming.glob('sds-*')))
        stamp=self.usage.reserve(2,2,self.event);self.assertEqual(self.usage.total(),2)
        self.usage.settle(stamp,1);self.assertEqual(self.usage.total(),1)
        future=Usage(self.usage.root,now=lambda:datetime.now(timezone.utc)+timedelta(days=31));self.assertEqual(future.total(),0)
    def test_recheck_changed_task_prevents_handoff(self):
        original=self.selector;calls=0
        def changed(config,event):
            nonlocal calls
            calls+=1
            if calls==2:self.path.write_text(task_xml(self.incoming,self.outgoing,processSubfolders='true'),encoding='utf-8')
            return original(config,event)
        batch=self.batch();batch.selector=changed
        with self.assertRaisesRegex(ConfigurationError,'changed'):batch.run(self.jobs())
        self.assertFalse(list(self.incoming.glob('sds-*')));self.assertEqual(self.usage.total(),0)
    def test_changed_compression_after_confirmation_prevents_any_handoff(self):
        confirmed=self.selector(self.config,self.event)[0].digest
        self.path.write_text(task_xml(self.incoming,self.outgoing,jpegQuality='90',options=''),encoding='utf-8')
        batch=self.batch();batch.expected_digest=confirmed
        with self.assertRaisesRegex(ConfigurationError,'changed since the confirmation'):batch.run(self.jobs())
        self.assertFalse(list(self.incoming.glob('sds-*')));self.assertEqual(self.usage.total(),0)

    def test_status_and_last_run_changes_do_not_invalidate_configuration_binding(self):
        confirmed=self.selector(self.config,self.event)[0].digest
        xml=task_xml(self.incoming,self.outgoing,status='scheduled').replace('<engineTask','<lastRunStartTime>synthetic</lastRunStartTime><engineTask')
        self.path.write_text(xml,encoding='utf-8')
        task,unused,unused_warn=self.selector(self.config,self.event)
        self.assertTrue(task.ready);self.assertEqual(task.digest,confirmed)

    def test_application_never_writes_renames_or_removes_hft(self):
        jobs=self.jobs();worker=self.double();before=self.path.read_bytes()
        original_open=Path.open;original_unlink=Path.unlink
        import os
        original_replace=os.replace
        def guarded_open(path,mode='r',*args,**kwargs):
            if path.suffix.casefold()=='.hft':self.assertFalse(any(c in mode for c in 'wax+'))
            return original_open(path,mode,*args,**kwargs)
        def guarded_unlink(path,*args,**kwargs):
            self.assertNotEqual(path.suffix.casefold(),'.hft');return original_unlink(path,*args,**kwargs)
        def guarded_replace(source,target):
            self.assertNotEqual(Path(source).suffix.casefold(),'.hft');self.assertNotEqual(Path(target).suffix.casefold(),'.hft');return original_replace(source,target)
        with patch.object(Path,'open',guarded_open),patch.object(Path,'unlink',guarded_unlink),patch('os.replace',guarded_replace):
            self.batch(worker).run(jobs)
        self.assertEqual(self.path.read_bytes(),before)

    def test_compression_notice_is_true_only_for_observed_lossy_values(self):
        for flags,jpeg,lossy in [('', '90',False),('PDFEOA_UseMRC','90',True),('', '45',True),('unknown','unknown',False)]:
            self.path.write_text(task_xml(self.incoming,self.outgoing,options=flags,jpegQuality=jpeg),encoding='utf-8')
            self.assertEqual(tasks.read_task(self.path).lossy,lossy)
