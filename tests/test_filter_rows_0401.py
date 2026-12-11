import unittest
from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout
from document_search.ui.result_filter_panel import ResultFilterPanel
from document_search.ui.kit import CheckRow,Button
from document_search.ui.chip_bar import ChipBar
class FilterRows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_rows(self):
        panel=ResultFilterPanel(None);panel.present_empty(1)
        panel.categories.sync({'documents':3},labels={'documents':'Dokumente'});panel.shares.sync({'home':4});panel.availability_section.set_expanded(True)
        panel.resize(360,1600);panel.show()
        for _ in range(4):self.app.processEvents()
        for row in panel.findChildren(CheckRow):self.assertEqual(row.height(),28)
        edges={row.count.mapTo(panel,row.count.rect().topRight()).x() for row in panel.findChildren(CheckRow) if row.isVisible() and row.count.text()}
        self.assertEqual(len(edges),1)
        panel.close()
    def test_staged_facet_reuses_rows_and_builds_search_matches_in_batches(self):
        from unittest.mock import patch
        from document_search.ui.facet_choices import FacetChoices

        choices = FacetChoices(staged=True)
        self.addCleanup(choices.close)
        choices.sync({'old': 3}, ('old',))
        original = choices.rows['old']
        with patch.object(choices, 'check_state_changed') as changed:
            choices.sync({'new': 7}, labels={'new': 'Neuer Filter'})
            changed.assert_not_called()
            self.assertIs(choices.rows['new'], original)
            self.assertEqual(original.checkbox.toolTip(), 'Neuer Filter')
            self.assertEqual(original.count.text(), '7')
            self.assertFalse(original.checkbox.isChecked())
            original.checkbox.click()
            self.assertEqual(changed.call_args.args[0], 'new')
        choices.sync({f'Ordner {i:02}': i for i in range(40)})
        choices.search.setText('Ordner 3')
        choices.add_staged_rows()
        self.assertEqual(len(choices.matching_keys()), 6)
        self.assertEqual(len(choices.entries), 12)
        choices.add_staged_rows()
        self.assertEqual(len(choices.matching_keys()), 10)
        self.assertFalse(choices.has_pending_rows())

    def test_source_rows_sync_when_selection_changes_at_equal_counts(self):
        from dataclasses import replace

        panel = ResultFilterPanel(None)
        self.addCleanup(panel.close)
        panel.restore(replace(panel.current, match_source=('both',)))
        counts = dict(categories={}, extensions={}, shares={}, sources={'both': 2})
        panel.set_facets(counts)
        self.assertFalse(panel.match_source.entries['both'].isHidden())
        panel.match_source.checkboxes['both'].click()
        panel.set_facets(counts)
        self.assertTrue(panel.match_source.entries['both'].isHidden())

    def test_empty_chips(self):
        bar=ChipBar();bar.resize(900,100);bar.set_items([]);bar.show();self.app.processEvents()
        self.assertTrue(bar.chip_scroll.isHidden());self.assertIsInstance(bar.add_button,Button)
        self.assertLessEqual(bar.sizeHint().height(),56+bar.fontMetrics().lineSpacing())
        from types import SimpleNamespace
        items=[SimpleNamespace(text='Synthetic '+str(i),key='criterion',index=i,editable=True,tooltip='') for i in range(3)]
        bar.set_items(items)
        for _ in range(4):self.app.processEvents()
        self.assertFalse(bar.chip_scroll.isHidden())
        self.assertLessEqual(bar.chip_scroll.height(),max(chip.sizeHint().height() for chip in bar.chips)+8)
        bar.close()
