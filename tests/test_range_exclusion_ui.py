import unittest
from PySide6.QtWidgets import QApplication
from document_search.ui.condition_row import ConditionRow
from document_search.search.criteria import encode


class RangeExclusionUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_range_controls_roundtrip_and_keep_time_switch(self):
        for value, end in (("2024-01-01", "2024-12-31"),
                           ("2024-01-01T12:00:00+01:00", "2024-01-02T13:00:00+01:00")):
            original = dict(field="SYNOMDContentModificationDate", operator="not_between", value=value, end=end)
            row = ConditionRow(original)
            row.show()
            self.app.processEvents()
            try:
                self.assertEqual(row.operator.currentData(), "not_between")
                self.assertTrue(row.end.isVisible())
                self.assertEqual(row.condition(), original)
                before = encode(original)
                row.resize(360, row.height())
                self.app.processEvents()
                self.assertEqual(encode(row.condition()), before)
            finally:
                row.close()
                row.deleteLater()

    def test_dialog_keeps_intent_while_native_view_resolves_two_ranges(self):
        import json
        from document_search.ui.criteria_dialog import CriteriaDialog
        original = dict(field="SYNOMDFSSize", operator="not_between", value="1024", end="2048")
        dialog = CriteriaDialog((original,))
        dialog.show()
        self.app.processEvents()
        try:
            dialog.view_selector.setCurrentIndex(1)
            self.app.processEvents()
            self.assertEqual(json.loads(dialog.native_preview.toPlainText()), [encode(original)])
            dialog.view_selector.setCurrentIndex(0)
            self.assertEqual(dialog.conditions(), (original,))
            dialog.reject()
            self.assertEqual(original, dict(field="SYNOMDFSSize", operator="not_between", value="1024", end="2048"))
        finally:
            dialog.close()
            dialog.deleteLater()
