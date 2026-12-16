import unittest

from document_search.photos.api import PERSONAL, SHARED, photo_location
from document_search.testlauf_photos import photo_details_step, photo_mapping_step, photo_search_step
from document_search.search.models import SearchHit


class PhotosFolderTests(unittest.TestCase):
    def test_inventory_stamp_handles_units_and_invalid_values(self):
        from unittest.mock import patch
        from document_search.photos.inventory import version_seconds
        from document_search.ui.settings_pages import inventory_stamp as display_inventory_stamp

        seconds = 1_790_000_000
        for stamp in (seconds, seconds * 1_000, str(seconds * 1_000_000)):
            self.assertEqual(version_seconds(stamp), seconds)
            self.assertEqual(display_inventory_stamp(stamp), display_inventory_stamp(seconds))
        for stamp in ('Unsinn', -1, 10**24, None):
            self.assertEqual(display_inventory_stamp(stamp), 'As of unknown')
        with patch('datetime.datetime') as clock:
            clock.fromtimestamp.side_effect = OSError(22, 'synthetic')
            self.assertEqual(display_inventory_stamp(seconds), 'As of unknown')

    def test_folder_index_is_paged_cached_and_separate_per_space(self):
        result = photo_mapping_step()
        self.assertEqual(result['seiten'], 3)
        self.assertEqual(result['abrufe'], 6)
        self.assertTrue(result['ziel_warm_unter_300_ms'])

    def test_file_paths_are_scoped_to_the_owners_personal_space_and_shared_library(self):
        personal = SearchHit('Probe.dng', '/homes/a/Photos/Album/Probe.dng',
                             '/volume1/homes/a/Photos/Album/Probe.dng', False)
        self.assertEqual(photo_location(personal, 'a'), (PERSONAL, '/Album', 'Probe.dng'))
        self.assertIsNone(photo_location(personal, 'b'))
        shared = SearchHit('Probe.jpg', '/photo/Probe.jpg', '', False)
        self.assertEqual(photo_location(shared, 'a'), (SHARED, '/', 'Probe.jpg'))
        other = SearchHit('Probe.jpg', '/drive/Probe.jpg', '', False)
        self.assertIsNone(photo_location(other, 'a'))

    def test_details_fetches_metadata_without_a_file_transfer(self):
        self.assertEqual(photo_details_step()['metadatenfelder'], 8)

    def test_search_filters_both_spaces_and_merges_finder_with_photo_pairs(self):
        result = photo_search_step()
        self.assertEqual(result['aufnahmepaare'], 2)
        self.assertEqual(result['zusammengefuehrt'], 1)


    def test_photo_preferences_roundtrip_and_filenames_use_a_whole_day_tolerance(self):
        from dataclasses import replace
        from datetime import date

        from document_search.config.settings import Config
        from document_search.photos.metadata import filename_capture_date

        config = Config(dsm_url='https://nas.example.invalid', username='synthetic').with_account_settings()
        config = replace(config, photos_personal=False, photos_map_provider='google', photos_pair_raw=False)
        restored = Config.from_settings(config.to_settings())
        self.assertFalse(restored.for_account(restored.account_id).photos_personal)
        self.assertTrue(restored.photos_shared)
        self.assertFalse(restored.photos_pair_raw)
        self.assertEqual(restored.photos_map_provider, 'google')
        filename = 'Erika_IMG-20241120-WA1234.jpg'
        self.assertEqual(filename_capture_date(filename, '2024-11-23'), date(2024, 11, 20))
        self.assertIsNone(filename_capture_date(filename, '2024-11-21'))
        self.assertIsNone(filename_capture_date('VID-20241312-WA0001.mp4', '2024-11-23'))

    def test_photo_facets_are_exact_and_self_excluding(self):
        from dataclasses import replace

        from document_search.search.facets import counts
        from document_search.search.result_filters import ResultFilters

        item = SearchHit('Probe.jpg', '/photo/Probe.jpg', '', False, from_photos=True)
        first = replace(item, photo_tags=('Hund',), photo_places=('Beispielstadt',))
        second = replace(item, photo_tags=('Hunde',), photo_places=('Beispielstadt',))
        selected = ResultFilters(photo_tags=('Hund',))
        self.assertTrue(selected.matches(first, None))
        self.assertFalse(selected.matches(second, None))
        values = counts(((first, None), (second, None)), selected)['photos']
        self.assertEqual(values['photo_tags'], {'Hund': 1, 'Hunde': 1})
        self.assertEqual(values['photo_places'], {'Beispielstadt': 1})

    def test_property_search_combines_a_tag_and_a_path_word(self):
        from threading import Event
        from time import time

        from document_search.api.client import DsmClient
        from document_search.auth.session import Session
        from document_search.photos.api import PhotosApi, PhotosCatalog
        from document_search.photos.search import search_photos
        from document_search.search.nas_query import NasQuery
        from document_search.testlauf_photos import SyntheticPhotos

        backend = SyntheticPhotos()
        api = PhotosApi(DsmClient(backend, session=Session('synthetic', time() + 600, False)),
                        Event(), PhotosCatalog())
        hits, complete, errors = search_photos(api, NasQuery(text='synthetisch album', photos=True),
                                              username='synthetic', limit=50)
        self.assertTrue(complete)
        self.assertFalse(errors)
        self.assertEqual(len(hits), 4)
        self.assertTrue(all(dict(hit.metadata)['Photos-Treffergrund'] == 'Tag: Synthetischer Tag' for hit in hits))
        self.assertTrue(all(method != 'list_item' for _, method in backend.requests))


