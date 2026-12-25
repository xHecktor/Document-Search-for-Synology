"""Searching Synology Drive, finding a file in the browser, checking shares and reading links: every way out."""
import json
import subprocess
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from document_search.drive import share_probe
from document_search.drive.api import DriveApi, DriveResult, to_hit
from document_search.drive.browser_lookup import BrowserLookup, lookup
from document_search.drive.browser_profiles import APP_PATHS, CLIENTS, installed_browsers
from document_search.drive.inventory import ShareInventory
from document_search.drive.metadata import metadata_realpath
from document_search.drive.query import execute, translate
from document_search.drive.share_probe import ShareProbe, probe_share
from document_search.errors import ConfigurationError, ProtocolError, SearchError, TransportError, UserCancelled
from document_search.search.nas_query import NasQuery


def condition(field, operator, value, **more):
    return dict(dict(field=field, operator=operator, value=value, end=''), **more)


def query(*rows, **values):
    return NasQuery(extra_criteria=rows, **values)


class TranslationTests(unittest.TestCase):
    DIRECTORY = dict(users=[dict(name='example', uid=1026), ('other', 1027), ('same', 1028), ('second', 1028)])

    def leaf(self, row):
        translated = translate(query(row), self.DIRECTORY)
        self.assertEqual(len(translated.conditions), 1)
        return translated.conditions[0], translated.unsupported

    def test_conditions_that_drive_knows(self):
        for row, expected in (
            (condition('SYNOMDExtension', 'synology', 'dir'), ('leaf', dict(file_type='folder'))),
            (condition('SYNOMDExtension', 'exact', 'pdf'), ('leaf', dict(file_type='custom', custom_file_type='pdf'))),
            (condition('SYNOMDExtension', 'synology', 'type:pdf'), ('leaf', dict(file_type='custom', custom_file_type='pdf'))),
            (condition('SYNOMDExtension', 'is_not', 'pdf'), ('not', ('leaf', dict(file_type='custom', custom_file_type='pdf')))),
            (condition('SYNOMDOwnerUserID', 'exact', '1026'),
             ('leaf', dict(owner='custom', custom_owner=dict(type='user', name='example')))),
            (condition('SYNOMDOwnerUserID', 'exact', '1027'),
             ('leaf', dict(owner='custom', custom_owner=dict(type='user', name='other')))),
        ):
            with self.subTest(row):
                self.assertEqual(self.leaf(row), (expected, ()))

    def test_conditions_that_drive_does_not_know(self):
        for row in (condition('SYNOMDOwnerUserID', 'exact', '1028'), condition('SYNOMDOwnerUserID', 'exact', '1'),
                    condition('SYNOMDAuthors', 'contains', 'example'), condition('SYNOMDFSSize', 'not_between', '1', end='2')):
            with self.subTest(row):
                leaf, unsupported = self.leaf(row)
                self.assertEqual((leaf, len(unsupported)), (('leaf', {}), 1))
        self.assertEqual(translate(query(text='name:example')).unsupported, ('search field expression with a colon',))

    def test_an_unavailable_filter_hides_the_results_without_a_request(self):
        api = Mock()
        result = execute(api, translate(query(condition('SYNOMDAuthors', 'contains', 'example'))), {})
        self.assertEqual((result.hits, result.complete), ((), False))
        self.assertIn('unavailable in Drive', result.reason)
        api.search_pages.assert_not_called()

    def drive(self, found):
        """A Drive that knows which files match a word and a type."""
        requests = []

        def pages(values, *, max_hits, progress, stop):
            requests.append((values.get('keyword'), values.get('custom_file_type'), progress is not None))
            names = found(values)
            if isinstance(names, DriveResult):
                return names
            return DriveResult(tuple(SimpleNamespace(doc_id=name) for name in names))
        api = Mock()
        api.search_pages = pages
        api.request_budget.return_value.__enter__ = api.request_budget.return_value.__exit__ = Mock(return_value=False)
        return api, requests

    def names(self, *arguments, **values):
        return [hit.doc_id for hit in execute(*arguments, progress=print, **values).hits]

    def test_results_of_several_requests_are_combined(self):
        files = ('one.pdf', 'one.txt', 'two.pdf', 'both one two.pdf')
        api, requests = self.drive(lambda values: [
            name for name in files if all(word in name for word in values['keyword'].replace('(', '').replace(')', '').split(' AND ')
                                          if word) and name.endswith(values.get('custom_file_type', ''))])
        pdf, txt = (condition('SYNOMDExtension', 'exact', ending) for ending in ('pdf', 'txt'))
        for case, expected in (
            (query(text='one'), ['one.pdf', 'one.txt', 'both one two.pdf']),
            (query(pdf, text='one'), ['one.pdf', 'both one two.pdf']),
            (query(pdf, txt), []),
            (query(condition('SYNOMDExtension', 'is_not', 'pdf')), ['one.txt']),
            (query(dict(group=[pdf, txt])), list(files[:1]) + ['two.pdf', 'both one two.pdf', 'one.txt']),
            (query(text='one NOT two', syntax='boolean'), ['one.pdf', 'one.txt']),
            (query(text='(NOT one) OR two', syntax='boolean'), ['two.pdf', 'both one two.pdf']),
        ):
            with self.subTest(case.text or case.extra_criteria):
                requests.clear()
                self.assertEqual(self.names(api, translate(case), {}), expected)
                self.assertEqual(len(requests), len(set(requests)))
                # Only a single plain request may show its pages early.
                self.assertEqual([row[2] for row in requests], [len(requests) == 1] * len(requests))

    def test_limits_and_incomplete_answers(self):
        api, _ = self.drive(lambda values: ['a', 'b', 'c'])
        result = execute(api, translate(query(text='one')), {}, max_hits=2)
        self.assertEqual((len(result.hits), result.complete, result.reason), (2, False, 'result limit reached, narrow the search'))
        failed = DriveResult((), False, 'failed', 105, 'timeout')
        api, _ = self.drive(lambda values: failed)
        result = execute(api, translate(query(text='one NOT two', syntax='boolean')), {})
        self.assertEqual((result.reason, result.code, result.kind), ('failed', 105, 'timeout'))


