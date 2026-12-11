"""Auftrag 42, Runde nach 0460g (01.12.2026): Punkte 1 bis 4."""
import unittest

from tests.test_nachtrag_42_r import MapWayTests, window_runner


class WordLineEmptyTests(unittest.TestCase):
    def test_label_and_empty_text_share_one_line_in_the_main_window(self):
        from document_search.testlauf_runde_0460g import word_line_empty_step

        runner = window_runner(self)
        runner.window.show()
        values = word_line_empty_step(runner)
        self.assertEqual(values['leertext'], 'noch nichts eingegeben')
        self.assertEqual(values['oberkante'][0], values['oberkante'][1])
        self.assertEqual(values['umbruch'], (False, False))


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
        from document_search.testlauf_runde_0460g import history_typing_step

        values = history_typing_step(self.runner_with_history())
        self.assertTrue(values['leer_geklickt_offen'])
        self.assertEqual(values['offen_nach_taste'], [False] * 4)
        self.assertEqual(values['offen_beim_warten_ms'], [])
        self.assertTrue(values['pfeil_oeffnet'])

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
        """Ursache: QLineEdit ruft nach ``textEdited`` selbst ``complete()`` mit dem alten Modell auf."""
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
        from document_search.testlauf_runde_0460g import word_menu_before_search_step

        runner = window_runner(self, dictionary=True)
        runner.window.show()
        values = word_menu_before_search_step(runner)
        self.assertEqual(values['vor_suche']['suchauftraege'], 0)
        self.assertEqual(values['vor_suche']['zeile'], ('Rechnung', 'choice'))
        self.assertEqual(values['vor_suche']['feld'], 'Rechnung')
        self.assertEqual(len(values['nach_suche_beim_schliessen']), 1)

    def test_commit_without_active_search_emits_nothing(self):
        from document_search.testlauf_nachtrag_l import search_words_flow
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
        self.assertEqual(values['gesucht'], 'Urlaub')
        self.assertEqual(values['suchfeld'], 'Urlaub')


class Round0461Tests(unittest.TestCase):
    """Runde nach 0461 (a, b): Testablauf wartet auf die richtige Suche."""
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
        """Runde nach 0461b (1): kein Warten mehr; geänderter Text → Knopf sucht neu, bricht nicht ab."""
        def previous(window):
            window.search_input.setText('rechnung')
            self.running_until(window, .5)

        values = self.run_map(self.hits(), before=previous)
        self.assertEqual((values['suchfeld'], values['gesucht']), ('Urlaub', 'Urlaub'))
        self.assertTrue(values['vorige_suche_lief'] and values['lud_beim_klick'])
        self.assertIn(values['knopf'], ('Suchen', 'Suche aktualisieren', 'Neu suchen'))
        self.assertFalse(values['abgebrochen'])

    def test_word_menu_step_sends_nothing_to_the_nas_and_waits_only_for_its_own_search(self):
        from unittest.mock import Mock
        from document_search.testlauf_runde_0460g import word_menu_before_search_step

        runner = window_runner(self, dictionary=True)
        runner.window.show()
        service = runner.window.search_flow_part.runtime.service
        service.indicate = Mock(side_effect=AssertionError('Zählung an der NAS'))
        service.photos_search = Mock(side_effect=AssertionError('Fotosuche an der NAS'))
        values = word_menu_before_search_step(runner)
        service.indicate.assert_not_called()
        service.photos_search.assert_not_called()
        self.assertEqual(values['zaehlung'], 'unavailable')
        self.assertIn('indicate', values['gesperrte_nas_aufrufe'])
        self.assertEqual(len(values['nach_suche_beim_schliessen']), 1)

    def test_word_menu_step_names_what_it_waited_for(self):
        from unittest.mock import patch
        from document_search import testlauf_runde_0460g as runde

        runner = window_runner(self, dictionary=True)
        runner.window.show()
        self.running_until(runner.window, 30)
        with patch.object(runde, 'PREVIOUS_SEARCH_SECONDS', .3), \
                self.assertRaisesRegex(AssertionError, 'Suche aus dem Schritt davor läuft noch'):
            runde.word_menu_before_search_step(runner)


