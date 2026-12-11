"""Auftrag 42, Teil L (Nachtrag 6): Testlauf-Schritte und Logik offscreen."""
import unittest
from functools import partial
from unittest.mock import patch

from tests import test_testlauf as fixture


def step(action, **values):
    return dict(aktion=action, **values)


class MapStartTests(unittest.TestCase):
    setUpClass = classmethod(fixture.UiScenarioTests.setUpClass.__func__)
    setUp = fixture.UiScenarioTests.setUp
    tearDown = fixture.UiScenarioTests.tearDown

    def run_steps(self, steps, **kwargs):
        from document_search import testlauf_karte_start, testlauf_photo_map

        with patch.object(testlauf_karte_start, 'map_start_step',
                          partial(testlauf_karte_start.map_start_step, verify_webview=False)), \
                patch.object(testlauf_photo_map, 'map_step',
                             partial(testlauf_photo_map.map_step, verify_webview=False)), \
                patch('document_search.ui.photo_map.embedded_map_available', return_value=False):
            return fixture.UiScenarioTests.run_steps(self, steps, **kwargs)

    def test_map_start_defers_webview_and_shows_map_after_first_batch(self):
        saved = self.window.layout_settings.value('result_view')
        code, report = self.run_steps([step('karten_start')])
        self.assertEqual(code, 0, report)
        values = report['schritte'][0]['messwerte']
        self.assertTrue(values['karte_neu'])
        self.assertEqual(values['kartenpunkte'], 6)
        self.assertEqual(self.window.tiles.mode, 'compact')
        self.assertEqual(self.window.layout_settings.value('result_view'), saved)
        self.assertFalse(self.window.model.rows)

    def test_selection_and_groups_while_search_is_loading(self):
        code, report = self.run_steps([step('karten_waehrend_suche')])
        self.assertEqual(code, 0, report)
        values = report['schritte'][0]['messwerte']
        self.assertEqual(values['kartenpunkte_erstes_paket'], 6)
        self.assertEqual(values['kartenpunkte_ende'], 18)
        self.assertTrue(values['auswahl_erhalten'] and values['laedt_noch'])
        self.assertFalse(self.window._search_progress.loading)

    def test_map_view_step_with_native_menu_and_single_photo(self):
        code, report = self.run_steps([step('karten_ansicht')], timeout_s=20)
        self.assertEqual(code, 0, report)
        values = report['schritte'][0]['messwerte']
        self.assertIn('Rechts von der Karte', values['kartenmenue'])

    def test_view_menu_outline_step(self):
        from document_search.testlauf_sichtung import check_view_menu
        view = self.window.application_menus[2]
        view.aboutToShow.emit()
        check_view_menu(view)

    def test_suggestions_start_with_all_corrections(self):
        code, report = self.run_steps([step('vorschlaege_alle_korrekturen')])
        self.assertEqual(code, 0, report)

    def test_map_start_with_tiles_and_narrow_saved_split(self):
        # Teil M6/M10: Kacheln neben der Karte, gespeicherte Aufteilung „917,40“ wird begrenzt.
        settings = self.window.layout_settings
        settings.setValue('photo_map/list_mode', 'tiles_medium')
        settings.setValue('photo_map/list_position', 'right')
        self.window.resize(1200, 800)
        code, report = self.run_steps([step('karten_start')])
        self.assertEqual(code, 0, report)
        values = report['schritte'][0]['messwerte']
        self.assertEqual(values['liste'], 'tiles_medium')
        initial = self.window.tiles.mode
        self.window.set_result_view('map', save=False)
        self.window.connection_notice.select_page(self.window.tiles.stack)
        view = self.window.tiles.photo_map
        view.splitter.setSizes([917, 40])
        view.enforce_map_size()
        sizes = view.splitter.sizes()
        index = view.splitter.indexOf(view.surface)
        self.assertEqual(len(sizes), 2)
        self.assertGreaterEqual(sizes[index], min(320, round(sum(sizes) * .4)))
        self.window.set_result_view(initial, save=False)

    def test_tile_mode_before_map_exists(self):
        # Teil M7: kein AttributeError beim Start in der Kartenansicht.
        tiles = self.window.tiles
        tiles.__dict__.pop('photo_map', None)
        tiles.mode = 'map'
        self.window.layout_settings.setValue('photo_map/list_mode', 'tiles_medium')
        self.assertEqual(tiles.tile_mode, 'tiles_medium')
        tiles.mode = 'compact'

    def test_hidden_map_is_started_when_shown(self):
        window = self.window
        window.set_result_view('map', save=False)
        view = window.tiles.photo_map
        self.assertTrue(view.start_pending)
        window.connection_notice.select_page(window.tiles.stack)
        self.assertFalse(view.start_pending)

    def test_closing_ignores_queued_map_load_and_cancels_the_active_start(self):
        from unittest.mock import Mock

        from PySide6.QtGui import QShowEvent

        window = self.window
        window.set_result_view('map', save=False)
        view = window.tiles.photo_map
        service, webview, container = Mock(), Mock(), Mock()
        view.service, view.webview, view.container = service, webview, container
        view.load_timer.start(10_000)
        window.closing = True
        try:
            view.timer.stop()
            view.showEvent(QShowEvent())
            view.start()
            view.load_webview()
            webview.setSource.assert_not_called()
            self.assertFalse(view.timer.isActive())
            view.shutdown()
        finally:
            window.closing = False
        self.assertFalse(view.load_timer.isActive())
        self.assertFalse(view.start_pending)
        self.assertTrue(view.closed.is_set())
        self.assertIsNone(view.webview)
        service.close.assert_called_once()
        container.deleteLater.assert_called_once()


class SpellingStartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_deferred_spelling_is_resumed_after_sources_ready(self):
        from document_search.testlauf_nachtrag_l import spelling_start_step
        values = spelling_start_step()
        self.assertEqual([word.casefold() for word in values['markierungen']], ['reifn', 'rechung'])
        self.assertTrue(values['veraltet_verworfen'])


    def test_photo_sidebar_groups_and_group_search(self):
        from document_search.testlauf_nachtrag_l import photo_sidebar_step
        values = photo_sidebar_step()
        self.assertEqual(values['gruppen'], ['Orte', 'Personen', 'Tags', 'Aufnahme'])
        self.assertEqual(values['gekuerzt_auf'], 2)

    def test_sidebar_step_with_photo_groups(self):
        from document_search.testlauf_0441 import result_filter_sidebar_step
        result_filter_sidebar_step()


    def test_related_terms_per_word_and_shares(self):
        from document_search.testlauf_nachtrag_l import mapping_disconnect_step, share_account_step
        self.assertEqual(share_account_step()['fremd'], '–')  # Teil R1: fremde Verbindung zählt nicht
        self.assertEqual(mapping_disconnect_step()['getrennt'], 'X:')


class SearchWordsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_search_words_row_and_menu(self):
        from document_search.testlauf_nachtrag_l import search_words_step
        values = search_words_step()
        # Teil S-b (0452e): „Rechnung“ steht gemeint im Feld, „rechung“ wird mitgesucht.
        self.assertEqual(values['gesucht'], 'qy zor reifn (Rechnung OR rechung OR Beleg)')
        self.assertIn('„Rechnung“ (oder rechung, Beleg)', values['gesucht_wird'])

    def test_spelling_notice_uses_word_menu(self):
        from document_search.testlauf_0441 import spelling_notice_step
        self.assertEqual(spelling_notice_step()['beide_suchen'], 'qy zor (Reifen OR reifn) rechung')

    def test_related_section_is_not_in_sidebar(self):
        from document_search.ui.result_filter_panel import ResultFilterPanel
        panel = ResultFilterPanel(None)
        self.addCleanup(panel.deleteLater)
        self.assertTrue(panel.related_holder.isHidden())


class SmbOwnerTests(unittest.TestCase):
    def test_owner_by_home_listing(self):
        from document_search.testlauf_nachtrag_l import smb_owner_step
        self.assertTrue(smb_owner_step()['windows_benutzer_ignoriert'])

    def test_ambiguous_or_unreadable_home_is_unknown(self):
        from document_search.drive.smb_owner import match_owner
        self.assertIsNone(match_owner(None, {'a': frozenset()}))
        self.assertIsNone(match_owner(frozenset(), {'a': frozenset(), 'b': frozenset()}))
        self.assertEqual(match_owner(frozenset({'x'}), {'a': frozenset({'x'}), 'b': None}), 'a')


class StorageSwitchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_mapping_dialog_after_0451d(self):
        from document_search.testlauf_nachtrag_l import mapping_dialog_step
        self.assertEqual(mapping_dialog_step()['knopf'], 'Verbinden (Laufwerk Y:) …')

    def test_shares_tool_after_0451d(self):
        from document_search.testlauf_nachtrag_l import shares_tool_step
        self.assertEqual(shares_tool_step()['zuordnen'][0], '/music')

    def test_storage_page_after_0451d(self):
        from document_search.testlauf_nachtrag_l import storage_page_step
        self.assertEqual(storage_page_step()['aktionen'][1], 'Abmelden …, Netzwerkfreigaben verwalten …')

    def test_drafts_survive_switch_and_reload(self):
        from document_search.testlauf_nachtrag_l import storage_switch_step
        self.assertTrue(storage_switch_step()['beide_konten_gespeichert'])


class PhotosAccountsTests(unittest.TestCase):
    def test_two_accounts_and_contained_failure(self):
        from document_search.testlauf_nachtrag_l import photos_accounts_step
        values = photos_accounts_step()
        self.assertEqual(values['konten'], 2)
        self.assertTrue(values['fehler_ort'].startswith('photos/'))


class DriveRetryTests(unittest.TestCase):
    def test_drive_search_retries_once_with_twenty_seconds(self):
        import threading
        from types import SimpleNamespace
        from unittest.mock import patch
        from document_search.config.settings import Config
        from document_search.drive.api import DriveResult
        from document_search.errors import TransportError
        from document_search.search.nas_query import NasQuery
        from document_search.search.service import DocumentService

        service = DocumentService(Config.from_settings({'dsm_url': 'https://nas.example.invalid', 'username': 'tester'}))
        transport = SimpleNamespace(timeout=8)
        api = SimpleNamespace(client=SimpleNamespace(transport=transport))
        calls, events = [], []

        def execute(*args, **kwargs):
            calls.append(transport.timeout)
            if len(calls) == 1:
                raise TransportError('Zeitüberschreitung', kind='timeout')
            return DriveResult()

        with patch.object(service, 'drive_api', return_value=api), \
                patch.object(service, 'drive_supported', return_value=True), \
                patch('document_search.drive.query.execute', execute), \
                patch('document_search.search.service.event', lambda name, **values: events.append((name, values))):
            ok, result, _ = service.drive_search(NasQuery(text='Probe'), threading.Event())
        self.assertTrue(ok)
        self.assertEqual(calls, [8, 20])
        self.assertEqual(transport.timeout, 8)
        self.assertIn(('search_retry', {'source': 'drive', 'kind': 'timeout', 'timeout_seconds': 20}), events)


if __name__ == '__main__':
    unittest.main()
