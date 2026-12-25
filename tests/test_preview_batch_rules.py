"""Preparing and executing several files at once, for every kind of storage, with a service double."""
from dataclasses import dataclass, field, replace
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from document_search.config.settings import Config
from document_search.drive.paths import Availability, ResolvedPath
from document_search.errors import ConfigurationError, SessionExpired, UserCancelled
from document_search.preview.batch import BatchItem, execute, prepare
from document_search.preview.policy import MAX_DOWNLOAD_BYTES, preview_acquisition_limit
from document_search.search.models import SearchHit

LOCAL = ResolvedPath('/copies/a.txt', True, Availability.LOCAL)
ONLINE = ResolvedPath('/copies/a.txt', True, Availability.ONLINE)
CACHED = ResolvedPath('/copies/a.txt', True, Availability.CACHED)
SHARE = ResolvedPath('/missing/a.txt', False, Availability.UNKNOWN)


def hit(name='a.txt', *, folder='/drive', **changes):
    return replace(SearchHit(name, f'{folder}/{name}', '', False, extension=name.rpartition('.')[2], size=5), **changes)


@dataclass
class ServiceDouble:
    """``routes``: route per path (an exception is raised); every call is noted in ``calls``."""
    routes: dict = field(default_factory=dict)
    transfer_manager: object = None
    calls: list = field(default_factory=list)
    startfile: object = None
    info_size: object = 7

    def __post_init__(self):
        self.config = Config(dsm_url='https://nas.example.invalid')
        self.resolver = SimpleNamespace(validated=self.validated, resolve=lambda path: self.routes.get(path))

    def answer(self, name, value):
        self.calls.append(name)
        if isinstance(value, Exception):
            raise value
        return value

    def route(self, item, cancelled=None):
        return self.answer('route', self.routes.get(item.share_path))

    def validated(self, path):
        return self.answer('validated', self.routes.get(path) or SHARE), None

    def file_station(self, cancelled):
        return SimpleNamespace(info=lambda path: self.answer('info', SimpleNamespace(size=self.info_size, modified='9')))

    def obtain_file(self, item, cancelled, **options):
        return self.answer(('obtain', tuple(sorted(options.items()))), self.obtained)

    def prepare_full_preview(self, item, cancelled):
        return self.answer('request', SimpleNamespace(canonical_path='/real/a.txt', fingerprint='1', size=11))

    def preview_full(self, item, request, cancelled):
        return self.answer('preview_full', 'full')

    def drive_download(self, item, cancelled, *, preview):
        return self.answer(('drive_download', preview), '/copies/a.txt')

    def touch_cached(self, item, route):
        self.calls.append('touch')

    def confirm_preview(self, item):
        self.calls.append('confirm')

    def cache_capacity(self, needed):
        return needed

    def browser_url(self, item, cancelled):
        return 'https://nas.example.invalid/doc'

    def reveal(self, hits):
        self.calls.append(('reveal', len(hits)))

    def open(self, item, *, containing_folder):
        self.calls.append(('open', containing_folder))

    def download_to_folder(self, item, cancelled):
        return 'saved'


def numbers(plan):
    return dict(requests=[item.request for item in plan.items], bytes=plan.total_bytes, unknown=plan.unknown_sizes,
                local=plan.local, skipped=plan.skipped, duplicates=plan.duplicates, space=plan.space)


class Case(unittest.TestCase):
    def plan(self, service, hits, operation):
        return numbers(prepare(service, hits, operation, threading.Event()))

    def check(self, found, **expected):
        self.assertEqual(found, dict(dict(requests=[], bytes=0, unknown=0, local=0, skipped=0, duplicates=0, space=None), **expected))


class PreviewWithTransfersTests(Case):
    def service(self, route=None, **options):
        return ServiceDouble({'/drive/a.txt': route}, transfer_manager=object(), **options)

    def test_way_of_reading_by_route(self):
        self.check(self.plan(self.service(LOCAL), [hit()], 'preview'), local=1)
        self.check(self.plan(self.service(ONLINE), [hit()], 'preview'), requests=['provider-preview'], bytes=5)
        self.check(self.plan(self.service(ResolvedPath('/x', False, Availability.UNKNOWN)), [hit()], 'preview'),
                   requests=['smb-preview'], bytes=5)

    def test_file_without_a_route_is_copied_with_the_size_from_the_nas(self):
        self.check(self.plan(self.service(), [hit(), hit()], 'preview'), requests=['api-copy'], bytes=7, duplicates=1, space=7)
        self.check(self.plan(self.service(info_size=None), [hit()], 'preview'), requests=['api-copy'], unknown=1)
        self.check(self.plan(self.service(info_size=MAX_DOWNLOAD_BYTES + 1), [hit()], 'preview'), skipped=1)
        self.check(self.plan(self.service(), [hit(source='drive', doc_id='7')], 'preview'), requests=['api-copy'], bytes=5, space=5)

    def test_files_without_a_preview_are_skipped(self):
        hits = [hit(readable=False), hit(is_dir=True), hit('a.mp4')]
        self.check(self.plan(self.service(), hits, 'preview'), skipped=3)