class DriveAnswerTests(unittest.TestCase):
    ROW = dict(file_id='1', name='example.pdf', display_path='/mydrive/example.pdf', type='file')

    def test_a_file_of_the_own_drive_names_its_owner(self):
        row = dict(self.ROW, owner=dict(name='example', display_name='Example'), path='/Drive/example.pdf', size=5,
                   created_time=7, modified_time=8, labels=[dict(label_id=3), 4], snippet='text')
        hit = to_hit(row)
        self.assertEqual((hit.drive_owner, hit.drive_path, hit.owner_username), ('example', '/Drive/example.pdf', 'example'))
        self.assertEqual((hit.metadata, hit.labels, hit.snippets, hit.size, hit.modified),
                         ((('Owner', 'Example'), ('Created', '7')), ('3', '4'), ('text',), 5, '8'))
        for change in (dict(team_folder_id='9'), dict(path='/Drive/../example.pdf'), dict(path='/other/example.pdf'), dict(path=1),
                       dict(owner=dict(name='a/b')), dict(owner=dict(name='..')), dict(owner='example'), dict(owner=dict(name=5))):
            with self.subTest(change):
                hit = to_hit({**row, **change})
                self.assertEqual((hit.drive_owner, hit.drive_path), ('', ''))
        hit = to_hit(dict(row, type='dir', labels={}, snippet={}))
        self.assertEqual((hit.is_dir, hit.size, hit.extension, hit.labels, hit.snippets), (True, None, '', (), ()))

    def test_unusable_rows_end_the_search(self):
        for row in (None, dict(self.ROW, file_id=''), dict(self.ROW, name=1), dict(self.ROW, type='other'), {}):
            with self.subTest(row), self.assertRaises(ProtocolError):
                to_hit(row)

    def api(self, *pages):
        api = DriveApi.__new__(DriveApi)
        api.check_cancelled = Mock()
        rows = iter(pages)

        def request(method, values):
            answer = next(rows)
            if isinstance(answer, Exception):
                raise answer
            return dict(items=[dict(self.ROW, file_id=str(name)) for name in answer], total=len(answer))
        api.request = request
        return api

    def test_pages_until_the_end_or_a_limit(self):
        for pages, options, expected in (
            ([[1, 2], [3]], {}, (3, True, '', None, '')),
            ([[1, 2], [1, 2]], {}, (2, False, 'Drive repeats the same page', None, '')),
            ([[1, 2], [3, 4]], dict(max_hits=2), (2, False, 'result limit reached, narrow the search', None, '')),
            ([[1, 2, 3]], {}, (0, False, 'Drive returns more results than requested.', None, '')),
            ([[1, 2], UserCancelled()], {}, (2, False, 'canceled', None, '')),
            ([[1, 2], TransportError('failed', kind='timeout')], {}, (2, False, 'failed', None, 'timeout')),
        ):
            with self.subTest(expected):
                result = self.api(*pages).search_pages(dict(limit=2), **options)
                self.assertEqual((len(result.hits), result.complete, result.reason, result.code, result.kind), expected)
        result = self.api([1, 2]).search_pages(dict(limit=2), stop=lambda hits: len(hits) == 2)
        self.assertEqual((result.complete, result.kind), (False, 'memory'))
        for limit in (0, 50001, '1'):
            with self.assertRaises(ConfigurationError):
                self.api().search_pages({}, max_hits=limit)


