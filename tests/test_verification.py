import threading
from types import SimpleNamespace
import unittest
from document_search.verification import verify
from document_search.search.service import SearchResults
from document_search.search.models import SearchPage,SearchHit


class VerificationTests(unittest.TestCase):
    def test_report_compares_native_count_but_never_contains_query_or_paths(self):
        hit=SearchHit('PrivateName.pdf','/home/PrivateName.pdf','/volume1/home/PrivateName.pdf',False)
        calls=[]
        def search(keyword,mode,offset,event,**kwargs):
            calls.append(kwargs)
            return SearchResults(SearchPage((hit,) if offset==0 else (),5,offset,100),(None,) if offset==0 else (),keyword,mode)
        service=SimpleNamespace(config=SimpleNamespace(cache_limit=100),search=search)
        report=verify(service,[{'keyword':'private-words','expected_count':1}])
        self.assertTrue(report['passed']); self.assertEqual(report['cases'][0]['api_total'],5)
        self.assertNotIn('private-words',str(report)); self.assertNotIn('PrivateName',str(report))
        self.assertEqual(calls[0]['query_id'],calls[1]['query_id'])
    def test_no_native_reference_cannot_count_as_compatibility_proof(self):
        service=SimpleNamespace(config=SimpleNamespace(cache_limit=100),search=lambda keyword,mode,offset,event,**kwargs:SearchResults(SearchPage((),0,0,100),(),keyword,mode))
        self.assertFalse(verify(service,[{'keyword':'test'}])['passed'])
