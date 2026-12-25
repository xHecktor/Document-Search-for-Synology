"""Only codepoints cross the diagnostic boundary; CP437 repair follows the original codepoint-only diagnostic."""
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from document_search.search.models import SearchHit
from document_search.search.encoding import zip_codepoints

class ZipCodepointTests(unittest.TestCase):
    def payload(self,name='Synthetic.zip',snippets=()):
        return dict(SYNOMDFSName=name,SYNOMDSharePath='/synthetic/archive.zip',SYNOMDIsDir='n',SYNOMDExtension='zip',highlight=dict(SYNOMDTextContent=list(snippets)))
    def test_name_and_snippets_emit_only_counts_and_hex_codepoints(self):
        value=self.payload('Synthetic\u0094.zip',('Synthetic\u0094\ufffd\x01',))
        with patch('document_search.diagnostics.event') as event:hit=SearchHit.from_payload(value)
        self.assertEqual(hit.name,value['SYNOMDFSName']);self.assertEqual(hit.snippets,('Syntheticö\ufffd\x01',))
        event.assert_called_once_with('snippet_encoding',source='NAS',field='snippet',count=3,reason='U+0001 x1, U+0094 x1, U+FFFD x1')
        self.assertNotIn('Synthetic',str(event.call_args));self.assertNotIn('/synthetic',str(event.call_args))
    def test_all_c1_controls_and_other_nonprintable_characters_are_recognized(self):
        text=''.join(chr(code) for code in range(0x80,0xa0))+'\x00\t\r\n\u200b\ue000\ud800\ufffd'
        with patch('document_search.diagnostics.event') as event:SearchHit.from_payload(self.payload(snippets=(text,)))
        self.assertEqual(event.call_args.kwargs['count'],36)
        for code in (*range(0x80,0xa0),0,0xe000,0xd800,0xfffd):self.assertIn(f'U+{code:04X} x1',event.call_args.kwargs['reason'])
        for code in (9,10,13,0x200b):self.assertNotIn(f'U+{code:04X}',event.call_args.kwargs['reason'])
    def test_name_only_event_reaches_real_diagnostic_allowlist_without_text(self):
        import json
        from document_search import diagnostics
        with self.assertLogs(diagnostics.LOGGER,level='INFO') as captured:
            SearchHit.from_payload(self.payload('Synthetic\u0094.zip'))
        event=json.loads(captured.records[0].getMessage())
        self.assertEqual(event['field'],'name');self.assertEqual(event['count'],1);self.assertEqual(event['reason'],'U+0094 x1')
        self.assertNotIn('Synthetic',captured.output[0]);self.assertNotIn('/synthetic',captured.output[0])
    def test_repeated_hit_across_fresh_paging_clients_emits_once_per_search(self):
        from document_search.config.settings import Config
        from document_search.search.service import DocumentService
        from document_search.api.client import DsmClient,Session
        from tests.test_client import FakeTransport,page
        from tests.fakes import MemoryStore
        value=self.payload(snippets=('Synthetic\u0094\ufffd',))
        transport=FakeTransport(page([value]),page([value]),page([value]))
        service=DocumentService(Config(dsm_url='https://nas.example.invalid',username='synthetic'),store=MemoryStore(),client_factory=lambda session:DsmClient(transport,session=session,clock=lambda:0))
        with patch('document_search.diagnostics.event') as events:
            service.client(Session('synthetic',1000)).search('synthetic',query_id='synthetic-search',offset=0)
            service.client(Session('synthetic',1000)).search('synthetic',query_id='synthetic-search',offset=1)
            service.client(Session('synthetic',1000)).search('synthetic',query_id='synthetic-next-search',offset=0)
        reports=[call for call in events.call_args_list if call.args==('snippet_encoding',)]
        self.assertEqual(len(reports),2)
        self.assertTrue(all(call.kwargs==dict(source='NAS',field='snippet',count=2,reason='U+0094 x1, U+FFFD x1') for call in reports))
    def test_printable_characters_are_preserved_and_other_sources_are_not_guessed(self):
        value=self.payload('Synthetisch á.zip',('Größe · Körner · á · €',))
        with patch('document_search.diagnostics.event') as event:hit=SearchHit.from_payload(value);event.assert_not_called()
        self.assertEqual(hit.name,value['SYNOMDFSName']);self.assertEqual(hit.snippets,tuple(value['highlight']['SYNOMDTextContent']))
        self.assertFalse(zip_codepoints('Synthetic.pdf','pdf',('\u0094',)));self.assertFalse(zip_codepoints('Synthetic.zip','zip',('\u0094',),source='drive'))
        self.assertTrue(zip_codepoints('Synthetic.ZIP','',('\u0094',)))
    def test_tooltip_follows_affected_fragment_and_name_without_recoding(self):
        from document_search.ui.document_preview import DocumentPreview
        _app =QApplication.instance() or QApplication([]);pane=DocumentPreview();self.addCleanup(pane.close)
        with patch('document_search.diagnostics.event'):hit=SearchHit.from_payload(self.payload('Synthetic\u0094.zip',('Readable synthetic entry','Synthetic\u0094')))
        pane.show_details(hit,None,'synthetic');self.assertEqual(pane.metadata.labels['Name'].toolTip(),'Unreadable characters from the NAS index');self.assertEqual(pane.snippet.toolTip(),'')
        pane.info.show_fragment(dict(text=hit.snippets[1],total=2),1);self.assertEqual(pane.snippet.toolTip(),'');self.assertEqual(pane.info.current_snippets,hit.snippets)
        pane.info.show_fragment(dict(text=hit.snippets[0],total=2),0);self.assertEqual(pane.snippet.toolTip(),'');pane.clear_details();self.assertEqual(pane.snippet_counter.toolTip(),'')
