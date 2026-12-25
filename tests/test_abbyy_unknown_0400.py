import unittest
from unittest.mock import patch
from document_search.ocr.abbyy_value_evidence import Evidence
from document_search.ocr.abbyy_values import display
from tests.test_abbyy_hotfolder_0350 import AbbyyTests,task_xml
class UnknownValueTests(unittest.TestCase):
    setUp=AbbyyTests.setUp
    def test_evidence_confirms_the_exact_unknown_format_only(self):
        self.path.write_text(task_xml(self.incoming,self.outgoing,exportFormat='future-pdf'),encoding='utf-8')
        task=self.selector(self.config,self.event)[0];self.assertEqual(task.state_key,'unknown')
        self.usage.root.mkdir();evidence=Evidence(self.usage.root);evidence.confirm(dict(task.fields))
        self.assertTrue(evidence.confirms('exportFormat','future-pdf'));self.assertFalse(evidence.confirms('exportFormat','other-future-pdf'))
        with patch('document_search.ocr.abbyy_value_evidence.confirmed',side_effect=evidence.confirms):
            task=self.selector(self.config,self.event)[0];self.assertEqual(task.state_key,'ready')
            self.assertEqual(display('exportFormat','future-pdf')[1],'ready');self.assertEqual(display('exportFormat','other-future-pdf')[1],'warning')
