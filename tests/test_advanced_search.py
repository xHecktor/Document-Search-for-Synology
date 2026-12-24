import json
import unittest
from dataclasses import replace
from document_search.search.query import compile_query, positive_terms
from document_search.search.criteria import encode
from document_search.search.filters import Filters
from document_search.search.highlights import START, END, snippet_html
from document_search.search.models import SearchHit
from document_search.api.client import DsmClient, Session
from document_search.errors import ConfigurationError, ProtocolError, SessionExpired
from tests.test_client import FakeTransport, hit, page


class AdvancedSearchTests(unittest.TestCase):
    def client(self, transport):
        return DsmClient(transport, session=Session('test-session', 1000), clock=lambda: 100)

    def test_boolean_precedence_phrases_unicode_and_exclusions(self):
        compiled = compile_query('Urlaub AND (Beispielland OR "Müller & Meer") NOT Entwurf')
        self.assertIn('Urlaub &&', compiled); self.assertIn('Beispielland || "Müller & Meer"', compiled)
        self.assertIn('&& !Entwurf', compiled)
        self.assertEqual(compile_query('eins OR zwei AND drei'), '(eins || (zwei && drei))')
        self.assertEqual(compile_query('eins zwei'), '(eins && zwei)')
        self.assertEqual(compile_query(r'Urlaub\-2026 AND +Rechn*'), r'(Urlaub\-2026 && Rechn*)')
        self.assertEqual(positive_terms('Urlaub NOT Entwurf AND "Müller & Meer"'), ['Urlaub', 'Müller & Meer'])
        self.assertEqual(positive_terms('Urlaub NOT (Entwurf OR Kopie)'), ['Urlaub'])

    def test_invalid_boolean_expressions_are_rejected(self):
        for expression in ('a AND', 'OR a', 'a)', '"', 'a OR OR b', '(' * 30 + 'a' + ')' * 30):
            with self.subTest(expression=expression), self.assertRaises(ConfigurationError): compile_query(expression)

    def test_nas_criteria_escape_values_and_use_native_ranges(self):
        filters = Filters(content_all='Urlaub Müller', content_any='Meer Berge', content_none='Entwurf',
                          content_phrase='am Meer', server_filters=True, kind='files', extensions='pdf, .docx', min_kb=2, max_kb=10,
                          date_from='2026-01-01', date_to='2026-01-02')
        clauses = {v['field']: v['value'] for v in filters.criteria()}
        self.assertEqual(clauses['SYNOMDIsDir'], 'N'); self.assertEqual(clauses['SYNOMDFSSize'], '[2048 TO 10240]')
        self.assertEqual(clauses['SYNOMDExtension'], 'pdf OR docx')
        self.assertIn('!Entwurf', clauses['SYNOMDTextContent']); self.assertIn('"am Meer"', clauses['SYNOMDTextContent'])
        self.assertTrue(clauses['SYNOMDContentModificationDate'].startswith('['))
        self.assertEqual(Filters(kind='files', min_kb=2).criteria(), [])

    def test_typed_extra_conditions_reject_injection_and_invalid_ranges(self):
        condition = dict(field='SYNOMDAuthors', operator='contains', value='Müller OR (Meier)', end='')
        self.assertEqual(encode(condition)['value'], r'Müller\ OR\ \(Meier\)')
        numeric = dict(field='SYNOMDISOSpeed', operator='range', value='100', end='800')
        self.assertEqual(encode(numeric)['value'], '[100 TO 800]')
        for bad in (dict(numeric, end='50'), dict(numeric, value='NaN'), dict(condition, field='arbitrary'), dict(condition, field=[])):
            with self.assertRaises(ConfigurationError): encode(bad)
        self.assertEqual(Filters.from_dict(Filters(extra_criteria=(condition, numeric)).to_dict()).criteria(), [encode(condition), encode(numeric)])

    def test_stable_query_context_and_criteria_are_json_encoded(self):
        transport = FakeTransport(page(), page())
        client = self.client(transport)
        criteria = Filters(content_phrase='Urlaub am Meer').criteria()
        client.search('', criteria=criteria, query_id='abcdef1234567890', query_serial=1)
        client.search('', criteria=criteria, query_id='abcdef1234567890', query_serial=2)
        self.assertEqual([json.loads(r['query_id']) for r in transport.requests], ['abcdef1234567890'] * 2)
        self.assertEqual([json.loads(r['query_serial']) for r in transport.requests], [1, 2])
        self.assertEqual(json.loads(transport.requests[0]['criteria_list']), criteria)
        self.assertEqual(json.loads(transport.requests[0]['agent']), 'sus')

    def test_source_evidence_and_metadata_are_preserved(self):
        a, b, c, d = hit('Urlaub.pdf'), hit('Bericht.pdf'), hit('Urlaub.docx'), hit('Andere.pdf')
        b['highlight'] = c['highlight'] = {'SYNOMDTextContent': [f'am {START}Urlaub{END} Meer']}
        b.update(SYNOMDAuthors='Müller', SYNOMDISOSpeed=200, additional={'doc_id':'42', 'keyword':'Urlaub'})
        result = self.client(FakeTransport(page([a,b,c,d]))).search('Urlaub')
        self.assertEqual([h.match_source for h in result.hits], ['name', 'content', 'both', 'unknown'])
        self.assertIn(('Author', 'Müller'), result.hits[1].metadata)
        self.assertEqual(result.hits[1].highlight_keyword, 'Urlaub')
        self.assertTrue(Filters(match_source='content').matches(result.hits[2], None))
        self.assertFalse(Filters(match_source='content').matches(result.hits[0], None))

    def test_snippet_html_only_preserves_known_highlight_markers(self):
        from document_search.ui.kit import tokens
        palette=tokens.LIGHT
        html = snippet_html(f'<script>alert(1)</script>{START}Müller & Urlaub{END}<a href="https://evil.invalid">link</a>',mark=palette.mark,mark_text=palette.mark_text)
        self.assertNotIn('<script', html); self.assertNotIn('<a ', html)
        self.assertIn('Müller &amp; Urlaub', html); self.assertIn('background-color', html)
        self.assertIn('background-color', snippet_html('<em>Urlaub</em>',mark=palette.mark,mark_text=palette.mark_text))

    def test_snippet_uses_the_callers_light_and_dark_tokens(self):
        from document_search.ui.kit import tokens
        for palette in (tokens.LIGHT,tokens.DARK):
            html=snippet_html('<em>Urlaub</em>',mark=palette.mark,mark_text=palette.mark_text)
            self.assertIn('background-color:'+palette.mark,html)
            self.assertIn('color:'+palette.mark_text,html)

    def test_highlight_uses_physical_path_and_runtime_encoding(self):
        api = 'SYNO.Finder.FileIndexing.Highlight'
        transport = FakeTransport({'success':True, 'data':{api:{'minVersion':1,'maxVersion':1,'requestFormat':'JSON'}}},
            {'success':True, 'data':{'highlight':{'text':f'{START}Urlaub{END}', 'page':2, 'term':'Urlaub'}, 'total':7}})
        item = replace(SearchHit.from_payload(hit()), doc_id='42', highlight_keyword='normalized')
        result = self.client(transport).highlight(item, 'Urlaub', 3)
        request = transport.requests[1]
        self.assertEqual(json.loads(request['full_path']), item.nas_path)
        self.assertEqual(json.loads(request['keyword']), 'normalized')
        self.assertEqual(json.loads(request['highlight'])['offset'], 3)
        self.assertEqual(result['page'], 2); self.assertEqual(result['total'], 7)

    def test_folder_access_encodes_lists_once_in_both_request_formats(self):
        api = 'SYNO.FileStation.List'
        for metadata in (dict(minVersion=1, maxVersion=2),
                         dict(minVersion=1, maxVersion=2, requestFormat='JSON')):
            for writable in (True, False):
                with self.subTest(metadata=metadata, writable=writable):
                    transport = FakeTransport(
                        dict(success=True, data={api: metadata}),
                        dict(success=True, data=dict(files=[], total=0)),
                        dict(success=True, data=dict(files=[
                            dict(additional=dict(perm=dict(acl=dict(write=writable))))
                        ])),
                    )
                    self.assertEqual(self.client(transport).folder_access('/Freigabe'),
                                     dict(readable=True, writable=writable))
                    request = transport.requests[-1]
                    self.assertEqual(request['path'], '["/Freigabe"]')
                    self.assertEqual(request['additional'], '["perm"]')

    def test_thumbnail_uses_share_path_and_binary_post_without_url_sid(self):
        api = 'SYNO.Finder.File.Thumbnail'
        transport = FakeTransport({'success':True, 'data':{api:{'minVersion':1,'maxVersion':1}}})
        requests = []
        transport.post_binary = lambda parameters: requests.append(parameters) or b'\x89PNGtest'
        item = SearchHit.from_payload(hit('Urlaub.jpg', '/photo/Urlaub.jpg'))
        self.assertEqual(self.client(transport).thumbnail(item), b'\x89PNGtest')
        self.assertEqual(requests[0]['full_path'], item.share_path)
        self.assertEqual(requests[0]['size'], 'large'); self.assertEqual(requests[0]['_sid'], 'test-session')

    def test_binary_json_session_error_and_unsupported_api_are_safe(self):
        api = 'SYNO.Finder.File.Thumbnail'
        transport = FakeTransport({'success':True, 'data':{api:{'minVersion':1,'maxVersion':1}}})
        transport.post_binary = lambda parameters: b'{"success":false,"error":{"code":106}}'
        with self.assertRaises(SessionExpired): self.client(transport).thumbnail(SearchHit.from_payload(hit()))
        with self.assertRaises(ProtocolError): self.client(FakeTransport({'success':True,'data':{api:{'minVersion':'1','maxVersion':1}}})).thumbnail(SearchHit.from_payload(hit()))

    def test_numeric_dates_extensions_and_identity_operators_are_native(self):
        self.assertEqual(encode(dict(field='SYNOMDFSSize',operator='atleast',value='1048576',end=''))['value'],'[1048576 TO *]')
        self.assertEqual(encode(dict(field='SYNOMDExtension',operator='exact',value='pdf,docx',end=''))['value'],'pdf OR docx')
        self.assertEqual(encode(dict(field='SYNOMDOwnerUserID',operator='exact',value='1024',end=''))['value'],'[1024 TO 1024]')
        with self.assertRaises(ConfigurationError): encode(dict(field='SYNOMDOwnerUserID',operator='exact',value='example',end=''))

    def test_owner_names_are_looked_up_then_used_as_ids(self):
        api='SYNO.Finder.UserGrp'; info={'success':True,'data':{api:{'minVersion':1,'maxVersion':1,'requestFormat':'JSON'}}}
        transport=FakeTransport(info,{'success':True,'data':{'users':[{'name':'Müller','uid':1024}]}},
                                {'success':True,'data':{'groups':[{'name':'users','gid':100}]}})
        directory=self.client(transport).directory()
        self.assertEqual(directory,{'users':(('Müller','1024'),),'groups':(('users','100'),)})
        self.assertEqual(transport.requests[1]['method'],'list_user')
        self.assertTrue(json.loads(transport.requests[2]['name_only']))
