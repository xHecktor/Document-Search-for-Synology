import unittest
from unittest.mock import Mock
from tests.main_parts_fixture import part,composition
from document_search.ui.main.filters import FiltersController,FiltersControls

class FiltersTests(unittest.TestCase):
    def setUp(self):
        self.part,self.parent=part(FiltersController,FiltersControls);self.addCleanup(self.parent.close)
    def test_stale_facets_cannot_overwrite_a_new_filter_revision(self):
        self.part.filter_state.facet_id=7;self.part.filter_state.facet_revision=3
        self.assertTrue(self.part.completed(7,'facets',(2,{'synthetic':1})))
        self.part.controls.filters.set_facets.assert_not_called()
        self.assertIsNone(self.part.filter_state.facet_id)
    def test_matching_facets_are_applied(self):
        self.part.filter_state.facet_id=7;self.part.filter_state.facet_revision=3
        self.part.completed(7,'facets',(3,{'synthetic':1}))
        self.part.controls.filters.set_facets.assert_called_once_with({'synthetic':1})
    def test_directory_failure_leaves_manual_conditions_available(self):
        self.part.filter_state.directory_id=8
        self.assertTrue(self.part.failed(8,'directory','Synthetischer Fehler',False))
        self.assertIsNone(self.part.filter_state.directory_id)
        self.assertIn('Manuelle Suchbedingungen',self.part.controls.status.text())
    def test_composition_connects_the_query_preparation_port(self):
        window=composition(self);calls=[]
        from unittest.mock import patch
        with patch.object(window,'prepare_query',side_effect=lambda:calls.append(True)):
            window.filters_part.filters_changed()
        self.assertEqual(calls,[True])
