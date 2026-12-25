"""Search in the Photos spaces with estimated places, albums, topics and dates, and the two local indexes behind it.

The answers come from ``PhotosDouble``: a few invented photos, no NAS. Every request is recorded, because their order
and content belong to the behaviour."""
from contextlib import closing
from datetime import date, datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from document_search.errors import ApiError, ProtocolError, TransportError, UserCancelled
from document_search.photos.albums import AlbumIndex
from document_search.photos.api import PERSONAL, SHARED
from document_search.photos.folder_cache import FolderCache
from document_search.photos.inventory import PhotoInventory
from document_search.photos.search import search_photos
from document_search.search.nas_query import NasQuery

DAY = date(2025, 5, 4)
NOON = int(datetime(2025, 5, 4, 12, tzinfo=timezone.utc).timestamp())


def photo(identifier, name, *, taken=NOON, folder=1, owner=0, **additional):
    row = dict(id=identifier, filename=name, time=taken, folder_id=folder, owner_user_id=owner, filesize=5)
    return dict(row, additional=additional) if additional else row


class PhotosDouble:
    def __init__(self, items=(), *, permission='management', suggestions=(), places=(), filters=None, answers=None):
        self.items = {row['id']: row for row in items}
        self.permission, self.suggestions, self.places = permission, list(suggestions), list(places)
        self.filters, self.answers = filters or {}, answers or {}
        self.requests = []

    def check_cancelled(self):
        pass

    def shared_permission(self):
        return self.permission

    def request(self, space, suffix, method, values, *, version=2):
        self.requests.append((space, suffix, method, values))
        answer = self.answers.get((suffix, method))
        if isinstance(answer, Exception):
            raise answer
        if answer is not None:
            return answer(space, values)
        if suffix == 'Browse.Folder':
            return dict(folder=dict(name='/Trip'))
        if suffix == 'Search.Filter':
            return dict(self.filters, geocoding=self.places)
        if suffix == 'Search.Search':
            return dict(list=self.suggestions)
        rows = list(self.items.values())
        if method == 'get':
            return dict(list=[self.items[identifier] for identifier in values['id'] if identifier in self.items])
        return dict(list=rows[values['offset']:values['offset'] + values['limit']])

    def methods(self):
        return [(suffix, method) for _, suffix, method, _ in self.requests]


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cache = FolderCache(Path(folder.name, 'photos.sqlite3'))

    def inventory(self, rows, *, space=SHARED, places=None):
        with closing(self.cache.connect()) as db, db:
            db.executemany('INSERT INTO inventory VALUES (?, ?, ?, ?, ?)', [
                (space, row['id'], row.get('time'), row.get('filename'), json.dumps(row)) for row in rows])
            if places is not None:
                db.execute('INSERT INTO photo_places VALUES (?, ?)', (space, json.dumps(places)))
        return PhotoInventory(self.cache)


def near(identifier, city, latitude, *, district='', taken=NOON):
    return photo(identifier, f'{identifier}.jpg', taken=taken, gps=dict(latitude=latitude, longitude=9.0),
                 address=dict(city=city, district=district))