class SearchButtonTests(unittest.TestCase):
    """Runde nach 0461b (1): „Abbrechen“ nur bei unverändertem Text."""

    def test_caption_follows_dirty_while_searching(self):
        from PySide6.QtWidgets import QApplication
        from document_search.config.settings import Config
        from document_search.ui.search_bar import SearchBar

        QApplication.instance() or QApplication([])
        bar = SearchBar(Config(), window_width=1280)
        self.addCleanup(bar.deleteLater)
        bar.set_searching(True)
        bar.set_dirty(False)
        self.assertEqual(bar.search_button.text(), 'Abbrechen')
        bar.set_dirty(True)
        caption = 'Neu suchen' if bar.compact else 'Suche aktualisieren'
        self.assertEqual(bar.search_button.text(), caption)
        self.assertTrue(bar.search_button.is_attention())
        bar.set_searching(False)
        self.assertEqual(bar.search_button.text(), caption)

    def test_running_search_unchanged_cancels_changed_searches_again(self):
        from document_search.testlauf_runde_0460g import search_button_running_step

        runner = window_runner(self)
        runner.window.show()
        values = search_button_running_step(runner)
        self.assertEqual(values['unveraendert_knopf'], 'Abbrechen')
        self.assertEqual(values['unveraendert']['neue_auftraege'], 0)
        self.assertTrue(values['unveraendert']['abgebrochen'])
        self.assertEqual(values['geaendert']['gesucht'], 'Synthetische Suche Drei')
        self.assertTrue(values['geaendert']['lief_beim_klick'])


class NetworkRestartTests(unittest.TestCase):
    """Punkt 5 (Entwurf 0451e): nicht verbunden, nicht erreichbar, Kästchen, Speicherorte, Programmstart."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication
        from document_search.drive import share_autoconnect

        self.app = QApplication.instance() or QApplication([])
        share_autoconnect.reset()
        self.addCleanup(share_autoconnect.reset)

    def test_network_dialog_follows_draft_a_b_c(self):
        from document_search.testlauf_runde_0460g import network_restart_step

        values = network_restart_step(None)
        self.assertEqual(values['nicht_verbunden']['zustand'], 'In Windows: nicht verbunden (W:)')
        self.assertFalse(values['nicht_verbunden']['adresse_aendern'])
        self.assertEqual(values['verbinden_gescheitert']['meldung_art'], 'warning')
        self.assertEqual(values['zugeordnet']['kaestchen'], (True, True, False))
        self.assertEqual(values['verbinden_aufrufe'], [('W:', True, False)])  # Testfenster ohne Schlüsselbund
        self.assertEqual(values['anmeldung_noetig']['zustand'], 'In Windows: nicht verbunden (L:) · Anmeldung nötig')
        self.assertFalse(values['anmeldung_noetig']['adresse_aendern'])

    def test_storage_page_rows_buttons_and_quiet_connect(self):
        from document_search.testlauf_runde_0460g import storage_logins_step

        values = storage_logins_step(None)
        self.assertEqual(values['zeilen'][1][3], 'nicht verbunden · 1 von 2 beim Start')
        self.assertEqual(values['pruefstatus'], 'Z: nicht verbunden')

    def test_autoconnect_rules(self):
        from document_search.testlauf_runde_0460g import autoconnect_step

        values = autoconnect_step(None)
        self.assertIsNone(values['start'])
        self.assertEqual(values['erzeugt']['ergebnisse'],
                         {'W:': 'verbunden', 'M:': 'verbunden', 'Q:': 'verbunden', 'P:': 'verbunden',
                          'X:': 'fehlgeschlagen', 'L:': 'fehlgeschlagen', 'K:': 'ohne_kennwort', 'S:': 'verbunden'})
        self.assertEqual((values['erzeugt']['wege']['S:'], values['erzeugt']['wege']['W:']), ('windows', 'app'))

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
        self.assertEqual((summary['anzahl'], summary['ergebnis']), (0, 'nicht_verfuegbar'))
        self.assertEqual(events[-1]['phase'], 'ende')


if __name__ == '__main__':
    unittest.main()