class DownloadTests(Case):
    def test_sources(self):
        service = ServiceDouble({'/drive/a.txt': LOCAL, '/drive/b.txt': ONLINE})
        hits = [hit(), hit(), hit('b.txt'), hit('c.txt'), hit('d.txt', source='drive', doc_id='7', size=None), hit(is_dir=True)]
        self.check(self.plan(service, hits, 'download'), requests=['save-local', 'save-remote', 'save-remote', 'save-remote'],
                   bytes=17, unknown=1, local=1, skipped=1, duplicates=1)
        self.check(self.plan(ServiceDouble(), [hit(source='drive', size=MAX_DOWNLOAD_BYTES + 1)], 'download'), skipped=1)


class OpenAndFolderTests(Case):
    def test_office_documents_of_drive_open_in_the_browser(self):
        office = hit('a.odoc', source='drive', doc_id='7')
        self.check(self.plan(ServiceDouble(), [office, office], 'open'), requests=['browser'], duplicates=1)

    def test_way_of_opening_by_route(self):
        service = ServiceDouble({'/drive/a.txt': LOCAL, '/drive/b.txt': replace(ONLINE, path='/copies/b.txt'),
                                 '/drive/c.txt': replace(SHARE, path='/missing/c.txt'), '/drive/d.txt': replace(CACHED, path='/copies/d.txt')})
        hits = [hit(), hit(), hit('b.txt'), hit('c.txt', size=None), hit('d.txt')]
        self.check(self.plan(service, hits, 'open'), requests=[None, 'online-open', 'smb-open', None], bytes=15, unknown=1, duplicates=1)

    def test_files_and_folders_without_a_route(self):
        drive = hit(source='drive', doc_id='7')
        self.check(self.plan(ServiceDouble(), [hit(), hit(), drive], 'open'), requests=['drive-download'] * 2, bytes=10,
                   duplicates=1, space=10)
        folder = hit('sub', is_dir=True)
        self.check(self.plan(ServiceDouble(), [folder, folder, replace(folder, source='drive')], 'open'),
                   requests=['file-station'], skipped=1, duplicates=1)
        plan = prepare(ServiceDouble(), [hit(), hit('b.txt'), drive], 'folder', threading.Event())
        self.assertEqual([(item.hit.share_path, item.hit.is_dir, item.request) for item in plan.items], [('/drive', True, 'file-station')])
        self.assertEqual((plan.duplicates, plan.skipped), (1, 1))

    def test_folder_action_groups_the_files_of_a_folder(self):
        routes = {f'/drive/{name}': ResolvedPath(f'/copies/{name}', True, state) for name, state in (
            ('a.txt', Availability.LOCAL), ('b.txt', Availability.CACHED), ('sub', Availability.LOCAL))}
        plan = prepare(ServiceDouble(routes), [hit(), hit('b.txt'), hit('sub', is_dir=True)], 'folder', threading.Event())
        self.assertEqual([item.request and [found.name for found in item.request] for item in plan.items], [['a.txt', 'b.txt'], None])

    def test_failed_route_skips_the_file_but_not_a_drive_result(self):
        error = ConfigurationError(lambda: 'invalid')
        self.check(self.plan(ServiceDouble({'/drive/a.txt': error}), [hit()], 'open'), skipped=1)
        self.check(self.plan(ServiceDouble({'/drive/a.txt': error}), [hit(source='drive', doc_id='7')], 'open'),
                   requests=['drive-download'], bytes=5, space=5)
        with self.assertRaises(SessionExpired):
            self.plan(ServiceDouble({'/drive/a.txt': SessionExpired()}), [hit()], 'open')

    def test_invalid_operation_and_cancellation(self):
        with self.assertRaises(ValueError):
            self.plan(ServiceDouble(), [], 'other')
        event = threading.Event()
        event.set()
        for hits in ([hit()], []):
            with self.assertRaises(UserCancelled):
                prepare(ServiceDouble(), hits, 'open', event)