class EstimatedPlaceTests(Folder):
    def test_most_photos_of_the_days_around_decide(self):
        rows = [near(1, 'Beispielstadt', 48.0), near(2, 'Beispielstadt', 49.0), near(3, 'Musterdorf', 50.0),
                near(4, 'Musterdorf', 50.0, taken=NOON + 3 * 86400), photo(5, '5.jpg'),
                photo(6, '6.jpg', gps=dict(latitude=50.0, longitude=9.0), address=5)]
        inventory = self.inventory(rows)
        self.assertEqual(inventory.inferred(SHARED, DAY, days=0, share=50), ('Beispielstadt', (48.5, 9.0)))
        self.assertIsNone(inventory.inferred(SHARED, DAY, days=0, share=51))
        self.assertIsNone(inventory.inferred(PERSONAL, DAY, days=0, share=1))
        self.assertIsNone(inventory.inferred(SHARED, date(2025, 5, 9), days=1, share=1))

    def test_district_is_named_only_if_it_reaches_the_share_too(self):
        rows = [near(1, 'Beispielstadt', 48.0, district='Nord'), near(2, 'Beispielstadt', 49.0, district='Nord'),
                near(3, 'Beispielstadt', 50.0)]
        inventory = self.inventory(rows)
        self.assertEqual(inventory.inferred(SHARED, DAY, days=0, share=60), ('Nord, Beispielstadt', (48.5, 9.0)))
        self.assertEqual(inventory.inferred(SHARED, DAY, days=0, share=70), ('Beispielstadt', (49.0, 9.0)))

    def test_photos_without_a_city_give_no_place(self):
        inventory = self.inventory([photo(1, '1.jpg', gps=dict(latitude=48.0, longitude=9.0))])
        self.assertIsNone(inventory.inferred(SHARED, DAY, days=1, share=1))

    def test_dates_from_file_names_and_place_names(self):
        rows = [photo(1, 'IMG-20250504-WA0001.jpg', taken=NOON + 5 * 86400), photo(2, 'IMG-20250504-WA0002.jpg'),
                photo(3, 'IMG-20250601-WA0003.jpg'), photo(4, 'plain.jpg')]
        tree = [dict(name='Land', children=[dict(display_name='Beispielstadt'), 5, {}]), 'x']
        inventory = self.inventory(rows, places=tree)
        self.assertEqual([row['id'] for row in inventory.named_dates(SHARED, DAY, DAY)], [1])
        self.assertEqual({row['id'] for row in inventory.named_dates(SHARED, None, None)}, {1, 3})
        self.assertEqual(inventory.place_names((SHARED, PERSONAL)), ('Land', 'Land · Beispielstadt'))


class AlbumIndexTests(Folder):
    def albums(self, own=(), shared=(), members=()):
        def items(_, values):
            answer = members.get(values.get('album_id', values.get('passphrase')), []) if members else []
            if isinstance(answer, Exception):
                raise answer
            return dict(list=answer)
        return PhotosDouble(answers={('Browse.Album', 'list'): lambda *_: dict(list=list(own)),
                                     ('Sharing.Misc', 'list_shared_with_me_album'): lambda *_: dict(list=list(shared)),
                                     ('Browse.Item', 'list'): items})

    def test_members_are_kept_per_space_and_read_again_only_after_a_change(self):
        own = [dict(id=7, name='Trip', version=1, item_count=2), dict(id=8, name=''), dict(id='9', name='No number')]
        shared = [dict(passphrase='secret-word', name='Given', version=1), dict(passphrase='', name='Empty')]
        members = {7: [photo(1, 'a.jpg'), photo(2, 'b.jpg', owner=5), dict(id='x')], 'secret-word': [photo(1, 'a.jpg')]}
        index, api = AlbumIndex(self.cache), self.albums(own, shared, members)
        index.refresh(api, shared=True)
        self.assertEqual(index.names(), ('Given', 'Trip'))
        self.assertEqual((index.memberships(SHARED, 1), index.memberships(PERSONAL, 2)), (('Given', 'Trip'), ('Trip',)))
        count = len(api.requests)
        index.refresh(api, shared=True)
        self.assertEqual(len(api.requests), count)
        again = self.albums([dict(own[0], name='Renamed')], [], members)
        AlbumIndex(self.cache).refresh(again, shared=True)
        self.assertEqual(again.methods(), [('Browse.Album', 'list'), ('Sharing.Misc', 'list_shared_with_me_album')])
        self.assertEqual((index.names(), index.memberships(SHARED, 1)), (('Renamed',), ('Renamed',)))

    def test_photos_of_the_shared_space_are_left_out_without_permission(self):
        AlbumIndex(self.cache).refresh(self.albums([dict(id=7, name='Trip')], [], {7: [photo(1, 'a.jpg')]}), shared=False)
        self.assertEqual(AlbumIndex(self.cache).memberships(SHARED, 1), ())

    def test_failed_albums_are_skipped_and_an_unavailable_condition_album_is_empty(self):
        own = [dict(id=1, name='Condition', type='condition'), dict(id=2, name='Refused'), dict(id=3, name='Broken'),
               dict(id=4, name='Fine')]
        members = {1: ApiError(950), 2: ApiError(950), 3: ProtocolError(lambda: 'invalid'), 4: [photo(1, 'a.jpg')]}
        index = AlbumIndex(self.cache)
        index.refresh(self.albums(own, [], members), shared=True)
        self.assertEqual(index.names(), ('Condition', 'Fine'))
        with self.assertRaises(UserCancelled):
            AlbumIndex(self.cache).refresh(self.albums(own[3:], [], {4: UserCancelled()}), shared=True)


