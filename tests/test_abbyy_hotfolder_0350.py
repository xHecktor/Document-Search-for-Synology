"""Read-only synthetic Hot Folder tasks and the page account, no ABBYY required."""
from datetime import datetime,timedelta,timezone
import hashlib
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.errors import ConfigurationError
from document_search.ocr import abbyy_tasks as tasks
from document_search.ocr.abbyy_usage import Usage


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
    def test_quota_refuses_the_sum_and_retains_rolling_numbers_only(self):
        with self.assertRaisesRegex(ConfigurationError,'page reserve'):self.usage.reserve(3,2,self.event)
        self.assertEqual(self.usage.total(),0)
        stamp=self.usage.reserve(2,2,self.event);self.assertEqual(self.usage.total(),2)
        self.usage.settle(stamp,1);self.assertEqual(self.usage.total(),1)
        future=Usage(self.usage.root,now=lambda:datetime.now(timezone.utc)+timedelta(days=31));self.assertEqual(future.total(),0)

    def test_status_and_last_run_changes_do_not_invalidate_configuration_binding(self):
        confirmed=self.selector(self.config,self.event)[0].digest
        xml=task_xml(self.incoming,self.outgoing,status='scheduled').replace('<engineTask','<lastRunStartTime>synthetic</lastRunStartTime><engineTask')
        self.path.write_text(xml,encoding='utf-8')
        task,unused,unused_warn=self.selector(self.config,self.event)
        self.assertTrue(task.ready);self.assertEqual(task.digest,confirmed)

    def test_compression_notice_is_true_only_for_observed_lossy_values(self):
        for flags,jpeg,lossy in [('', '90',False),('PDFEOA_UseMRC','90',True),('', '45',True),('unknown','unknown',False)]:
            self.path.write_text(task_xml(self.incoming,self.outgoing,options=flags,jpegQuality=jpeg),encoding='utf-8')
            self.assertEqual(tasks.read_task(self.path).lossy,lossy)
