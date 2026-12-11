import ast,json,subprocess,tempfile,threading,tokenize,unittest
from pathlib import Path
from unittest.mock import patch,Mock
from document_search import console_process,diagnostics

# These explicit launches have a user interface; console launches have no exception.
GUI_LAUNCHES={'installation_scope.py':'application_installer','external.py':'manual_program','drive/explorer.py':'explorer','drive/windows_files.py':'browser','drive/browser_profiles.py':'dsm_browser'}

class ConsoleProcessTests(unittest.TestCase):
 def test_windows_always_adds_hidden_flag_and_keeps_existing_flags(self):
  with patch.object(console_process.os,'name','nt'),patch.object(subprocess,'Popen') as spawn,patch.object(diagnostics,'event') as event:
   console_process.popen(['C:/synthetic/tool.exe','private argument'],purpose='test_probe',creationflags=512)
   self.assertEqual(spawn.call_args.kwargs['creationflags'],512|console_process.CREATE_NO_WINDOW)
   self.assertEqual(event.call_args.kwargs,dict(program='tool.exe',purpose='test_probe',hidden=True))
 def test_gui_launch_preserves_visibility_and_posix_has_no_windows_flags(self):
  with patch.object(console_process.os,'name','nt'),patch.object(subprocess,'Popen') as spawn:
   console_process.popen(['installer.exe'],purpose='application_installer',gui=True);self.assertNotIn('creationflags',spawn.call_args.kwargs)
  with patch.object(console_process.os,'name','posix'),patch.object(subprocess,'run') as run:
   console_process.run(['synthetic'],purpose='test_probe');self.assertNotIn('creationflags',run.call_args.kwargs)
 def test_no_direct_console_launches_and_only_explicit_gui_exceptions(self):
  root=Path(__file__).resolve().parents[1]/'document_search';seen={}
  for path in root.rglob('*.py'):
   if path.name=='console_process.py':continue
   with tokenize.open(path) as source:
    tree = ast.parse(source.read(), filename=str(path))
   for node in ast.walk(tree):
    if not isinstance(node,ast.Call) or not isinstance(node.func,ast.Attribute) or not isinstance(node.func.value,ast.Name):continue
    self.assertFalse(node.func.value.id=='subprocess' and node.func.attr in {'Popen','run','call','check_output'},f'{path}:{node.lineno}')
    if node.func.value.id=='console_process':
     gui=next((kw.value for kw in node.keywords if kw.arg=='gui'),None)
     if isinstance(gui,ast.Constant) and gui.value is True:
      reason=next(kw.value.value for kw in node.keywords if kw.arg=='purpose');seen[path.relative_to(root).as_posix()]=reason
     elif gui is not None:self.assertEqual(path.name,'tool_processes.py')
  self.assertEqual(seen,GUI_LAUNCHES)
  for name in ('bootstrap.py','launch.pyw'):
   path=root.parent/'scripts'/name
   with tokenize.open(path) as source:
    tree = ast.parse(source.read(), filename=str(path))
   self.assertFalse(any(isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and isinstance(node.func.value,ast.Name) and node.func.value.id=='subprocess' and node.func.attr in {'Popen','run','call','check_output'} for node in ast.walk(tree)))
 def test_ocr_worker_command_uses_the_same_boundary(self):
  from document_search.ocr import worker
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);job=root/'job.json';result=root/'result.json';job.write_text(json.dumps(dict(command=['synthetic-ocr'],directory=folder,tesseract='',tessdata='',ghostscript='')), encoding='utf-8')
   with patch.object(worker,'prepare_external_loader'),patch.object(worker,'limit_memory',return_value=True),patch.object(worker,'environment',return_value={}),patch.object(console_process,'run',return_value=Mock(returncode=0)) as run:
    worker.run_job(job,result);self.assertEqual(run.call_args.kwargs['purpose'],'ocr_engine');self.assertEqual(json.loads(result.read_text(encoding='utf-8'))['code'],0)
