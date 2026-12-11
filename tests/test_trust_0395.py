"""Recorded GitHub responses and strict publisher parsing; no network/installers."""
import io,json,ssl,tempfile,threading,unittest,urllib.error
from pathlib import Path
from unittest.mock import patch
from document_search.ghostscript_release import latest_release,artifex_subject,PREFIX
from document_search.errors import ConfigurationError

class TrustTests(unittest.TestCase):
 def test_recorded_release_responses(self):
  asset=dict(name='gs10080w64.exe',browser_download_url=PREFIX+'gs10080/gs10080w64.exe',size=65093120)
  for assets,valid in (([asset],True),([],False)):
   with patch('urllib.request.urlopen',return_value=io.BytesIO(json.dumps(dict(tag_name='gs10080',assets=assets)).encode())):
    if valid:self.assertEqual(latest_release(threading.Event())['version'],'10.8.0')
    else:
     with self.assertRaisesRegex(ConfigurationError,'w64'):latest_release(threading.Event())
  for error,message in ((urllib.error.HTTPError('https://example.invalid/?secret=x',403,'rate limit',{},None),'begrenzt'),(TimeoutError(),'Zeitüberschreitung'),(urllib.error.URLError(ssl.SSLCertVerificationError('secret')),'Zertifikat')):
   with patch('urllib.request.urlopen',side_effect=error),self.assertRaisesRegex(ConfigurationError,message) as caught:latest_release(threading.Event())
   self.assertNotIn('secret',str(caught.exception));self.assertTrue(caught.exception.cause)
 def test_exact_quoted_subject_and_counterexamples(self):
  self.assertTrue(artifex_subject('CN="Artifex Software, Inc.", O="Artifex Software, Inc.", S=California, C=US'))
  for subject in ('CN="Artifex Software Ltd"','CN="Other Publisher"','','CN=Artifex Software Inc.','CN="Artifex Software, Inc.'):
   self.assertFalse(artifex_subject(subject),subject)
 def test_startup_injects_once_and_custom_ca_is_passed_unchanged(self):
  from document_search import network_trust
  from document_search.api.transport import HttpsTransport
  previous=network_trust._configured;network_trust._configured=False
  try:
   with patch('truststore.inject_into_ssl') as inject:
    network_trust.configure_https();network_trust.configure_https();inject.assert_called_once()
   with tempfile.TemporaryDirectory() as folder, patch(
       'ssl.create_default_context', side_effect=lambda **_: ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
   ) as context:
    bundle = str(Path(folder) / 'synthetic-ca.pem')
    Path(bundle).write_bytes(b'First synthetic CA')
    HttpsTransport('https://nas.example.invalid', ca_bundle=bundle)
    HttpsTransport('https://peer.example.invalid', ca_bundle=bundle)
    context.assert_called_once_with(cafile=bundle)
    Path(bundle).write_bytes(b'Replaced synthetic CA bundle')
    HttpsTransport('https://nas.example.invalid', ca_bundle=bundle)
    self.assertEqual(context.call_count, 2)
  finally:network_trust._configured=previous
 def test_main_calls_https_initialization_before_migration(self):
  import main
  from PySide6.QtWidgets import QApplication
  app=QApplication.instance() or QApplication([])
  with tempfile.TemporaryDirectory() as folder,patch('sys.argv',['main.py','--settings',str(Path(folder)/'settings.json')]),patch.object(main,'QApplication',return_value=app),patch('document_search.network_trust.configure_https') as configure,patch('document_search.data_migration.migrate',side_effect=OSError()),patch('document_search.ui.message_dialog.MessageBox.critical'):
   self.assertEqual(main.main(),1);configure.assert_called_once()
