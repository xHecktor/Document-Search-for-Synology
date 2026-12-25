"""Details of the spelling rows in the program table: Hunspell and the word lists per language."""
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from document_search.ui.component_table import ComponentTable
from document_search.ui.kit import STATE_ROLE
from tests import test_ui as fixture


class SpellingDetailsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        fixture.UiTests.setUp(self)
        self.addCleanup(fixture.UiTests.tearDown, self)
        self.table = ComponentTable(self.window, self.window, management=True)
        self.addCleanup(self.table.close)

    wait = fixture.UiTests.wait

    def show(self, key, states=()):
        with patch.object(self.window._runtime.dictionary, 'wordlist_states', dict(states), create=True):
            self.table.table.setCurrentCell(self.table.keys.index(key), 0)
            self.table.management_details(key)

    def rows(self):
        table = self.table.wordlist_table
        return [tuple(table.item(row, column).text() for column in range(3)) for row in range(table.rowCount())]

    def test_word_lists_show_language_download_and_state(self):
        states = {'de': dict(language='de', state='ready', size=2048),
                  'en': dict(language='en', state='building', size=1024),
                  'fr': dict(language='fr', state='error', message='No connection'),
                  'it': dict(language='it', state='waiting', full=True)}
        with patch('document_search.search.wordlists.list_ready', side_effect=lambda base, code: code == 'de'):
            self.show('wordlists', states)
        rows = self.rows()
        self.assertEqual([row[0] for row in rows], ['German', 'English', 'French', 'Italian (full list)'])
        self.assertEqual([row[1] for row in rows], ['loaded', '–', '–', '–'])
        table = self.table.wordlist_table
        self.assertEqual([table.item(row, 2).data(STATE_ROLE) for row in range(4)], ['ready', 'checking', 'error', 'neutral'])
        self.assertEqual(table.item(2, 2).toolTip(), 'No connection')
        self.assertFalse(self.table.primary_action.isHidden())
        self.assertEqual(self.table.primary_action.text(), 'Try again')
        self.assertEqual(self.table.details.values['message'].text(), 'French: No connection')
        self.assertFalse(table.isHidden())
        self.show('wordlists', {'de': dict(language='de', state='ready', size=2048)})
        self.assertEqual(len(self.rows()), 1)
        self.assertTrue(self.table.primary_action.isHidden())

    def test_hunspell_has_no_action_and_reports_a_missing_library(self):
        for ready in (True, False):
            with patch('document_search.search.hunspell.library_state', return_value=(ready, '1.7', '' if ready else 'Library missing')):
                self.show('hunspell')
            self.assertTrue(self.table.primary_action.isHidden())
            self.assertTrue(self.table.wordlist_table.isHidden())
            self.assertEqual(self.table.details.values['version'].text(), '1.7')
            self.assertEqual(self.table.details.values['message'].text(), '' if ready else 'Library missing')


if __name__ == '__main__':
    unittest.main()