class SpaceSearchTests(Folder):
    def search(self, api, query, **options):
        options = dict(dict(username='ada', limit=50, spaces=(SHARED,)), **options)
        hits, complete, errors = search_photos(api, query, **options)
        return hits, complete, errors

    def test_shared_space_needs_the_management_permission(self):
        api = PhotosDouble([photo(1, 'a.jpg')], permission='entry')
        self.assertEqual(self.search(api, NasQuery(text='trip', photos=True)), ((), True, ()))
        self.assertEqual(api.requests, [])

    def test_topic_and_album_restrict_the_results_and_name_their_reason(self):
        api = PhotosDouble([photo(1, 'a.jpg', owner=5), photo(2, 'b.jpg', owner=5)],
                           suggestions=[dict(type='concept', id=3, name='Dog'), dict(type='album', id=4, name='Trip')])
        hits, complete, _ = self.search(api, NasQuery(photos=True, photo_concept='Dog', photo_album='Trip'), spaces=(PERSONAL,))
        self.assertTrue(complete)
        self.assertEqual([(hit.name, hit.photo_concepts, hit.photo_albums) for hit in hits],
                         [('a.jpg', (), ('Trip',)), ('b.jpg', (), ('Trip',))])
        self.assertEqual(hits[0].absolute_nas_path, '/homes/ada/Photos/Trip/a.jpg')
        self.assertEqual([values.get('concept_id', values.get('album_id')) for _, _, method, values in api.requests
                          if method == 'list'], [3, 4])

    def test_unavailable_album_is_skipped_but_other_errors_end_the_space(self):
        suggestions = [dict(type='album', id=4, name='Trip')]
        api = PhotosDouble(suggestions=suggestions, answers={('Browse.Item', 'list'): ApiError(950)})
        self.assertEqual(self.search(api, NasQuery(photos=True, photo_album='Trip'), spaces=(PERSONAL,)), ((), True, ()))
        error = ApiError(105)
        api = PhotosDouble(suggestions=suggestions, answers={('Browse.Item', 'list'): error})
        self.assertEqual(self.search(api, NasQuery(photos=True, photo_album='Trip'), spaces=(PERSONAL,)), ((), False, (error,)))

    def test_photos_of_an_album_are_mapped_to_the_space_that_owns_them(self):
        api = PhotosDouble([photo(1, 'a.jpg'), photo(2, 'b.jpg', owner=5)], permission='none',
                           suggestions=[dict(type='album', id=4, name='Trip')])
        query = NasQuery(photos=True, photo_album='Trip')
        self.assertEqual([hit.name for hit in self.search(api, query, spaces=(PERSONAL, SHARED))[0]], ['b.jpg'])
        api.permission = 'management'
        self.assertEqual([hit.share_path for hit in self.search(api, query, spaces=(PERSONAL, SHARED))[0]],
                         ['/photo/Trip/a.jpg', '/home/Photos/Trip/b.jpg'])

    def test_period_without_words_lists_the_photos_of_the_days(self):
        api = PhotosDouble([photo(1, 'a.jpg'), photo(2, 'b.jpg', taken=NOON - 9 * 86400), photo(3, 'text.txt')])
        hits, _, _ = self.search(api, NasQuery(photos=True, date_from='2025-05-01', date_to='2025-05-06'))
        self.assertEqual([hit.name for hit in hits], ['a.jpg'])
        listed = next(values for _, _, method, values in api.requests if method == 'list')
        self.assertLess(listed['start_time'], NOON)
        self.assertGreater(listed['end_time'], NOON)
        contradiction = NasQuery(text='2024', photos=True, date_from='2025-05-01')
        self.assertEqual(self.search(PhotosDouble(), contradiction), ((), True, ()))

    def test_date_from_the_file_name_adds_photos_and_replaces_the_recorded_date(self):
        named = photo(9, 'IMG-20250504-WA0001.jpg', taken=NOON + 40 * 86400)
        api = PhotosDouble([named], answers={('Browse.Item', 'list'): lambda *_: dict(list=[])})
        query = NasQuery(photos=True, date_from='2025-05-04', date_to='2025-05-04')
        inventory = self.inventory([named])
        hits, _, _ = self.search(api, query, inventory=inventory)
        self.assertEqual([(hit.photo_taken, hit.metadata) for hit in hits],
                         [('2025-05-04', (('Taken (from filename)', '2025-05-04'),))])
        self.assertEqual(self.search(api, query, inventory=inventory, use_filename_date=False)[0], ())

    def estimating(self):
        named = photo(9, 'IMG-20250504-WA0001.jpg', taken=NOON + 40 * 86400)
        inventory = self.inventory([named, near(1, 'Beispielstadt', 48.0), near(2, 'Beispielstadt', 48.0)], places=[])
        return PhotosDouble([named]), inventory

    def test_estimated_place_answers_a_place_that_photos_does_not_know(self):
        api, inventory = self.estimating()
        query = NasQuery(photos=True, photo_place='Beispielstadt')
        self.assertEqual(self.search(api, query, inventory=inventory)[0], ())
        hits, complete, _ = self.search(api, query, inventory=inventory, infer=(1, 60))
        self.assertTrue(complete)
        self.assertEqual([(hit.name, hit.photo_places, hit.photo_coordinates, hit.photo_place_inferred) for hit in hits],
                         [('IMG-20250504-WA0001.jpg', ('Beispielstadt (estimated)',), (48.0, 9.0), True)])
        self.assertIn(('Place estimated', 'Beispielstadt (date from filename)'), hits[0].metadata)
        self.assertEqual(self.search(api, NasQuery(photos=True, photo_place='Musterdorf'), inventory=inventory, infer=(1, 60))[0], ())
        self.assertEqual(self.search(api, NasQuery(photos=True, photo_place='Beispielstadt', photo_tag='Dog'),
                                     inventory=inventory, infer=(1, 60))[0], ())

    def test_an_unknown_place_counts_together_with_the_other_filters(self):
        api, inventory = self.estimating()

        def names(place, **filters):
            query = NasQuery(photos=True, photo_place=place, **filters)
            return [hit.name for hit in self.search(api, query, inventory=inventory, infer=(1, 60))[0]]
        for filters in (dict(photo_rating=4), dict(photo_favorite=True)):
            with self.subTest(filters):
                self.assertEqual(names('Beispielstadt', **filters), ['IMG-20250504-WA0001.jpg'])
                self.assertEqual(names('Musterdorf', **filters), [])
        api.answers['Browse.Item', 'list_with_filter'] = lambda *_: dict(list=[])
        self.assertEqual(names('Beispielstadt', photo_rating=5), [])

    def test_estimated_place_answers_a_search_word(self):
        api, inventory = self.estimating()
        hits, _, _ = self.search(api, NasQuery(text='beispielstadt', photos=True), inventory=inventory, infer=(1, 60))
        self.assertEqual([hit.name for hit in hits], ['IMG-20250504-WA0001.jpg'])
        self.assertEqual(self.search(api, NasQuery(text='musterdorf', photos=True), inventory=inventory, infer=(1, 60))[0], ())

    def test_failed_details_keep_the_photo_and_report_the_search_as_incomplete(self):
        error = TransportError('invented')
        api = PhotosDouble([photo(1, 'a.jpg')], answers={('Browse.Item', 'get'): error})
        hits, complete, errors = self.search(api, NasQuery(photos=True, photo_favorite=True))
        self.assertEqual(([hit.name for hit in hits], complete, errors), (['a.jpg'], False, (error,)))
        api.answers['Browse.Item', 'get'] = UserCancelled()
        with self.assertRaises(UserCancelled):
            self.search(api, NasQuery(photos=True, photo_favorite=True))

    def test_photos_before_an_invalid_folder_are_kept(self):
        rows = [photo(1, 'a.jpg'), photo(2, 'b.jpg', folder=2)]
        api = PhotosDouble(rows, answers={('Browse.Folder', 'get'): lambda _, values: dict(
            folder=dict(name='/Trip' if values['id'] == 1 else 'invalid'))})
        hits, complete, errors = self.search(api, NasQuery(photos=True, photo_rating=4))
        self.assertEqual(([hit.name for hit in hits], complete, len(errors)), (['a.jpg'], False, 1))
        filtered = next(values for _, _, method, values in api.requests if method == 'list_with_filter')
        self.assertEqual(filtered['rating'], [4, 5])


class StagedStepsTests(unittest.TestCase):
    def test_steps_of_the_test_run_for_the_indexes_and_the_rating(self):
        from document_search.test_run_photos import photo_album_step, photo_inventory_step, photo_rating_step

        self.assertEqual(photo_rating_step()['results'], 4)
        self.assertEqual(photo_album_step()['mappings'], 2)
        self.assertTrue(photo_inventory_step()['per_diff_removed'])


if __name__ == '__main__':
    unittest.main()
