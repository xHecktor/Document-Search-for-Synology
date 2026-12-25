"""Search words, their menu and corrections in the test run."""
import unittest

from tests.vocabulary_fixture import VocabularyDirectory
from pathlib import Path
from types import SimpleNamespace


def window_runner(case):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from tests.main_parts_fixture import composition

    folder = VocabularyDirectory()
    case.addCleanup(folder.cleanup)
    window = composition(case)
    case.app = QApplication.instance()
    window.search_flow_part.related.load_sources = lambda **_: None
    if window._runtime.dictionary is not None:
        window._runtime.dictionary.sources_ready = True  # do not load sources in the test
    deadline = 75
    while window.jobs and deadline:
        QTest.qWait(20)
        deadline -= 1
    from document_search.test_run_addendum_p import terms_snapshot
    return SimpleNamespace(window=window, directory=Path(folder.name), terms_baseline=terms_snapshot(window))


class NetworkSharesTests(unittest.TestCase):
    def test_account_switch_changes_tree_access_password_and_address(self):
        from document_search.test_run_addendum_p import network_shares_accounts_step

        values = network_shares_accounts_step()
        self.assertEqual(values['tree_account_a'], ['fotos', 'rechnungen'])
        self.assertEqual(values['tree_account_b'], ['projekte'])
        self.assertEqual(values['address_a'], '192.0.2.10')

    def test_connect_without_password_never_prompts(self):
        from document_search.test_run_addendum_p import connect_without_password_step

        values = connect_without_password_step()
        self.assertEqual(values['attempts_without_password'], 1)
        self.assertIn('no saved password', values['without_password'])

    def test_connect_flags(self):
        from document_search.drive.windows_shares import connect_flags

        self.assertEqual(connect_flags('Y:', False), 1)
        self.assertEqual(connect_flags('', True), 8)
        self.assertEqual(connect_flags('Y:', True, retry=True), 25)


class DiagnosticsTests(unittest.TestCase):
    def test_password_and_user_only_as_yes_no(self):
        from document_search import diagnostics

        records = []
        diagnostics.add_listener(records.append)
        try:
            diagnostics.event('share_connect', password=True, user=True, interactive=False)
            diagnostics.event('share_connect', password='example-geheim', user='synthetic-b')
        finally:
            diagnostics.remove_listener(records.append)
        self.assertEqual((records[0]['password'], records[0]['user'], records[0]['interactive']), (True, True, False))
        self.assertNotIn('password', records[1])
        self.assertNotIn('user', records[1])


class SearchWordsTests(unittest.TestCase):
    def test_menu_limits_and_more_entry(self):
        from document_search.test_run_addendum_p import search_words_limits_step

        values = search_words_limits_step()
        # First meaning (3 terms) and 2 translations, the rest in the window.
        self.assertEqual(values['shown'], ['Beleg', 'Quittung', 'Abrechnung', 'invoice', 'bill'])


class MapFilterTests(unittest.TestCase):
    def test_tag_without_location_and_map_group_keep_the_map(self):
        from document_search.test_run_addendum_p import map_filters_step

        values = map_filters_step(window_runner(self))
        self.assertEqual(values['tag_without_place'], {'points': 0, 'without': 37, 'empty': True})


class SearchButtonTests(unittest.TestCase):
    def test_button_fits_every_caption(self):
        from document_search.test_run_addendum_p import search_button_width_step

        values = search_button_width_step()['widths']
        self.assertTrue(any('Update search' in key for key in values))


class SpellingTests(unittest.TestCase):
    def test_typing_list_correction_keeps_typed_word_and_correction(self):
        from document_search.test_run_addendum_p import typing_list_correction_step

        values = typing_list_correction_step(window_runner(self))
        # On search the correction replaces the word in the field, the typed word is searched as well.
        self.assertEqual(values['searched'], '(Rechnung OR Rechung)')
        self.assertTrue(values['tick']['meant:Rechnung'] and values['tick']['term:Rechung'])

    def test_terms_left_by_a_step_are_reported_and_removed(self):
        from document_search.test_run_addendum_p import terms_unchanged_step

        runner = window_runner(self)
        store = runner.window._runtime.related
        self.assertTrue(terms_unchanged_step(runner)['term_store'])
        store.add_word('Synthetischwort')
        with self.assertRaises(AssertionError):
            terms_unchanged_step(runner)
        self.assertNotIn('synthetischwort', store.own_words)


if __name__ == '__main__':
    unittest.main()
