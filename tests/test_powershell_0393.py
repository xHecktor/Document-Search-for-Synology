"""No Windows install: separate real process streams and injected trust results."""
import base64,hashlib,json,subprocess,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from document_search.powershell import command,run_powershell,json_result,redact_error
from document_search.ghostscript_release import verify_signature
from document_search.errors import ConfigurationError,UserCancelled

class PowerShellTests(unittest.TestCase):
 def test_protocol_switches_progress_and_utf8(self):
  args=command("'synthetic'");self.assertEqual(args[:6],('powershell.exe','-NoLogo','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass'))
  text=base64.b64decode(args[-1]).decode('utf-16-le');self.assertTrue(text.startswith("$ProgressPreference='SilentlyContinue'"));self.assertIn('OutputEncoding',text)
 def test_real_stdout_and_stderr_are_separate(self):
  args=(sys.executable,'-c',"import sys;sys.stdout.write('\\ufeff{\"Status\":\"Valid\"}\\n');sys.stderr.write('#< CLIXML\\nC:/SyntheticUser/private/file.exe')")
  with patch('document_search.powershell.command',return_value=args),patch('document_search.diagnostics.event') as log:
   code,stdout,stderr=run_powershell('unused');self.assertEqual(code,0);self.assertEqual(json_result(stdout),{'Status':'Valid'});self.assertIn('CLIXML',stderr);self.assertNotIn('SyntheticUser',str(log.call_args))
 def test_last_nonempty_line_and_bom(self):
  self.assertEqual(json_result('#< CLIXML\n<Objs/>\n\ufeff{"Status":"Valid"}\n\n'),{'Status':'Valid'})
 def test_cancel_and_empty_output(self):
  event=threading.Event();event.set()
  with self.assertRaises(UserCancelled):run_powershell('unused',event)
  with self.assertRaises(ValueError):json_result(' \n\ufeff')
 def test_publishers_and_unreadable_or_missing_cmdlet(self):
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'synthetic.bin';path.write_bytes(b'not an installer');event=threading.Event();expected=hashlib.sha256(path.read_bytes()).hexdigest()
   for subject in ('CN="Artifex Software, Inc.", O="Artifex Software, Inc.", S=California, C=US','CN="Artifex Software, Inc."','O="Artifex Software, Inc."'):
    runner=lambda *args,subject=subject,**kw:(0,'#< CLIXML\n\ufeff'+json.dumps(dict(Status='Valid',Subject=subject)), '#< CLIXML')
    self.assertEqual(verify_signature(path,event,runner),expected)
   for text in ('','not JSON','{}','{"Status":"NotSigned","Subject":"CN=Artifex Software Inc"}'):
    native=lambda path:self.fail('Unlesbare oder ungültige Signatur darf nicht umgangen werden')
    with self.subTest(text=text),self.assertRaises(ConfigurationError):verify_signature(path,event,lambda *a,**k:(0,text,'stderr only'),native_verifier=native)
   native=lambda path:dict(Status='Valid',Subject='CN="Artifex Software, Inc."')
   self.assertEqual(verify_signature(path,event,lambda *a,**k:(0,'{"Status":"Unavailable"}',''),native_verifier=native),expected)
   with self.assertRaises(ConfigurationError):verify_signature(path,event,lambda *a,**k:(0,'{"Status":"Unavailable"}',''),native_verifier=lambda path:dict(Status='Invalid',Subject='CN="Artifex Software, Inc."'))