class BrowserLookupTests(unittest.TestCase):
    def service(self, *answers):
        api = Mock()
        api.request.side_effect = [dict(items=[dict(display_path=path, file_id=identifier) for path, identifier in answer],
                                        total=len(answer)) for answer in answers]
        service = SimpleNamespace(
            config=SimpleNamespace(dsm_url='https://nas.example', username='example', drive_web_url='', drive_web_access='dsm'),
            vault=lambda: SimpleNamespace(session=lambda: SimpleNamespace(sid='session')), _drive_lock=threading.Lock(),
            _browser_links={}, drive_api=lambda cancelled: api, drive_supported=lambda api: True, api=api)
        return service

    def find(self, service, path, *, folder=False, source='universal', event=None):
        with patch('document_search.drive.browser_lookup.drive_url', lambda config, identifier: 'url:' + identifier):
            return lookup(service, SimpleNamespace(source=source, doc_id='drive:9', share_path=path, is_dir=folder),
                          event or threading.Event())

    def test_ways_that_need_no_request(self):
        service = self.service()
        self.assertEqual(self.find(service, '/x', source='drive'), BrowserLookup('url:9', 'file'))
        self.assertEqual(self.find(service, '/example/a.pdf').outcome, 'unavailable')
        service.drive_supported = lambda api: False
        self.assertEqual(self.find(service, '/home/a.pdf').outcome, 'unavailable')
        event = threading.Event()
        event.set()
        with self.assertRaises(UserCancelled):
            self.find(service, '/home/b.pdf', event=event)
        service.drive_supported = Mock(side_effect=SearchError('failed'))
        self.assertEqual(self.find(service, '/home/b.pdf').outcome, 'error')
        service.api.request.assert_not_called()

    def test_file_in_one_of_the_two_places(self):
        service = self.service([('/mydrive/a.pdf', '1'), ('/mydrive/other.pdf', '2')], [('/mydrive/Drive/b.pdf', '3')])
        self.assertEqual(self.find(service, '/home/Drive/a.pdf'), BrowserLookup('url:1', 'file', 'home_drive'))
        self.assertEqual(self.find(service, '/home/Drive/a.pdf'), BrowserLookup('url:1', 'file', 'home_drive'))
        self.assertEqual(service.api.request.call_count, 1)
        self.assertEqual(service._browser_root, dict(session='home_drive'))
        self.assertEqual(self.find(service, '/home/Drive/b.pdf'), BrowserLookup('url:3', 'file', 'home'))
        self.assertEqual([call.args[1]['keyword'] for call in service.api.request.call_args_list], ['a', 'b'])

    def test_folder_of_a_file_that_drive_does_not_show(self):
        service = self.service([], [('/mydrive/Folder', '4')])
        self.assertEqual(self.find(service, '/home/Folder/a.pdf'), BrowserLookup('url:4', 'folder', 'home'))
        self.assertEqual([call.args[1]['keyword'] for call in service.api.request.call_args_list], ['a', 'Folder'])
        service = self.service([], [])
        self.assertEqual(self.find(service, '/home/a.pdf').outcome, 'not_found')
        self.assertEqual(service.api.request.call_count, 1)
        self.assertEqual(self.find(service, '/home/Folder', folder=True).outcome, 'not_found')

    def test_two_files_are_ambiguous(self):
        service = self.service([('/mydrive/a.pdf', '1'), ('/mydrive/Drive/a.pdf', '2')])
        self.assertEqual(self.find(service, '/home/Drive/a.pdf').outcome, 'ambiguous')
        self.assertFalse(hasattr(service, '_browser_root'))


