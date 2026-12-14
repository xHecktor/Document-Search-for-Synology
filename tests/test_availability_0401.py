import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from document_search.ui.result_filter_panel import ResultFilterPanel
from document_search.ui.kit import Chip
from document_search.ui.result_filter_chips import CHIP_KEY

class AvailabilityRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])
    def test_multi_and_remove(self):
        panel=ResultFilterPanel(None);self.addCleanup(panel.close)
        self.assertFalse(panel.availability_section.expanded)
        events=[];panel.changed.connect(events.append)
        with patch('document_search.diagnostics.event') as log:
            for key in ('synology_pinned','local_available','app_cache'):
                panel.availability.checkboxes[key].setChecked(True)
            self.assertEqual(set(events[-1].availability),{'synology_pinned','local_available','app_cache'})
            chips=[panel.chips.itemAt(i).widget() for i in range(panel.chips.count())]
            self.assertEqual(sum(isinstance(c,Chip) and c.property(CHIP_KEY)=='availability' for c in chips),1)
            chips[0].clicked.emit()
            self.assertTrue(panel.availability_section.expanded)
            chips[0].removed.emit()
            self.assertEqual(panel.current.availability,'all')
            self.assertFalse(any(c.args[0]=='ui_exception' for c in log.call_args_list))
    def test_change_survives_presentation_error(self):
        panel=ResultFilterPanel(None);self.addCleanup(panel.close);events=[];panel.changed.connect(events.append)
        with patch.object(panel,'update_chips',side_effect=KeyError('synthetic')),patch('document_search.diagnostics.event') as log:
            panel.availability.checkboxes['online'].setChecked(True)
            self.assertEqual(events[-1].availability,'online')
            self.assertEqual(log.call_args.args[0],'ui_exception')
