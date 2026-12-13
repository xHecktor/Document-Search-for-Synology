"""Read-only task fixtures and per-setting states for both shared forms."""
from pathlib import Path
from dataclasses import replace
import tempfile,threading,unittest
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET
from PySide6.QtWidgets import QApplication
from document_search.ocr.abbyy_tasks import read_task,task_details

FIXTURE=Path(__file__).parent/'fixtures/abbyy/SDS-Test.hft'
class AbbyyTaskFormTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def modified(self,tag,key,value):
  root=ET.fromstring(FIXTURE.read_bytes());nodes=[n for n in root.iter() if n.tag.rsplit('}',1)[-1]==tag]
  if tag=='hfTask':nodes=[root]
  if tag=='pdfOptions':nodes=[n for n in nodes if n.get('exportMode')=='BPEM_ImageOnText'][-1:]
  nodes[0].set(key,value)
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'synthetic.xml';path.write_bytes(ET.tostring(root));return read_task(path)
 def test_every_required_row_and_fixture_languages_are_shown(self):
  from document_search.ui.abbyy_task_form import AbbyyTaskForm
  task=read_task(FIXTURE);rows=task_details(task,used=4700,reserve=4500,replacing=True)
  self.assertEqual([row.key for row in rows],['task','input','output','startType','processSubfolders','fileSplitMode','format','exportName','postProcessAction','languages','compression','quota'])
  self.assertIn('German',rows[9].value);self.assertIn('English',rows[9].value);self.assertEqual(rows[-1].state,'warning');self.assertEqual(rows[-2].state,'warning')
  form=AbbyyTaskForm();self.addCleanup(form.close);form.present(task,used=4700,reserve=4500,replacing=True);self.assertEqual(form.rows,rows)
 def test_setting_errors_and_advisories_have_distinct_per_row_states(self):
  for tag,key,value,row,state in [('addImages','folderPath','',1,'error'),('step','savePath','',2,'error'),('hfTask','startType','daily',3,'warning'),('addImages','processSubfolders','true',4,'warning'),('engineTask','fileSplitMode','allInOne',5,'warning'),('pdfOptions','exportMode','BPEM_TextOnly',6,'error'),('step','exportName','changed',7,'warning'),('postProcessing','postProcessAction','move',8,'neutral')]:
   with self.subTest(key=key):
    task=self.modified(tag,key,value);rows=task_details(task);self.assertEqual(rows[row].state,state)
    self.assertEqual(task.ready,state!='error')
 def test_program_state_uses_ready_or_first_error_and_never_manual_editing(self):
  from document_search.ocr.abbyy import AbbyyProvider,AbbyyCapabilities
  from document_search.config.settings import Config
  task=read_task(FIXTURE);provider=AbbyyProvider(Config())
  with patch.object(provider,'capabilities',return_value=AbbyyCapabilities('14','synthetic.exe','hotfolder.exe',True)),patch('document_search.ocr.abbyy_tasks.selected',return_value=(task,(task,),())),patch('document_search.ocr.abbyy_usage.Usage',return_value=SimpleNamespace(total=lambda:0)):
   self.assertEqual(provider.probe(threading.Event()).state,'ready')
  bad=replace(task,problems=('Synthetic input problem',))
  with patch.object(provider,'capabilities',return_value=AbbyyCapabilities('14','synthetic.exe','hotfolder.exe',True)),patch('document_search.ocr.abbyy_tasks.selected',return_value=(bad,(bad,),())),patch('document_search.ocr.abbyy_usage.Usage',return_value=SimpleNamespace(total=lambda:0)):
   info=provider.probe(threading.Event());self.assertEqual((info.state,info.status),('mismatch','Does not fit (1)'));self.assertTrue(info.message.startswith('Synthetic input problem'))