class PhotosPreviewTests(unittest.TestCase):
    def test_photo_pair_projection_actions_counts_and_selection(self):
        from document_search.testlauf_photos import photo_pair_step

        report = photo_pair_step()
        self.assertEqual(report['facetten'], {'Probe': 1})

    def test_photo_companions_update_open_file_information_after_second_page(self):
        from dataclasses import replace
        from tests.main_parts_fixture import composition

        window = composition(self)
        jpg = SearchHit('Probe.jpg', '/photo/Probe.jpg', '', False, 'jpg',
                        size=300, from_photos=True, photo_taken='2026-11-28')
        dng = replace(jpg, name='Probe.dng', share_path='/photo/Probe.dng', extension='dng', size=900)
        window.model.append_rows(((jpg, None),))
        window.table.selectRow(0)
        window.preview_control_part.present_details(jpg, None)
        self.assertIsNone(window.preview.info.photo_files)

        window.model.append_rows(((dng, None),))
        self.assertEqual(window.selected()[0], jpg)
        section, companions = window.preview.info.photo_files
        self.assertEqual(companions, ((dng, None),))
        form = section.content.itemAt(0).widget()
        fields = {row.label.text(): row.field.text() for row in form.rows}
        self.assertEqual(fields['JPG path'], '/photo/Probe.jpg')
        self.assertEqual(fields['DNG path'], '/photo/Probe.dng')
        self.assertIn('900', fields['DNG size'])

        window.model.pair_photos = False
        window.model.update_photo_pairs()
        self.assertIsNone(window.preview.info.photo_files)

    def test_ordinary_search_merges_with_photos_in_both_arrival_orders(self):
        from dataclasses import replace

        from document_search.config.settings import Config
        from document_search.search.account_search import account_row
        from document_search.ui.results_model import ResultsModel

        account = Config(dsm_url='https://nas.example.invalid', username='synthetic').with_account_settings().accounts[0]
        file = SearchHit('Probe.jpg', '/photo/Album/Probe.jpg', '/volume1/photo/Album/Probe.jpg', False,
                         'jpg', account_id=account.id, account_username=account.username)
        photo = account_row(replace(file, source='photos', from_photos=True, photo_tags=('Probe',)), account, None)
        for pair in ((photo, (file, None)), ((file, None), photo)):
            model = ResultsModel()
            for row in pair:
                model.append_rows((row,))
            self.assertEqual(len(model.rows), 1)
            hit = model.rows[0][0]
            self.assertEqual(hit.source, 'universal')
            self.assertTrue(hit.from_photos)
            self.assertEqual(hit.photo_tags, ('Probe',))

    def test_place_tree_keeps_counts_and_expands_parent_for_restored_selection(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication

        from document_search.ui.photo_places import PhotoPlaceChoices

        app = QApplication.instance() or QApplication([])
        tree = PhotoPlaceChoices()
        labels = {'Beispielland': 2, 'Beispielland · Musterstadt': 1, 'Beispielland · Musterregion': 1}
        tree.sync(labels, ())
        self.assertTrue(tree.rows['Beispielland · Musterstadt'].isHidden())
        tree.sync(labels, ('Beispielland · Musterstadt',))
        self.assertFalse(tree.rows['Beispielland · Musterstadt'].isHidden())
        self.assertEqual(tree.checked_values(), ('Beispielland · Musterstadt',))
        parent = tree.rows['Beispielland']
        self.assertEqual(parent.count.text(), '2')
        self.assertEqual(parent.checkbox.checkState(), Qt.CheckState.PartiallyChecked)
        tree.rows['Beispielland · Musterstadt'].checkbox.click()
        self.assertEqual(parent.checkbox.checkState(), Qt.CheckState.Unchecked)
        tree.close()
        app.processEvents()

    def test_details_for_current_photo_append_to_existing_information(self):
        from PySide6.QtWidgets import QApplication, QLabel
        from document_search.ui.preview.details import PreviewDetails

        app = QApplication.instance() or QApplication([])
        title = QLabel()
        panel = PreviewDetails(title)
        hit = SearchHit('Probe.jpg', '/photo/Album/Probe.jpg', '', False)
        panel.show_details(hit, None, '')
        before = panel.metadata.rowCount()
        panel.show_photos_details((('Tags', '<Synthetischer Tag>'), ('Bewertung', '4')))
        values = [label.text() for label in panel.metadata.findChildren(QLabel)]
        self.assertIn('<Synthetischer Tag>', values)
        self.assertEqual(panel.metadata.rowCount(), before)
        panel.clear_details()
        app.processEvents()
        self.assertEqual(panel.metadata.column.count(), 0)

    def test_tag_only_search_uses_the_window_entry_point_and_sets_photo_filters(self):
        from dataclasses import replace
        from unittest.mock import patch
        from PySide6.QtWidgets import QApplication

        from tests.main_parts_fixture import composition
        from tests.test_ui import UiTests

        window = composition(self)
        self.app = QApplication.instance()
        hit = replace(SearchHit('Probe.jpg', '/photo/Album/Probe.jpg', '/photo/Album/Probe.jpg', False,
                                'jpg', source='photos'), from_photos=True, photo_tags=('Synthetischer Tag',))
        window.nas_filters.set_photos(photo_tag='Synthetischer Tag')
        self.assertTrue(window.search_button.isEnabled())
        with patch.object(window.service, 'photos_search', return_value=(((hit, None),), True, ())) as search:
            window.start_search()
            UiTests.wait(self, lambda: window._search_progress.photos_outcome == 'complete')
        self.assertEqual(search.call_count, 1)
        self.assertEqual(window.count_presentation().photos_matches, 1)
        self.assertFalse(window.count_presentation().universal_applicable)
        self.assertFalse(window.filters.photos_section.isHidden())

    def test_photo_failure_messages_preserve_universal_results(self):
        from unittest.mock import patch

        from PySide6.QtWidgets import QApplication
        from document_search.errors import ApiError
        from document_search.testlauf_photos import photo_failure_step
        from tests.main_parts_fixture import composition
        from tests.test_ui import UiTests, hit, page

        self.assertEqual(photo_failure_step()['fehlerfaelle'], 3)
        window = composition(self)
        self.app = QApplication.instance()
        backend = window.service.client_factory(window.service.vault().session()).transport
        backend.responses = [page([hit('Probe.pdf')])]
        window.nas_filters.set_photos(photo_tag='Synthetischer Tag')
        window.search_input.setText('Probe')
        with patch.object(window.service, 'photos_search', return_value=((), False, (ApiError(105),))):
            window.start_search()
            UiTests.wait(self, lambda: bool(window.model.rows) and window._search_progress.photos_outcome == 'incomplete')
        self.assertEqual(window.model.rows[0][0].source, 'universal')