class ShareProbeTests(unittest.TestCase):
    PATH = r'\\nas.example\example'

    def probe(self, path=PATH, *, rows=(), resolve=lambda path: path, event=None, **values):
        backend = SimpleNamespace(resolve=resolve, connections=lambda server, cancelled: rows)
        return probe_share(path, event or threading.Event(), backend=backend, **values)

    def test_failures_of_the_folder_itself(self):
        for error, expected in ((PermissionError(), ('denied', 'access_denied')), (TimeoutError(), ('unreachable', 'timeout')),
                                (subprocess.TimeoutExpired('x', 1), ('unreachable', 'timeout')),
                                (SearchError('x'), ('unreachable', 'check_unavailable')),
                                (OSError(), ('unreachable', 'path_or_server_unreachable')),
                                (ValueError(), ('unreachable', 'path_or_server_unreachable'))):
            with self.subTest(error):
                result = self.probe(reader=Mock(side_effect=error))
                self.assertEqual((result.state, result.reason), expected)
        slow = SearchError('x')
        slow.timeout = True
        self.assertEqual(self.probe(reader=Mock(side_effect=slow)).reason, 'timeout_or_unavailable')
        with self.assertRaises(UserCancelled):
            self.probe(reader=Mock(side_effect=UserCancelled))
        event = threading.Event()
        with self.assertRaises(UserCancelled):
            self.probe(reader=lambda path, cancelled: cancelled.set(), event=event)
        with self.assertRaises(UserCancelled):
            self.probe(event=event)

    def test_answers_of_the_windows_check(self):
        windows = SimpleNamespace(**{**vars(share_probe.os), 'name': 'nt'})
        for answer, expected in (
            ((1, '', ''), ('unreachable', 'server_unreachable')), ((0, '{', ''), ('unreachable', 'path_or_server_unreachable')),
            *(((0, json.dumps(dict(ok=False, code=code)), ''), (state, reason)) for code, state, reason in (
                (5, 'denied', 'access_denied'), (2, 'unreachable', 'path_not_found'), (67, 'unreachable', 'path_not_found'),
                (53, 'unreachable', 'server_unreachable'), (9, 'unreachable', 'folder_unreadable'))),
            ((0, '{"ok": true}', ''), ('ready', '')),
        ):
            with self.subTest(answer), patch.object(share_probe, 'os', windows), \
                    patch('document_search.powershell.run_powershell', return_value=answer) as run:
                result = self.probe()
                self.assertEqual((result.state, result.reason), expected)
                self.assertEqual(run.call_args.kwargs['env']['SDS_MAPPING_PROBE_PATH'], self.PATH)

    def test_way_and_user_of_a_readable_folder(self):
        def row(local, remote, user='example', connected=True):
            return SimpleNamespace(local=local, remote=remote, username=user, connected=connected)
        readable = dict(reader=lambda path, cancelled: None)
        for rows, expected in (
            ((), ('', '')), ((row('Z:', self.PATH),), ('Z:', 'example')), ((row('', self.PATH),), ('', 'example')),
            ((row('Z:', self.PATH, connected=False),), ('', '')), ((row('Z:', r'\\nas.example\other'),), ('', '')),
        ):
            with self.subTest(rows):
                self.assertEqual(self.probe(rows=rows, **readable), ShareProbe('ready', *expected))
        self.assertEqual(self.probe('W:\\x', resolve=lambda path: '', **readable), ShareProbe('ready', 'W:'))
        self.assertEqual(self.probe('/x', resolve=lambda path: '', **readable), ShareProbe('ready', '/x'))
        self.assertEqual(self.probe('W:\\x', resolve=Mock(side_effect=OSError), **readable), ShareProbe('ready', 'W:'))
        with self.assertRaises(UserCancelled):
            self.probe(resolve=Mock(side_effect=UserCancelled), **readable)


