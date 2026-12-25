"""Messages of the web map and the points sent to it."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from document_search import diagnostics
from document_search.errors import SearchError
from document_search.search.models import SearchHit
from document_search.ui import photo_map
from tests import test_ui as fixture

HANDLERS = ('select_points', 'set_bounds', 'set_group', 'choose_photo', 'fit', 'clear_group', 'show_without_location',
            'set_follow', 'couple', 'set_position', 'set_list_mode', 'toggle_detached', 'show_tile_settings', 'show_menu')


class PhotoMapEventTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    wait = fixture.UiTests.wait

    def setUp(self):
        fixture.UiTests.setUp(self)
        self.view = photo_map.PhotoMap(self.window)
        self.addCleanup(self.view.shutdown)

    tearDown = fixture.UiTests.tearDown

    def reply(self, key, value):
        """The methods called by the message, with their arguments."""
        calls = []
        def record(name):
            return lambda *args: calls.append((name, *args))
        with patch.multiple(self.view, **{name: record(name) for name in HANDLERS}):
            self.view.reply(key, value)
        return calls

    def test_events_call_their_method(self):
        for event, call in (
            ({'type': 'select', 'ids': ['a'], 'toggle': 1}, ('select_points', ['a'], True)),
            ({'type': 'select'}, ('select_points', (), False)),
            ({'type': 'viewport', 'bounds': [1, 2, 3, 4]}, ('set_bounds', [1, 2, 3, 4])),
            ({'type': 'group', 'ids': ['a']}, ('set_group', ['a'])),
            ({'type': 'photo', 'ids': ['a']}, ('choose_photo', ['a'])),
            ({'type': 'photo'}, ('choose_photo', ())),
            ({'type': 'fit'}, ('fit',)),
            ({'type': 'clear_group'}, ('clear_group',)),
            ({'type': 'without_location'}, ('show_without_location',)),
            ({'type': 'follow', 'enabled': 1}, ('set_follow', True)),
            ({'type': 'crop'}, ('couple', False)),
            ({'type': 'position', 'value': 'left'}, ('set_position', 'left')),
            ({'type': 'list_mode', 'value': 'compact'}, ('set_list_mode', 'compact')),
            ({'type': 'detach'}, ('toggle_detached',)),
            ({'type': 'tile_settings'}, ('show_tile_settings',)),
            ({'type': 'menu', 'right': 5, 'bottom': 6}, ('show_menu', 5, 6)),
        ):
            with self.subTest(event=event):
                self.assertEqual(self.reply('events', [event]), [call])

    def test_position_only_inside_the_main_window(self):
        with patch.object(self.view, 'detached', object()):
            self.assertEqual(self.reply('events', [{'type': 'position', 'value': 'left'}]), [])

    def test_unknown_messages_are_ignored_and_order_is_kept(self):
        self.assertEqual(self.reply('events', ['text', {'type': 'other'}, {}, {'type': 'fit'}, {'type': 'detach'}]),
                         [('fit',), ('toggle_detached',)])
        for key, value in (('events', {}), ('bounds', {}), ('labels', []), ('other', [])):
            self.assertEqual(self.reply(key, value), [])

    def test_direct_answers(self):
        self.assertEqual(self.reply('bounds', [1]), [('set_bounds', [1])])
        self.reply('acceptance', {'result': 1})
        self.assertEqual(self.view.acceptance_result, {'result': 1})
        self.reply('labels', {'empty': 'x' * 300, 'loading': None, 'empty_shown': True})
        self.assertEqual(self.view.web_labels, {'empty': 'x' * 200, 'loading': '', 'empty_shown': True})

    def test_script_errors_are_logged_by_kind_only(self):
        with patch.object(diagnostics, 'event') as event:
            self.reply('events', [{'type': 'error', 'kind': 'script', 'text': 'private'}, {'type': 'error', 'kind': 'other'}])
        event.assert_called_once_with('photo_map_error', phase='javascript', kind='script')

    def test_points_need_a_position_on_earth_and_an_account_for_the_preview(self):
        def hit(name, position, account='a'):
            return SearchHit(name, '/photo/' + name, '', False, 'jpg', photo_coordinates=position, account_id=account)
        rows = [(hit('good.jpg', (50, 10)), None), (hit('north.jpg', (91, 10)), None), (hit('none.jpg', None), None),
                (hit('nan.jpg', (float('nan'), 10)), None), (hit('gone.jpg', (1, 2), 'b'), None)]
        service = object()
        def service_for_hit(item):
            if item.account_id == 'b':
                raise SearchError('gone')
            return service
        with patch.object(photo_map, 'projected_photo_rows', return_value=rows), \
                patch.object(self.view, 'map_filters', return_value=None), \
                patch.object(self.window, '_runtime', SimpleNamespace(service_for_hit=service_for_hit)):
            self.view.update_points()
        self.assertEqual([(point['name'], point['lat'], point['lon']) for point in self.view.points],
                         [('good.jpg', 50, 10), ('gone.jpg', 1, 2)])
        self.assertEqual([source[2] for source in self.view.sources.values()], [service])


if __name__ == '__main__':
    unittest.main()
