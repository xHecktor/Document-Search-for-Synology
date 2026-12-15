import io,json,tempfile,threading,unittest,zipfile,hashlib
from pathlib import Path
from unittest.mock import patch
from document_search.tool_messages import message_text
from dataclasses import replace
from document_search.search.related_terms import Thesaurus
from document_search.config.settings import Config
from document_search.errors import ConfigurationError
from document_search.ghostscript_release import verify_signature

class DictionaryTransactionTests(unittest.TestCase):
 def archive(self,word,license):
  out=io.BytesIO()
  with zipfile.ZipFile(out,'w') as archive:archive.writestr('openthesaurus.txt',word);archive.writestr('LICENSE.txt',license)
  return out.getvalue()
 def test_second_write_failure_keeps_old_generation_after_restart(self):
  with tempfile.TemporaryDirectory() as folder:
   base=Path(folder)/'dictionary.txt';dictionary=Thesaurus(base);dictionary.install_zip(self.archive('Rechnung;Beleg','old license'));old=dictionary.path
   original=Path.open
   def broken(path,*args,**kwargs):
    if path.name=='LICENSE.txt' and 'x' in args:raise OSError('synthetic second file failure')
    return original(path,*args,**kwargs)
   with patch.object(Path,'open',broken):
    with self.assertRaises(OSError):dictionary.install_zip(self.archive('Urlaub;Ferien','new license'))
   restored=Thesaurus(base);self.assertEqual(restored.path,old);self.assertEqual(restored.license_path.read_text(encoding='utf-8'),'old license');self.assertEqual(restored.terms('Rechnung'),('Beleg',))

class SignatureTests(unittest.TestCase):
 def test_valid_artifex_signature_and_all_rejection_paths(self):
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'setup.exe';path.write_bytes(b'synthetic installer')
   for status,subject,valid in [('Valid','CN="Artifex Software, Inc.", O="Artifex Software, Inc.", C=US',True),('NotSigned','',False),('Valid','CN=Another Publisher',False),('HashMismatch','CN=Artifex Software Inc.',False)]:
    runner=lambda *args,**kwargs:(0,json.dumps({'Status':status,'Subject':subject}))
    if valid:self.assertEqual(verify_signature(path,threading.Event(),runner),hashlib.sha256(path.read_bytes()).hexdigest())
    else:
     with self.assertRaisesRegex(ConfigurationError,'signature'):verify_signature(path,threading.Event(),runner)
 def test_signed_official_setup_runs_silently_and_self_tests(self):
  from document_search.ghostscript_tool import GhostscriptProvider
  from document_search.external_tools import ToolInfo
  calls=[];event=threading.Event();release={'version':'10.6.0','url':'https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/download/gs10060/gs10060w64.exe','size':20}
  def runner(command,*args,**kwargs):calls.append(command);return 0,''
  def download(release,path,*args):path.write_bytes(b'synthetic executable')
  provider=GhostscriptProvider(Config(),runner=runner,latest=lambda event:release,downloader=download,verifier=lambda path,*args:hashlib.sha256(path.read_bytes()).hexdigest())
  missing=ToolInfo('ghostscript',installed=False,action='Installieren');installed=ToolInfo('ghostscript',installed=True,version='10.6.0',path='gswin64c.exe',validated=True)
  with patch.object(provider,'probe',side_effect=[missing,installed]),patch.object(provider,'self_test') as proof:
   plan=provider.prepare(event);result=provider.execute(plan,event)
   self.assertIn('AGPL',message_text(plan.explanation));self.assertEqual(calls[0][-1],'/S');proof.assert_called_once_with('gswin64c.exe',event);self.assertTrue(result.functional)
