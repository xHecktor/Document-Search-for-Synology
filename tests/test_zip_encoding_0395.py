import json,unittest
from unittest.mock import patch
from document_search.api.transport import HttpsTransport
from document_search.search.models import SearchHit
from document_search.search.highlights import plain_snippet
from document_search.errors import ProtocolError

class ZipEncodingTests(unittest.TestCase):
 def test_utf8_and_json_escapes_reach_snippet_without_recoding(self):
  value={'SYNOMDFSName':'Archiv.zip','SYNOMDSharePath':'/synthetic/Archiv.zip','SYNOMDIsDir':'n','SYNOMDExtension':'zip','highlight':{'SYNOMDTextContent':['Körner · Größe · €']}}
  transport=HttpsTransport('https://nas.example.invalid')
  for escaped in (False,True):
   with patch.object(transport,'_read',return_value=json.dumps(value,ensure_ascii=escaped).encode('utf-8')):
    result=SearchHit.from_payload(transport.post({}));self.assertEqual(plain_snippet(result.snippets[0]),'Körner · Größe · €')
  value['highlight']['SYNOMDTextContent']=['Synthetischer K\ufffdrper']
  with patch.object(transport,'_read',return_value=json.dumps(value).encode('utf-8')),patch('document_search.diagnostics.event') as event:
   result=SearchHit.from_payload(transport.post({}));self.assertIn('\ufffd',result.snippets[0]);event.assert_called_once();self.assertEqual(event.call_args.kwargs['source'],'NAS');self.assertNotIn('Synthetischer',str(event.call_args))
 def test_invalid_utf8_is_rejected_instead_of_replaced(self):
  transport=HttpsTransport('https://nas.example.invalid')
  with patch.object(transport,'_read',return_value=b'{"snippet":"K\x94rper"}'),self.assertRaises(ProtocolError):transport.post({})
