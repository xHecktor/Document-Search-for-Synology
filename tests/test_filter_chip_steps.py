"""The text of every filter chip, also for rarely used filters."""
import unittest
from datetime import date
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

from document_search.formatting import date_text
from document_search.search.result_filters import OWNER_UNKNOWN, ResultFilters
from document_search.ui.result_filter_chips import chip_keys, update_chips
from document_search.ui.result_filter_panel import ResultFilterPanel


class FilterChipStepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def chips(self, **values):
        """[(key, member, text, tooltip)]"""
        panel = self.panel = ResultFilterPanel(None)
        self.addCleanup(panel.close)
        panel.accounts = {'a': SimpleNamespace(name='example')}
        panel.current = SimpleNamespace(**values) if 'to_dict' in values else ResultFilters(**values)
        update_chips(panel)
        widgets = [panel.chips.itemAt(index).widget() for index in range(panel.chips.count())]
        return [(*key, chip.label.text(), chip.toolTip()) for key, chip in zip(chip_keys(panel), widgets, strict=True)]

    def test_many_photo_values_become_one_chip(self):
        tags = tuple(f'tag{number}' for number in range(13))
        self.assertEqual([chip[:3] for chip in self.chips(photo_tags=tags)], [('photo_tags', '', 'Tag: 13 selected')])
        self.assertEqual(len(self.chips(photo_tags=tags[:12])), 12)

    def test_single_values(self):
        self.assertEqual([chip[:3] for chip in self.chips(photos_only=True)],
                         [('photos_only', 'True', 'Photos: Synology Photos')])
        self.assertEqual([chip[1:3] for chip in self.chips(owners=('example', OWNER_UNKNOWN))],
                         [('example', 'Owner: example'), (OWNER_UNKNOWN, 'Owner: not specified')])
        self.assertEqual([chip[2] for chip in self.chips(account_id='a')], ['Account: example'])
        self.assertEqual([chip[2] for chip in self.chips(account_id='b')], ['Account: Unknown account'])
        self.assertEqual([chip[2] for chip in self.chips(date_from='2026-03-05')], ['Modified from: ' + date_text(date(2026, 3, 5))])

    def test_long_values_are_cut_but_complete_in_the_tooltip(self):
        text = 'example ' * 5
        (_, _, shown, tooltip), = self.chips(name_all=text)
        self.assertTrue(shown.endswith(': ' + text[:28]))
        self.assertEqual(tooltip, text)

    def test_invalid_date_is_shown_as_it_is(self):
        base = ResultFilters()
        class Broken:
            def __getattr__(self, name):
                return getattr(base, name)
            def to_dict(self, **_):
                return {'date_from': 'yesterday'}
        panel = ResultFilterPanel(None)
        self.addCleanup(panel.close)
        panel.current = Broken()
        update_chips(panel)
        self.assertEqual(panel.chips.itemAt(0).widget().toolTip(), 'yesterday')

    def test_removing_a_chip_clears_its_filter(self):
        for values, member in ((dict(photo_tags=('one', 'two')), 'photo_tags'), (dict(photos_only=True), 'photos_only'),
                               (dict(availability='local'), 'availability')):
            with self.subTest(member=member):
                self.chips(**values)
                self.panel.restore(self.panel.current)
                count = self.panel.chips.count()
                self.panel.chips.itemAt(0).widget().removed.emit()
                self.assertEqual(self.panel.chips.count(), count - 1)


if __name__ == '__main__':
    unittest.main()
