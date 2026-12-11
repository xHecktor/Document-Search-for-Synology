import unittest
from document_search.search.nas_query import NasQuery
from tests.main_parts_fixture import part,composition
from document_search.ui.main.query_bar import QueryBarController,QueryBarControls

class QueryBarTests(unittest.TestCase):
    def setUp(self):
        self.part,self.parent=part(QueryBarController,QueryBarControls);self.addCleanup(self.parent.close)
    def test_prepared_query_uses_only_injected_search_controls(self):
        self.part.controls.search_input.text.return_value='Synthetischer Begriff'
        self.part.controls.mode.currentData.return_value='name'
        self.part.controls.expand_check.isChecked.return_value=False
        self.part.controls.search_bar.auto_terms=lambda text:{}
        # Auftrag 44 Nacharbeit (5): gesucht wird der Text der Suchleiste ohne eingefügte Platzhalter.
        self.part.controls.search_bar.search_text=lambda:'Synthetischer Begriff'
        from document_search.ui.nas_filters import NasFilterState
        self.part.controls.nas_filters=NasFilterState(self.parent)
        query=self.part.prepared_query()
        self.assertEqual(query.text,'Synthetischer Begriff')
        self.assertEqual(query.mode,'name')
    def test_composition_connects_filter_request(self):
        from unittest.mock import patch
        window=composition(self);calls=[]
        with patch.object(window,'add_filter',side_effect=calls.append):window.query_bar_part.add_filter('synthetic')
        self.assertEqual(calls,['synthetic'])
