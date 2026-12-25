"""Completion list, state of the network shares and the search button in the test run."""
import unittest

from tests.test_user_way_steps import MapWayTests, window_runner


class WordLineEmptyTests(unittest.TestCase):
    def test_label_and_empty_text_share_one_line_in_the_main_window(self):
        from document_search.test_run_round_0460g import word_line_empty_step

        runner = window_runner(self)
        runner.window.show()
        values = word_line_empty_step(runner)
        self.assertEqual(values['empty_text'], 'nothing entered yet')
        self.assertEqual(values['top_edge'][0], values['top_edge'][1])
        self.assertEqual(values['wrap'], (False, False))


class HistoryTypingTests(unittest.TestCase):
    def runner_with_history(self):
        from document_search.search.nas_query import NasQuery
        from document_search.search.result_filters import ResultFilters

        runner = window_runner(self)
        runner.window.show()
        runner.window.search_history.add_query(NasQuery(text='rechnung', mode='name'), ResultFilters(),
                                               include_drive_shared=False)
        return runner

    def test_typing_after_click_into_empty_field_closes_the_list(self):
        from document_search.test_run_round_0460g import history_typing_step

        values = history_typing_step(self.runner_with_history())
        self.assertTrue(values['empty_clicked_open'])
        self.assertEqual(values['open_after_key'], [False] * 4)
        self.assertEqual(values['open_while_wait_ms'], [])
        self.assertTrue(values['arrow_opens'])

    def test_spelling_result_does_not_open_the_list(self):
        from PySide6.QtTest import QTest

        window = self.runner_with_history().window
        window.search_input.clear()
        window.search_input.setFocus()
        QTest.keyClicks(window.search_input, 'rech')
        window.query_bar_part.set_spelling_suggestions('rech', ())
        self.assertFalse(window.completer.popup().isVisible())
        window.refresh_suggestions()
        self.assertFalse(window.completer.popup().isVisible())

    def test_qt_reopening_after_typing_is_prevented_by_an_empty_model(self):
        """Cause: after ``textEdited``, QLineEdit calls ``complete()`` itself with the old model."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        window = self.runner_with_history().window
        field, popup = window.search_input, window.completer.popup()
        field.clear()
        field.setFocus()
        window.open_search_history()
        self.assertTrue(popup.isVisible())
        QTest.keyClick(field, Qt.Key.Key_R)
        self.assertFalse(popup.isVisible())
        self.assertEqual(window.completer.items.rowCount(), 0)


class WordMenuBeforeSearchTests(unittest.TestCase):
    def test_menu_choice_searches_only_after_a_search_with_the_same_text(self):
        from document_search.test_run_round_0460g import word_menu_before_search_step

        runner = window_runner(self, dictionary=True)
        runner.window.show()
        values = word_menu_before_search_step(runner)
        self.assertEqual(values['before_search']['search_jobs'], 0)
        self.assertEqual(values['before_search']['line'], ('Rechnung', 'choice'))
        self.assertEqual(values['before_search']['field'], 'Rechnung')
        self.assertEqual(len(values['after_search_while_close']), 1)

    def test_commit_without_active_search_emits_nothing(self):
        from document_search.test_run_addendum_l import search_words_flow
        from types import SimpleNamespace
        from document_search.search.nas_query import NasQuery

        flow, bar, _panel, events = search_words_flow()
        bar.search_input.setText('qy rechung')
        flow.commit_words('qy rechung', {'rechung': ('Rechnung',)}, {})
        self.assertEqual(events, [])
        flow.controls.search_state.active = SimpleNamespace(query=NasQuery(text='qy rechung'))
        flow.commit_words('qy rechung', {'rechung': ('rechung', 'Rechnung')}, {})
        self.assertEqual(events, ['qy rechung'])
        flow.controls.search_state.active = SimpleNamespace(query=NasQuery(text='anderer Text'))
        flow.commit_words('qy rechung', {'rechung': ('Rechnung',)}, {})
        self.assertEqual(len(events), 1)


class MapFieldClearedTests(unittest.TestCase):
    run_map = MapWayTests.run_map
    hits = staticmethod(MapWayTests.hits)

    def test_field_is_cleared_before_typing_and_searched_text_is_reported(self):
        def prefill(window):
            window.search_input.setText('rechnung qy zor Reifen Beleg')

        values = self.run_map(self.hits(), before=prefill)
        self.assertEqual(values['searched'], 'Urlaub')
        self.assertEqual(values['search_field'], 'Urlaub')


class Round0461Tests(unittest.TestCase):
    """The test sequence waits for the right search."""
    run_map = MapWayTests.run_map
    hits = staticmethod(MapWayTests.hits)

    @staticmethod
    def running_until(window, seconds):
        import time
        flow = window.search_flow_part
        original = flow.search_running
        until = time.monotonic() + seconds
        flow.search_running = lambda: time.monotonic() < until or original()

    def test_map_searches_the_new_text_while_the_previous_search_runs(self):
        """No waiting any more; with changed text the button searches again and does not cancel."""
        def previous(window):
            window.search_input.setText('rechnung')
            self.running_until(window, .5)

        values = self.run_map(self.hits(), before=previous)
        self.assertEqual((values['search_field'], values['searched']), ('Urlaub', 'Urlaub'))
        self.assertTrue(values['previous_search_ran'] and values['loaded_while_click'])
        self.assertIn(values['button'], ('Search', 'Update search', 'Search again'))
        self.assertFalse(values['canceled'])

    def test_word_menu_step_sends_nothing_to_the_nas_and_waits_only_for_its_own_search(self):
        from unittest.mock import Mock
        from document_search.test_run_round_0460g import word_menu_before_search_step

        runner = window_runner(self, dictionary=True)
        runner.window.show()
        service = runner.window.search_flow_part.runtime.service
        service.indicate = Mock(side_effect=AssertionError('count on the NAS'))
        service.photos_search = Mock(side_effect=AssertionError('photo search on the NAS'))
        values = word_menu_before_search_step(runner)
        service.indicate.assert_not_called()
        service.photos_search.assert_not_called()
        self.assertEqual(values['counting'], 'unavailable')
        self.assertIn('indicate', values['locked_nas_calls'])
        self.assertEqual(len(values['after_search_while_close']), 1)

    def test_word_menu_step_names_what_it_waited_for(self):
        from unittest.mock import patch
        from document_search import test_run_round_0460g as runde

        runner = window_runner(self, dictionary=True)
        runner.window.show()
        self.running_until(runner.window, 30)
        with patch.object(runde, 'PREVIOUS_SEARCH_SECONDS', .3), \
                self.assertRaisesRegex(AssertionError, 'The search from the previous step is still running'):
            runde.word_menu_before_search_step(runner)


class SearchButtonTests(unittest.TestCase):
    """“Cancel” only while the text is unchanged."""

    def test_caption_follows_dirty_while_searching(self):
        from PySide6.QtWidgets import QApplication
        from document_search.config.settings import Config
        from document_search.ui.search_bar import SearchBar

        QApplication.instance() or QApplication([])
        bar = SearchBar(Config(), window_width=1280)
        self.addCleanup(bar.deleteLater)
        bar.set_searching(True)
        bar.set_dirty(False)
        self.assertEqual(bar.search_button.text(), 'Cancel')
        bar.set_dirty(True)
        caption = 'Search again' if bar.compact else 'Update search'
        self.assertEqual(bar.search_button.text(), caption)
        self.assertTrue(bar.search_button.is_attention())
        bar.set_searching(False)
        self.assertEqual(bar.search_button.text(), caption)

    def test_running_search_unchanged_cancels_changed_searches_again(self):
        from document_search.test_run_round_0460g import search_button_running_step

        runner = window_runner(self)
        runner.window.show()
        values = search_button_running_step(runner)
        self.assertEqual(values['unchanged_button'], 'Cancel')
        self.assertEqual(values['unchanged']['new_jobs'], 0)
        self.assertTrue(values['unchanged']['canceled'])
        self.assertEqual(values['changed']['searched'], 'Synthetische Suche Drei')
        self.assertTrue(values['changed']['ran_while_click'])


class NetworkRestartTests(unittest.TestCase):
    """Not connected, not reachable, checkbox, storage locations, program start."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication
        from document_search.drive import share_autoconnect

        self.app = QApplication.instance() or QApplication([])
        share_autoconnect.reset()
        self.addCleanup(share_autoconnect.reset)

    def test_network_dialog_follows_draft_a_b_c(self):
        from document_search.test_run_round_0460g import network_restart_step

        values = network_restart_step(None)
        self.assertEqual(values['not_connected']['state'], 'In Windows: not connected (W:)')
        self.assertFalse(values['not_connected']['address_change'])
        self.assertEqual(values['connect_failed']['message_kind'], 'warning')
        self.assertEqual(values['mapped']['box'], (True, True, False))
        self.assertEqual(values['connect_calls'], [('W:', True, False)])  # test window without a keyring
        self.assertEqual(values['sign_in_needed']['state'], 'In Windows: not connected (L:) · sign-in needed')
        self.assertFalse(values['sign_in_needed']['address_change'])

    def test_storage_page_rows_buttons_and_quiet_connect(self):
        from document_search.test_run_round_0460g import storage_logins_step

        values = storage_logins_step(None)
        self.assertEqual(values['rows'][1][3], 'not connected · 1 of 2 at start')
        self.assertEqual(values['check_status'], 'Z: not connected')

    def test_autoconnect_rules(self):
        from document_search.test_run_round_0460g import autoconnect_step

        values = autoconnect_step(None)
        self.assertIsNone(values['start'])
        self.assertEqual(values['generated']['results'],
                         {'W:': 'connected', 'M:': 'connected', 'Q:': 'connected', 'P:': 'connected',
                          'X:': 'failed', 'L:': 'failed', 'K:': 'without_password', 'S:': 'connected'})
        self.assertEqual((values['generated']['ways']['S:'], values['generated']['ways']['W:']), ('windows', 'app'))

    def test_setting_is_stored_per_account(self):
        from dataclasses import replace
        from document_search.config.accounts import Account
        from document_search.config.settings import Config

        first = Config(dsm_url='https://nas.example.invalid', username='a').with_account_settings()
        peer = Account.from_config(replace(first, username='b'), name='B')
        config = replace(first, accounts=(*first.accounts, peer))
        changed = config.with_share_autoconnect(peer.id, [('\\\\nas.example\\docker', 'w:')])
        self.assertEqual(changed.share_autoconnect, ())
        self.assertEqual(changed.for_account(peer.id).share_autoconnect, (('\\\\nas.example\\docker', 'W:'),))
        restored = Config.from_settings(changed.to_settings())
        self.assertEqual(restored.for_account(peer.id).share_autoconnect, (('\\\\nas.example\\docker', 'W:'),))
        with self.assertRaises(Exception):
            Config.from_settings({'share_autoconnect': [{'remote': 'C:\\x', 'local': ''}]})

    def test_start_waits_for_first_paint_and_skips_demo_and_non_windows(self):
        from PySide6.QtCore import QObject
        from types import SimpleNamespace
        from unittest.mock import patch
        from document_search.ui import share_autostart

        window = QObject()
        with patch.object(share_autostart, 'os', SimpleNamespace(name='posix')):
            self.assertFalse(share_autostart.schedule(window, demo=True))
            self.assertFalse(share_autostart.schedule(window))
        with patch.object(share_autostart, 'os', SimpleNamespace(name='nt')), \
                patch.object(share_autostart, 'DELAY_MS', 0), patch.object(share_autostart, 'start') as start:
            self.assertFalse(share_autostart.schedule(window, demo=True))
            self.assertTrue(share_autostart.schedule(window))
            self.assertFalse(share_autostart.schedule(window))
            start.assert_not_called()
            self.app.processEvents()
            start.assert_called_once_with(window)

    def test_start_reports_unavailable_windows(self):
        from document_search.config.settings import Config
        from document_search.drive import share_autoconnect
        from document_search.errors import ConfigurationError

        class Broken:
            def native_connections(self, server='', cancelled=None):
                raise ConfigurationError('nur unter Windows')

        events = []
        summary = share_autoconnect.run(Config(), Broken(), record=lambda name, **data: events.append(data))
        self.assertEqual((summary['count'], summary['result']), (0, 'unavailable'))
        self.assertEqual(events[-1]['phase'], 'end')


if __name__ == '__main__':
    unittest.main()
