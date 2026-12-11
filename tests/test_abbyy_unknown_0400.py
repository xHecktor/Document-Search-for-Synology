import tempfile,unittest,threading
from pathlib import Path
from unittest.mock import patch
from document_search.ocr.abbyy_value_evidence import Evidence
from document_search.ocr.abbyy_values import assess,display,FIELDS,UNKNOWN
from tests.test_abbyy_hotfolder_0350 import AbbyyTests,task_xml
class UnknownBatchTests(unittest.TestCase):
    setUp=AbbyyTests.setUp
    jobs=AbbyyTests.jobs
    batch=AbbyyTests.batch
    double=AbbyyTests.double
    def test_searchable_result_confirms_exact_unknown_format_only(self):
        self.path.write_text(task_xml(self.incoming,self.outgoing,exportFormat='future-pdf'),encoding='utf-8')
        task=self.selector(self.config,self.event)[0];self.assertEqual(task.state,'Unbekannt')
        worker=self.double();result=self.batch(worker).run(self.jobs());self.assertTrue(all(error is None for error in result.values()))
        evidence=Evidence(self.usage.root)
        self.assertTrue(evidence.confirms('exportFormat','future-pdf'));self.assertFalse(evidence.confirms('exportFormat','other-future-pdf'))
        with patch('document_search.ocr.abbyy_value_evidence.confirmed',side_effect=evidence.confirms):
            task=self.selector(self.config,self.event)[0];self.assertEqual(task.state,'Bereit')
            self.assertEqual(display('exportFormat','future-pdf')[1],'ready');self.assertEqual(display('exportFormat','other-future-pdf')[1],'warning')
