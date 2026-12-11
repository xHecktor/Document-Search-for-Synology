"""Read-only labs expose aggregates and respect bounded metadata requests."""
from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
import threading
import unittest
from types import SimpleNamespace
from scripts.labor_277 import universal,drive
from document_search.search.models import SearchHit,SearchPage


class LaboratoryTests(unittest.TestCase):
    def test_universal_bounds_and_aggregates_never_contain_raw_names_or_paths(self):
        hit=SearchHit('synthetic-private-name.txt','/synthetic-private-path/a.txt','',False,doc_id='synthetic-private-id')
        class Service:
            calls=0
            def search(self,text,mode,offset,event,**options):
                self.calls+=1;return SimpleNamespace(page=SearchPage((hit,),99999,offset,100))
        service=Service();result=universal(service,'synthetic-private-search',threading.Event(),maximum=3)
        self.assertEqual(service.calls,3);self.assertEqual(result['doppelte_eintraege'],2)
        self.assertTrue(result['begrenzt']);self.assertNotIn('synthetic-private',json.dumps(result))
        event=threading.Event();event.set();service.calls=0
        universal(service,'synthetic',event,maximum=3);self.assertEqual(service.calls,0)

    def test_drive_reads_metadata_only_and_reports_reference_counts(self):
        hit=SearchHit('synthetic-private-name.txt','/synthetic-private-path/a.txt','',False)
        class Api:
            request_count=0
            @contextmanager
            def request_budget(self,maximum):
                self.maximum=maximum;yield
            def search_pages(self,query,**options):
                self.request_count+=1;return SimpleNamespace(hits=(hit,),complete=True)
            def download(self,*args,**options):raise AssertionError('No file download permitted')
        api=Api();service=SimpleNamespace(drive_api=lambda event:api)
        result=drive(service,'synthetic',threading.Event(),maximum=2,references=[{'name':hit.name},{'name':'synthetic-missing'}])
        self.assertEqual(api.maximum,2);self.assertEqual(result['referenzen'],{'eindeutig':1,'fehlend':1,'mehrdeutig':0})
        self.assertNotIn('synthetic-private',json.dumps(result))

    def test_report_checker_never_accepts_a_failed_step_as_a_pass(self):
        path=Path(__file__).resolve().parents[1]/'scripts/testlauf/planpaket/pruefe_berichte.py'
        spec=importlib.util.spec_from_file_location('synthetic_report_checker',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        result=module.assess('a01-or-datum',{'bestanden':True,'schritte':[{'ok':False}]})
        self.assertFalse(result['bestanden'])
