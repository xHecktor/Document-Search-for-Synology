"""Test run steps and logic, offscreen."""
import unittest
from functools import partial
from unittest.mock import patch

from tests import test_test_run as fixture


def step(action, **values):
    return dict(action=action, **values)


class MapStartTests(unittest.TestCase):
    setUpClass = classmethod(fixture.UiScenarioTests.setUpClass.__func__)
    setUp = fixture.UiScenarioTests.setUp
    tearDown = fixture.UiScenarioTests.tearDown

    def run_steps(self, steps, **kwargs):
        from document_search import test_run_map_start, test_run_photo_map

        with patch.object(test_run_map_start, 'map_start_step',
                          partial(test_run_map_start.map_start_step, verify_webview=False)), \
                patch.object(test_run_photo_map, 'map_step',
                             partial(test_run_photo_map.map_step, verify_webview=False)), \
                patch('document_search.ui.photo_map.embedded_map_available', return_value=False):
            return fixture.UiScenarioTests.run_steps(self, steps, **kwargs)

    def test_map_start_defers_webview_and_shows_map_after_first_batch(self):
        saved = self.window.layout_settings.value('result_view')
        code, report = self.run_steps([step('map_start')])
        self.assertEqual(code, 0, report)
        values = report['steps'][0]['values']
        self.assertTrue(values['map_new'])
        self.assertEqual(values['map_points'], 6)
        self.assertEqual(self.window.tiles.mode, 'compact')
        self.assertEqual(self.window.layout_settings.value('result_view'), saved)
        self.assertFalse(self.window.model.rows)

    def test_selection_and_groups_while_search_is_loading(self):
        code, report = self.run_steps([step('map_during_search')])
        self.assertEqual(code, 0, report)
        values = report['steps'][0]['values']
        self.assertEqual(values['map_points_first_package'], 6)
        self.assertEqual(values['map_points_end'], 18)
        self.assertTrue(values['selection_kept'] and values['still_loading'])
        self.assertFalse(self.window._search_progress.loading)

    def test_map_view_step_with_native_menu_and_single_photo(self):
        code, report = self.run_steps([step('map_view')], timeout_s=20)
        self.assertEqual(code, 0, report)
        values = report['steps'][0]['values']
        self.assertIn('Right of map', values['map_menu'])

    def test_view_menu_outline_step(self):
        from document_search.test_run_review import check_view_menu
        view = self.window.application_menus[2]
        view.aboutToShow.emit()
        check_view_menu(view)

    def test_suggestions_start_with_all_corrections(self):
        code, report = self.run_steps([step('suggestions_all_corrections')])
        self.assertEqual(code, 0, report)

    def test_map_start_with_tiles_and_narrow_saved_split(self):
        # Tiles next to the map: the saved split “917,40” is limited.
        settings = self.window.layout_settings
        settings.setValue('photo_map/list_mode', 'tiles_medium')
        settings.setValue('photo_map/list_position', 'right')
        self.window.resize(1200, 800)
        code, report = self.run_steps([step('map_start')])
        self.assertEqual(code, 0, report)
        values = report['steps'][0]['values']
        self.assertEqual(values['list'], 'tiles_medium')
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
        # No AttributeError when starting in the map view.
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
        from document_search.test_run_addendum_l import spelling_start_step
        values = spelling_start_step()
        self.assertEqual([word.casefold() for word in values['markings']], ['reifn', 'rechung'])
        self.assertTrue(values['outdated_discarded'])


    def test_photo_sidebar_groups_and_group_search(self):
        from document_search.test_run_addendum_l import photo_sidebar_step
        values = photo_sidebar_step()
        self.assertEqual(values['groups'], ['photo_places', 'photo_people', 'photo_tags', 'photo_capture'])
        self.assertEqual(values['shortened_to'], 2)

    def test_sidebar_step_with_photo_groups(self):
        from document_search.test_run_0441 import result_filter_sidebar_step
        result_filter_sidebar_step()


    def test_related_terms_per_word_and_shares(self):
        from document_search.test_run_addendum_l import mapping_disconnect_step, share_account_step
        self.assertEqual(share_account_step()['foreign'], '–')  # a foreign connection does not count
        self.assertEqual(mapping_disconnect_step()['split'], 'X:')


class SearchWordsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_search_words_row_and_menu(self):
        from document_search.test_run_addendum_l import search_words_step
        values = search_words_step()
        # “Rechnung” is in the field as the meant word, “rechung” is searched as well.
        self.assertEqual(values['searched'], 'qy zor reifn (Rechnung OR rechung OR Beleg)')
        self.assertIn('“Rechnung” (or rechung, Beleg)', values['searched_for'])

    def test_spelling_notice_uses_word_menu(self):
        from document_search.test_run_0441 import spelling_notice_step
        self.assertEqual(spelling_notice_step()['both_searches'], 'qy zor (Reifen OR reifn) rechung')

    def test_related_section_is_not_in_sidebar(self):
        from document_search.ui.result_filter_panel import ResultFilterPanel
        panel = ResultFilterPanel(None)
        self.addCleanup(panel.deleteLater)
        self.assertTrue(panel.related_holder.isHidden())


class SmbOwnerTests(unittest.TestCase):
    def test_owner_by_home_listing(self):
        from document_search.test_run_addendum_l import smb_owner_step
        self.assertTrue(smb_owner_step()['windows_user_ignored'])

    def test_ambiguous_or_unreadable_home_is_unknown(self):
        from document_search.drive.smb_owner import owner_match
        self.assertIsNone(owner_match(None, {'a': frozenset()})[0])
        self.assertIsNone(owner_match(frozenset(), {'a': frozenset(), 'b': frozenset()})[0])
        self.assertEqual(owner_match(frozenset({'x'}), {'a': frozenset({'x'}), 'b': None})[0], 'a')


class StorageSwitchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_mapping_dialog_after_0451d(self):
        from document_search.test_run_addendum_l import mapping_dialog_step
        self.assertEqual(mapping_dialog_step()['button'], 'Connect (drive Y:) …')

    def test_shares_tool_after_0451d(self):
        from document_search.test_run_addendum_l import shares_tool_step
        self.assertEqual(shares_tool_step()['assign'][0], '/music')

    def test_storage_page_after_0451d(self):
        from document_search.test_run_addendum_l import storage_page_step
        self.assertEqual(storage_page_step()['actions'][1], 'logout, manage')

    def test_drafts_survive_switch_and_reload(self):
        from document_search.test_run_addendum_l import storage_switch_step
        self.assertTrue(storage_switch_step()['both_accounts_saved'])


class PhotosAccountsTests(unittest.TestCase):
    def test_two_accounts_and_contained_failure(self):
        from document_search.test_run_addendum_l import photos_accounts_step
        values = photos_accounts_step()
        self.assertEqual(values['accounts'], 2)
        self.assertTrue(values['error_place'].startswith('photos/'))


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
                raise TransportError('timeout', kind='timeout')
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
