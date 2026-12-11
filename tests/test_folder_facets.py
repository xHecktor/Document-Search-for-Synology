import unittest
from PySide6.QtWidgets import QApplication
from document_search.ui.folder_choices import FolderChoices
from document_search.search.result_filters import ResultFilters
from document_search.search.facets import counts
from document_search.search.models import SearchHit
from tests.test_client import hit


class FolderFacetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_expansion_does_not_select_and_folder_choice_uses_prefix_boundaries(self):
        a = SearchHit.from_payload(hit("a.pdf", "/home/Drive/Arbeit/a.pdf"))
        b = SearchHit.from_payload(hit("b.pdf", "/home/Drive/Arbeit-alt/b.pdf"))
        data = counts([(a, None), (b, None)], ResultFilters())
        widget = FolderChoices()
        widget.sync(data["shares"])
        widget.set_folders(data["folders"], ())
        widget.toggles["home"].click()
        self.assertEqual(widget.selected_folders, set())
        widget.groups["/home"].toggles["/home/Drive"].click()
        widget.groups["/home/Drive"].checkboxes["/home/Drive/Arbeit"].setChecked(True)
        self.assertEqual(widget.selected_folders, {"/home/Drive/Arbeit"})
        filters = ResultFilters(folders=tuple(widget.selected_folders))
        self.assertTrue(filters.matches(a, None))
        self.assertFalse(filters.matches(b, None))
        widget.set_folders(data["folders"], filters.folders)
        self.assertTrue(
            widget.groups["/home/Drive"].checkboxes["/home/Drive/Arbeit"].isChecked()
        )
        both = ResultFilters(shares=("photo",), folders=filters.folders)
        self.assertTrue(both.matches(a, None))
        widget.close()