class PreviewWithoutTransfersTests(Case):
    def test_confirmed_requests(self):
        service = ServiceDouble({'/drive/a.txt': ONLINE, '/drive/b.txt': replace(ONLINE, path='/copies/b.txt')})
        found = self.plan(service, [hit(), hit(), hit('b.txt')], 'preview')
        self.assertEqual((len(found['requests']), found['bytes'], found['duplicates']), (1, 11, 2))
        self.check(self.plan(ServiceDouble({'/drive/a.txt': LOCAL}), [hit()], 'preview'), local=1)
        self.check(self.plan(ServiceDouble({'/drive/a.txt': SHARE}), [hit()], 'preview'), skipped=1)
        self.check(self.plan(ServiceDouble(), [hit(source='drive'), hit('b.txt', source='drive', size=MAX_DOWNLOAD_BYTES + 1)],
                             'preview'), requests=['drive-download'], bytes=5, skipped=1, space=5)


class ExecuteTests(unittest.TestCase):
    def setUp(self):
        self.opened = []
        for target, action in (('external.open_file', lambda path, start: self.opened.append(path)),
                               ('external.open_url', lambda url: self.opened.append(url.toString())),
                               ('external.dispatch', lambda kind, url, action: self.opened.append((kind, url)))):
            patcher = patch(f'document_search.{target}', action)
            patcher.start()
            self.addCleanup(patcher.stop)
        reader = patch('document_search.preview.reader.read_preview', lambda path, *args, **options: f'read {path}')
        reader.start()
        self.addCleanup(reader.stop)

    def run_item(self, request, operation, obtained=CACHED, **options):
        service = ServiceDouble({'/drive/a.txt': LOCAL})
        service.obtained = obtained
        return execute(service, BatchItem(hit(), request), operation, threading.Event(), **options), service.calls

    def test_copies_are_read_opened_or_previewed_online(self):
        (route, value), calls = self.run_item('api-copy', 'preview')
        self.assertEqual((route, value, calls[0][0], calls[1:]), (CACHED, 'read /copies/a.txt', 'obtain', ['touch', 'confirm']))
        self.assertEqual([key for key, _ in calls[0][1]], ['max_bytes'])
        self.assertEqual(dict(calls[0][1])['max_bytes'], preview_acquisition_limit('a.txt'))
        (_, value), calls = self.run_item('provider-preview', 'preview', ONLINE)
        self.assertEqual((value, calls[1:]), ('full', ['request', 'preview_full', 'touch', 'confirm']))
        self.assertIn(('provider', True), calls[0][1])
        (_, value), calls = self.run_item('drive-download', 'open', make_space=True)
        self.assertEqual((value, calls), (None, [('obtain', (('make_space', True),)), 'touch']))
        self.assertEqual(self.opened, ['/copies/a.txt'])

    def test_drive_download(self):
        (route, value), calls = self.run_item('drive-download', 'preview')
        self.assertEqual((route, value, calls), (CACHED, 'read /copies/a.txt', [('drive_download', True), 'touch']))
        (_, value), calls = self.run_item('drive-download', 'open')
        self.assertEqual((value, calls, self.opened), (None, [('drive_download', False), 'touch'], ['/copies/a.txt']))

    def test_browser_folders_and_direct_actions(self):
        self.assertEqual(self.run_item('browser', 'open')[0], (None, None))
        self.assertEqual(self.run_item('file-station', 'folder')[0], (None, None))
        self.assertEqual(self.opened[0], ('browser', 'https://nas.example.invalid/doc'))
        self.assertTrue(self.opened[1].startswith('https://nas.example.invalid'))
        self.assertEqual(self.run_item((hit(), hit()), 'folder')[1], [('reveal', 2)])
        self.assertEqual(self.run_item(None, 'folder')[1], [('open', True)])
        self.assertEqual(self.run_item('save-remote', 'download')[0], (None, 'saved'))
        self.assertEqual(self.run_item('confirmed', 'preview')[0], (LOCAL, 'full'))

    def test_cancelled_after_the_transfer_opens_nothing(self):
        event = threading.Event()
        for request in ('api-copy', 'drive-download'):
            event.clear()
            service = ServiceDouble()
            service.obtained = CACHED
            service.obtain_file = lambda *args, **options: event.set() or CACHED
            service.drive_download = lambda *args, **options: event.set() or '/copies/a.txt'
            with self.subTest(request=request), self.assertRaises(UserCancelled):
                execute(service, BatchItem(hit(), request), 'open', event)
        with self.assertRaises(UserCancelled):
            execute(ServiceDouble(), BatchItem(hit()), 'open', event)
        self.assertEqual(self.opened, [])


if __name__ == '__main__':
    unittest.main()