class InventoryTests(unittest.TestCase):
    def service(self, **changes):
        config = SimpleNamespace(dsm_url='https://nas.example', username='example', local_mappings=(), smb_mappings=())
        values = dict(config=config, locations=lambda cancelled: [dict(path='/home'), dict(path='/example')],
                      folders=lambda path, cancelled: dict(folders=[dict(path='/home/one')], next_offset=None),
                      indexed_folders=lambda cancelled: [dict(path='/volume1/example'), dict(path='/indexed')])
        return SimpleNamespace(**{**values, **changes})

    def states(self, snapshot):
        return {row['path']: row['status'] for row in snapshot.shares}

    def test_states_over_several_runs(self):
        def fail(*_):
            raise SearchError('x')
        inventory, event = ShareInventory(), threading.Event()
        first = inventory.refresh(self.service(), event)
        self.assertEqual(self.states(first), dict.fromkeys(('/home', '/example', '/home/one', '/indexed'), 'new'))
        self.assertEqual((first.note, first.physical), ('read', (dict(path='/volume1/example'),)))
        for change, note, changed in (
            (dict(folders=lambda path, cancelled: dict(folders=[], next_offset=1)), 'read_home_partial', 'visibility_unchecked'),
            (dict(folders=fail), 'read_home_failed', 'query_failed'),
            (dict(folders=lambda path, cancelled: dict(folders=[], next_offset=None), indexed_folders=fail), 'read', 'gone'),
        ):
            with self.subTest(note):
                again = ShareInventory()
                again.refresh(self.service(), event)
                states = self.states(again.refresh(self.service(**change), event))
                self.assertEqual((again.snapshot.note, states['/home/one'], states['/home']), (note, changed, 'not_assigned'))
        failed = inventory.refresh(self.service(locations=fail), event)
        self.assertEqual((failed.failed, failed.note, self.states(failed)['/example']), (True, 'query_failed', 'query_failed'))

    def test_internal_and_repeated_folders_are_left_out(self):
        rows = [dict(path=path) for path in ('/a', '/a', 'b', '/volume2', '/a/../b', '/a/#recycle', '/a/@eaDir/x')] + [{}]
        hits = [(SimpleNamespace(share_path=path), None) for path in ('/seen/x', '/a/x', 'x')]
        mapping = SimpleNamespace(windows_root='C:\\x', share_prefix='/a')
        config = SimpleNamespace(dsm_url='', username='', local_mappings=(mapping, mapping), smb_mappings=(mapping,))
        steps = []
        snapshot = ShareInventory().refresh(self.service(config=config, locations=lambda cancelled: list(rows)), threading.Event(),
                                            hits, updated=steps.append)
        self.assertEqual(list(self.states(snapshot)), ['/a', '/indexed', '/seen'])
        self.assertEqual(snapshot.shares[-1], dict(path='/seen', source='observed', observed=True, status='new'))
        self.assertEqual([(item.path, item.kind) for item in snapshot.local], [('C:\\x', 'local'), ('C:\\x', 'smb')])
        self.assertEqual([(step.step, len(step.shares)) for step in steps], [(1, 0), (2, 8), (3, 8)])

    def test_cancelling_keeps_the_last_state(self):
        event = threading.Event()
        event.set()
        inventory = ShareInventory()
        with self.assertRaises(UserCancelled):
            inventory.refresh(self.service(), event)
        event.clear()
        with self.assertRaises(UserCancelled):
            inventory.refresh(self.service(indexed_folders=lambda cancelled: cancelled.set() or []), event)
        self.assertIsNone(inventory.snapshot)
        self.assertIsNone(inventory.checked)


