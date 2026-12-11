import unittest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from document_search.ui.availability_choices import AvailabilityChoices
from document_search.search.result_filters import ResultFilters
from document_search.search.models import SearchHit
from document_search.drive.paths import ResolvedPath,Availability
class AvailabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_flat_choices_and_legacy(self):
        choices=AvailabilityChoices();self.addCleanup(choices.close)
        self.assertNotIn('local', choices.checkboxes)
        choices.set_values('local')
        self.assertEqual(set(choices.currentData()),set(choices.children))
        choices.checkboxes['online'].setChecked(True)
        self.assertEqual(set(choices.currentData()),{'online',*choices.children})
        restored=ResultFilters.from_dict(ResultFilters(availability=choices.currentData()).to_dict())
        self.assertEqual(set(restored.availability),set(choices.currentData()))
    def test_or_and_empty(self):
        hit=SearchHit('example.pdf','/example/example.pdf','',False,extension='pdf')
        filters=ResultFilters(availability=('online','smb'))
        self.assertTrue(filters.matches(hit,None))
        self.assertFalse(ResultFilters(availability=('smb','unknown')).matches(hit,None))
        self.assertTrue(ResultFilters(availability=()).matches(hit,None))
        self.assertFalse(ResultFilters(availability=('online','smb'),extensions='txt').matches(hit,None))