class LinkTests(unittest.TestCase):
    LINK, CLOUD = 0xA000000C, 0x9000601A

    def resolve(self, path, links=None, **values):
        links = links or {}

        def lstat(current):
            entry = links.get(current)
            tag = self.LINK if isinstance(entry, str) else entry or 0
            return SimpleNamespace(st_reparse_tag=0 if tag == -1 else tag, st_file_attributes=0x400 if tag else 0)
        return metadata_realpath(path, lstat=lstat, readlink=links.get, **values)

    def test_links_are_followed_by_their_metadata(self):
        for path, links, expected in (
            ('C:\\a\\b', {}, 'C:\\a\\b'), ('C:\\a\\..\\b', {}, 'C:\\b'), ('C:\\a\\b', {'C:\\a\\b': self.CLOUD}, 'C:\\a\\b'),
            ('C:\\a\\b\\c', {'C:\\a\\b': 'D:\\x'}, 'D:\\x\\c'), ('C:\\a\\b', {'C:\\a': 'x'}, 'C:\\x\\b'),
            ('C:\\a\\b', {'C:\\a': '\\\\?\\D:\\x'}, 'D:\\x\\b'),
            ('C:\\a\\b', {'C:\\a': '\\\\?\\UNC' + r'\nas.example\x'}, r'\\nas.example\x\b'),
        ):
            with self.subTest(links):
                self.assertEqual(self.resolve(path, links), expected)
        tag = Mock(return_value=SimpleNamespace(reparse_tag=self.CLOUD))
        self.assertEqual(self.resolve('C:\\a', {'C:\\a': -1}, tag_lookup=tag), 'C:\\a')

    def test_everything_else_is_refused(self):
        for path, links, expected in (
            ('a\\b', {}, 'Absolute Windows path required'), ('C:\\a', {'C:\\a': 5}, 'Unknown reparse point'),
            ('C:\\a', {'C:\\a': -1}, 'Reparse tag unavailable'), ('C:\\a', {'C:\\a': 'a'}, 'Too many symbolic links'),
            ('C:\\a', {'C:\\a': '\\\\?\\Volume{1}\\x'}, 'Non-filesystem link target refused'),
            ('C:\\a', {'C:\\a': '\\\\.\\x'}, 'Device link target refused'),
        ):
            with self.subTest(expected), self.assertRaises(ValueError) as caught:
                self.resolve(path, links)
            self.assertEqual(str(caught.exception), expected)


class Registry:
    HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE = 'user', 'machine'

    def __init__(self, keys):
        self.keys = keys

    def OpenKey(self, hive, path):
        if (hive, path) not in self.keys:
            raise OSError
        key = Mock()
        key.__enter__ = Mock(return_value=self.keys[hive, path])
        key.__exit__ = Mock(return_value=False)
        return key

    def QueryInfoKey(self, value):
        return len(value), 0, 0

    def EnumKey(self, value, index):
        return value[index]

    def QueryValueEx(self, value, name):
        return value, 1


class InstalledBrowserTests(unittest.TestCase):
    COMMAND = r'\shell\open\command'

    def test_first_usable_program_of_each_kind(self):
        registry = Registry({
            ('user', CLIENTS): ['A', 'B', 'C', 'D', 'E'], ('machine', CLIENTS): ['F'],
            ('user', CLIENTS + '\\A' + self.COMMAND): r'"C:\x\chrome.exe" --option',
            ('user', CLIENTS + '\\B' + self.COMMAND): r'C:\WindowsApps\msedge.exe',
            ('user', CLIENTS + '\\C' + self.COMMAND): 'other.exe', ('user', CLIENTS + '\\D' + self.COMMAND): r'C:\x\other.exe',
            ('machine', CLIENTS + '\\F' + self.COMMAND): r'C:\y\chrome.exe',
            ('user', APP_PATHS + r'\firefox.exe'): r'C:\missing\firefox.exe',
            ('machine', APP_PATHS + r'\firefox.exe'): r'C:\x\firefox.exe',
        })
        found = installed_browsers(registry, local_data='', exists=lambda path: 'missing' not in path)
        self.assertEqual(found, dict(chrome=r'C:\x\chrome.exe', firefox=r'C:\x\firefox.exe'))
        found = installed_browsers(registry, local_data='/local', exists=lambda path: True)
        self.assertTrue(found['firefox'].replace('\\', '/').startswith('/local'))
        self.assertEqual(installed_browsers(Registry({}), local_data='', exists=lambda path: True), {})

    def test_other_systems_have_none(self):
        with patch('document_search.drive.browser_profiles.os', SimpleNamespace(name='posix')):
            self.assertEqual(installed_browsers(), {})


if __name__ == '__main__':
    unittest.main()
