"""Start options, comparison tools, the check for updates and the store for downloads: every way out."""
import contextlib
import hashlib
from http.client import HTTPMessage
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import urllib.error

from document_search import installer_updates as updates
from document_search.downloads import DownloadStore
from document_search.errors import (ConfigurationError, ProtocolError, SearchError, SessionExpired, TransportError,
                                    UserCancelled)
from document_search.search.counts import NativeCounts
from document_search.search.models import SearchHit, SearchPage
from document_search.search_benchmark import CancelSignal, benchmark
from document_search.verification import verify


class Temporary(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.event = threading.Event()


def hits(*names):
    return tuple(SearchHit(name, '/example/' + name, '', name.endswith('/')) for name in names)


class Nas:
    """Answers the pages one after the other, then empty ones; an exception in the list is raised."""

    def __init__(self, *pages, counts=(), limit=1000):
        self.config = SimpleNamespace(cache_limit=limit, directories_first=False)
        self.pages, self.counts, self.sent = list(pages), list(counts), []
        self.vault_ = Mock()

    def vault(self):
        return self.vault_

    def client(self, session):
        def search(keyword, **values):
            self.sent.append(values)
            page = self.pages.pop(0) if self.pages else ()
            if isinstance(page, BaseException):
                raise page
            return page if isinstance(page, SearchPage) else SearchPage(page, 9, values['offset'], values['size'])

        def indicate(keyword, **values):
            answer = self.counts.pop(0) if self.counts else NativeCounts(2, 0, 0, 0, 0)
            if isinstance(answer, BaseException):
                raise answer
            return answer
        return SimpleNamespace(search=search, indicate=indicate)


class BenchmarkRulesTests(unittest.TestCase):
    CASE = dict(keyword='invoice')

    def row(self, nas, mode='sequential', **values):
        report = benchmark(nas, [self.CASE], mode=mode, **values)
        self.assertFalse(report['runs'][0]['running'])
        return report['runs'][0]

    def test_wrong_input_is_rejected_before_any_request(self):
        nas = Nas()
        for cases, values in ((['x'], {}), ([self.CASE] * 6, {}), ({}, {}), ([{}], {}), ([self.CASE], dict(mode='other')),
                              ([self.CASE], dict(max_pages=0)), ([self.CASE], dict(max_pages=True)),
                              ([self.CASE], dict(max_seconds=0)), ([self.CASE], dict(max_seconds='1'))):
            with self.subTest(cases=cases, values=values), self.assertRaises(ValueError):
                benchmark(nas, cases, **values)
        self.assertEqual(nas.sent, [])
        case = dict(nas_query=dict(text='invoice'))
        self.assertTrue(benchmark(Nas(hits('a', 'b')), [case], mode='sequential')['passed'])

    def test_reasons_to_stop(self):
        for pages, options, expected in (
            ([hits('a', 'b/')], {}, ('observed_end', 2, 1, True)),
            ([hits('a', 'b')], dict(max_pages=2), ('page_limit', 2, 0, False)),
            ([hits('a'), hits('a')], {}, ('repeated_page', 1, 0, False)),
            ([SearchPage((), 0, 0, 100, server_has_error=True)], {}, ('partial_response', 0, 0, False)),
            ([UserCancelled()], {}, ('cancelled', 0, 0, False)), ([KeyboardInterrupt()], {}, ('cancelled', 0, 0, False)),
            ([OSError()], {}, ('search_error', 0, 0, False)),
        ):
            with self.subTest(expected):
                row = self.row(Nas(*pages), **options)
                self.assertEqual((row['stop_reason'], row['returned'], row['folders'], row['verified']), expected)
                self.assertEqual(row['files'], row['returned'] - row['folders'])
        nas = Nas(hits('a', 'b'), limit=2)
        self.assertEqual(self.row(nas)['stop_reason'], 'cache_limit')
        self.assertEqual(nas.sent[0]['size'], 2)
        ticks = iter([0, 0, 0, 0] + [5] * 20)
        self.assertEqual(self.row(Nas(), max_seconds=1, clock=lambda: next(ticks))['stop_reason'], 'time_limit')

    def test_failed_counts(self):
        slow = TransportError('x', kind='timeout', retryable=True)
        for counts, attempts, failure, errors in (
            ([slow], 2, None, ['TransportError']), ([slow, slow], 2, 'TransportError', ['TransportError'] * 2),
            ([TransportError('x')], 1, 'TransportError', ['TransportError']), ([ValueError()], 1, 'ValueError', ['ValueError']),
            ([slow, ValueError()], 2, 'ValueError', ['TransportError', 'ValueError']),
        ):
            for mode in ('sequential', 'parallel'):
                with self.subTest(counts=counts, mode=mode):
                    row = self.row(Nas(hits('a', 'b'), counts=counts), mode)
                    self.assertEqual((row['indicate_attempts'], row['indicate_failure']), (attempts, failure))
                    self.assertEqual([entry['type'] for entry in row['errors']], errors)
                    self.assertEqual(row['native_counts'] is None, failure is not None)

    def test_an_expired_session_ends_the_comparison(self):
        nas = Nas(hits('a', 'b'), counts=[SessionExpired(119)])
        report = benchmark(nas, [self.CASE, self.CASE], mode='sequential')
        self.assertEqual(len(report['runs']), 1)
        self.assertEqual(report['runs'][0]['stop_reason'], 'cancelled')
        nas.vault_.invalidate_session.assert_called_once_with(nas.vault_.session())

    def test_cancelling_while_waiting_for_the_second_count(self):
        cancel = CancelSignal()
        cancel.wait = Mock(return_value=True)
        row = self.row(Nas(hits('a', 'b'), counts=[TransportError('x', retryable=True)]), cancelled=cancel)
        self.assertEqual((row['indicate_failure'], [entry['type'] for entry in row['errors']]),
                         ('UserCancelled', ['TransportError', 'UserCancelled']))
        cancel.wait.assert_called_once_with(0.25)


class VerificationRulesTests(Temporary):
    def service(self, *pages, limit=100):
        rows = iter(pages)
        self.sent = []

        def search(keyword, mode, offset, event, **values):
            self.sent.append((keyword, mode, offset, values['size'], values['query_serial']))
            return SimpleNamespace(page=next(rows))
        return SimpleNamespace(config=SimpleNamespace(cache_limit=limit), search=search)

    def test_wrong_cases(self):
        large = self.folder / 'large.json'
        large.write_bytes(b' ' * (32 * 1024 * 1024 + 1))
        other = self.folder / 'other.json'
        other.write_text('[1]', encoding='utf-8')
        for cases in ([], [{}] * 21, {}, [1], [dict(keyword=1)], [dict(expected_count=-1)], [dict(expected_count=True)],
                      [dict(native_paths_file=str(large))], [dict(native_paths_file=str(other))]):
            with self.subTest(str(cases)[:60]), self.assertRaises(ValueError):
                verify(self.service(), cases)
        self.event.set()
        with self.assertRaises(ValueError):
            verify(self.service(), [dict(keyword='invoice')], cancelled=self.event)

    def test_paths_and_counts_of_the_nas(self):
        paths = self.folder / 'paths.json'
        paths.write_text(json.dumps(['/example/a', '/example/c']), encoding='utf-8')
        pages = SearchPage(hits('a'), 9, 0, 1), SearchPage(hits('b/'), 9, 1, 1), SearchPage((), 9, 2, 1)
        case = dict(nas_query=dict(text='invoice', mode='name'), native_paths_file=str(paths), expected_count=2)
        row = verify(self.service(*pages), [case])['cases'][0]
        self.assertEqual((row['native_paths_match'], row['native_missing'], row['native_extra'], row['native_count_matches']),
                         (False, 1, 1, True))
        self.assertEqual((row['mode'], row['returned'], row['directories'], row['api_total'], row['server_end'], row['verified']),
                         ('name', 2, 1, 9, True, False))
        self.assertEqual(self.sent, [('invoice', 'name', 0, 100, 1), ('invoice', 'name', 1, 99, 2), ('invoice', 'name', 2, 98, 3)])
        paths.write_text(json.dumps(['/example/a', '/example/b/']), encoding='utf-8')
        self.assertTrue(verify(self.service(*pages), [case])['passed'])
        row = verify(self.service(*pages, limit=2), [dict(keyword='invoice', expected_count=2)])['cases'][0]
        self.assertEqual((row['server_end'], row['verified']), (False, False))
        partial = SearchPage(hits('a'), 1, 0, 1, server_has_error=True), SearchPage((), 1, 1, 1)
        row = verify(self.service(*partial), [dict(keyword='invoice', expected_count=1)])['cases'][0]
        self.assertEqual((row['partial'], row['verified']), (True, False))


def http_error(code, **headers):
    message = HTTPMessage()
    for name, value in headers.items():
        message[name.replace('_', '-')] = value
    return urllib.error.HTTPError('https://api.github.com/x', code, 'x', message, io.BytesIO())


class UpdateCheckTests(Temporary):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(updates, 'token', return_value='access'))

    def test_addresses(self):
        opener = Mock()
        with patch.object(updates.urllib.request, 'build_opener', return_value=opener):
            for address in ('http://api.github.com/x', 'https://other.example/x', updates.BASE + '#x', 'https://api.github.com/x',
                            'https://a:b@%s/x' % 'api.github.com', 'https://api.github.com:99999/x', 'https://api.github.com:444/x',
                            updates.BASE + 'x', updates.BASE + '/\n', None):
                with self.subTest(address), self.assertRaises(SearchError):
                    updates._open(address)
            opener.open.assert_not_called()
            updates._open(updates.BASE, access='secret')
            updates._open('https://release-assets.githubusercontent.com/x', access='secret', binary=True)
            first, second = (call.args[0] for call in opener.open.call_args_list)
            self.assertEqual((first.get_header('Authorization'), first.get_header('Accept')),
                             ('Bearer secret', 'application/vnd.github+json'))
            self.assertEqual((second.get_header('Authorization'), second.get_header('Accept')), (None, 'application/octet-stream'))

    def test_redirects(self):
        storage = 'https://release-assets.githubusercontent.com/x'
        for target, binary, expected in ((storage, True, 'opened'), ('https://other.example/x', True, SearchError),
                                         ('http://release-assets.githubusercontent.com/x', True, SearchError), ('', True, SearchError),
                                         (storage, False, urllib.error.HTTPError)):
            opener = Mock()
            opener.open.side_effect = [http_error(302, Location=target), 'opened']
            with self.subTest(target=target, binary=binary), \
                    patch.object(updates.urllib.request, 'build_opener', return_value=opener):
                if expected == 'opened':
                    self.assertEqual(updates._open(updates.BASE, binary=binary), 'opened')
                else:
                    with self.assertRaises(expected):
                        updates._open(updates.BASE, binary=binary)
        opener.open.side_effect = [http_error(302, Location=storage), http_error(302, Location=storage)]
        with patch.object(updates.urllib.request, 'build_opener', return_value=opener), self.assertRaises(SearchError):
            updates._open(updates.BASE, binary=True)

    def test_state_after_a_failure(self):
        timeout = urllib.error.URLError(TimeoutError())
        for error, expected in (
            (http_error(429), 'rate_limited'), (http_error(403, X_RateLimit_Remaining='0'), 'rate_limited'),
            (http_error(403), 'private'), (http_error(401), 'private'), (http_error(500), 'offline'), (TimeoutError(), 'timeout'),
            (timeout, 'timeout'), (urllib.error.URLError('x'), 'offline'), (OSError(), 'offline'), (ValueError(), 'incomplete'),
            (SearchError('x'), 'incomplete'), (TypeError(), 'incomplete'), (AttributeError(), 'incomplete'),
        ):
            with self.subTest(error), patch.object(updates, 'latest', side_effect=error):
                self.assertEqual(updates.check(), (expected, ''))

    def test_state_without_a_release(self):
        def answer(value):
            return contextlib.nullcontext(io.BytesIO(json.dumps(value).encode()))
        for repository, expected in (
            (answer(dict(full_name=updates.REPOSITORY.upper())), 'no_release'), (answer(dict(full_name='x')), 'incomplete'),
            (answer([]), 'incomplete'), (contextlib.nullcontext(io.BytesIO(b'{')), 'incomplete'), (http_error(404), 'private'),
            (http_error(500), 'offline'), (TimeoutError(), 'timeout'), (urllib.error.URLError(TimeoutError()), 'timeout'),
            (urllib.error.URLError('x'), 'offline'), (OSError(), 'offline'), (SearchError('x'), 'incomplete'),
        ):
            with self.subTest(repository), patch.object(updates, 'latest', side_effect=http_error(404)), \
                    patch.object(updates, '_open', side_effect=[repository]):
                self.assertEqual(updates.check(), (expected, ''))

    def test_version_and_files_of_a_release(self):
        for version, checksum, expected in (('0.0.1', None, ('current', '')), ('999.0.0', None, ('available', '999.0.0')),
                                            ('999.0.0', http_error(404), ('incomplete', '')), ('999.0', None, ('available', '999.0'))):
            with self.subTest(version=version, checksum=checksum), patch.object(updates, 'latest', return_value=(version, {})), \
                    patch.object(updates, '_assets', return_value=('x.exe', {}, {})), \
                    patch.object(updates, '_checksum', side_effect=[checksum]):
                self.assertEqual(updates.check(), expected)

    def download(self, content, *, checksum=None, version='999.0.0', event=None, **values):
        checksum = checksum or hashlib.sha256(content).hexdigest()
        with patch.object(updates, 'latest', return_value=(version, {})), \
                patch.object(updates, '_assets', return_value=('x.exe', dict(url='x'), {})), \
                patch.object(updates, '_asset_url', return_value='x'), patch.object(updates, '_checksum', return_value=checksum), \
                patch.object(updates, '_open', return_value=contextlib.nullcontext(io.BytesIO(content))):
            return updates.download(event or self.event, self.folder, **values)

    def test_download_and_its_failures(self):
        self.assertEqual(self.download(b'one', expected_version='999.0.0').name, 'x.exe')
        self.assertEqual(self.download(b'two').name, 'x (2).exe')
        asked = []

        class Cancel:
            def __init__(self, after):
                self.after = after

            def is_set(self):
                asked.append(1)
                self.after -= 1
                return self.after < 0
        for content, values, expected in (
            (b'', {}, 'The installer is empty.'), (b'x', dict(version='0.0.1'), 'No newer installer release available.'),
            (b'x', dict(checksum='0'), 'Installer checksum does not match. The file is not run.'),
            (b'x', dict(expected_version='1.0.0'), 'The offered release has changed. Check for updates again.'),
            (b'x', dict(version='x'), 'The installer could not be downloaded safely.'),
            *((b'x', dict(event=Cancel(after)), 'Update download canceled.') for after in range(4)),
        ):
            with self.subTest(values), self.assertRaises(SearchError) as caught:
                self.download(content, **values)
            self.assertEqual(str(caught.exception), expected)
        with patch.object(updates, 'MAX_INSTALLER', 2), self.assertRaises(SearchError) as caught:
            self.download(b'xyz')
        self.assertEqual(str(caught.exception), 'Installer exceeds the size limit.')
        self.assertEqual(sorted(item.name for item in self.folder.iterdir()), ['x (2).exe', 'x.exe'])


class DownloadStoreRulesTests(Temporary):
    def setUp(self):
        super().setUp()
        self.store = DownloadStore(self.folder / 'store')
        self.loaded = []

    def fetch(self, identity='new', content=b'content', *, size=None, **values):
        def load(target):
            self.loaded.append(identity)
            target.write_bytes(content)
        return self.store.fetch('universal', identity, 'example.txt', len(content) if size is None else size, '1', load,
                                values.pop('event', self.event), **values)

    def names(self):
        return sorted(item.name for item in self.folder.rglob('*') if item.is_file() and '.lock' not in item.name)

    def test_a_copy_under_the_earlier_identity_is_taken_over(self):
        self.fetch('old')
        target = self.fetch('new', legacy_identity='old')
        self.assertEqual((self.loaded, target.read_bytes()), (['old'], b'content'))
        self.assertIsNotNone(self.store.cached('universal', 'new', size=7, modified='1', name='example.txt'))
        self.assertIsNone(self.store.cached('universal', 'old', size=7, modified='1', name='example.txt'))
        self.fetch('new', legacy_identity='new')
        self.fetch('other', legacy_identity='missing')
        self.assertEqual(self.loaded, ['old', 'other'])

    def test_an_incomplete_file_leaves_nothing_behind(self):
        event = threading.Event()
        for values, expected in ((dict(size=9), ProtocolError), (dict(event=event), UserCancelled)):
            with self.subTest(expected), self.assertRaises(expected):
                if expected is UserCancelled:
                    self.store.fetch('universal', 'x', 'example.txt', 1, '1', lambda target: event.set(), event)
                self.fetch('x', **values)
        with self.assertRaises(ConfigurationError):
            self.store.fetch('universal', 'x', 'example.txt', 1, '1', lambda target: None, self.event)
        self.assertEqual([name for name in self.names() if name.endswith('.txt')], [])
        self.assertEqual(self.store.reservations, {})

    def test_a_new_version_replaces_the_previous_one(self):
        self.fetch(content=b'content')
        target = self.fetch(content=b'longer content')
        self.assertEqual((target.read_bytes(), len(self.loaded)), (b'longer content', 2))
        self.assertEqual([name for name in self.names() if name.endswith('.txt')], ['example.txt'])


class StartOptionTests(Temporary):
    def start(self, *options, **patches):
        import main
        from PySide6.QtWidgets import QApplication
        from document_search.i18n import install_translations, interface_language

        app = QApplication.instance() or QApplication([])
        self.addCleanup(install_translations, app, interface_language())
        self.output = io.StringIO()
        (self.folder / 'migration-0360.json').write_text('{}', encoding='utf-8')
        self.window = Mock()
        with patch.object(sys, 'argv', ['main.py', *map(str, options)]), patch.object(main, 'MainWindow', self.window, create=True), \
                patch.object(main, 'application_class', return_value=lambda _: app), \
                patch.object(main, 'run_event_loop', return_value=0), contextlib.redirect_stderr(self.output):
            return main.main()

    def test_combinations_that_are_refused(self):
        for options, expected in (
            (('--language-restart-probe', 'de'), 'needs the demo and separate settings'),
            (('--setup-extras=tesseract', '--demo'), 'start --setup-extras separately'),
            (('--report', 'x'), '--report needs --test-run'),
            (('--test-run-original-destination',), '--test-run-original-destination needs --test-run'),
            (('--measure-start',), '--measure-start runs separately'), (('--test-run', 'x', '--demo'), 'existing real DSM session'),
            (('--benchmark-dsm-cases', 'x'), 'the benchmark needs --benchmark-dsm-report'),
            (('--self-test',), '--self-test-report is required'),
            (('--verify-dsm-cases', 'x', '--settings', self.folder / 'settings.json'), '--verify-dsm-report is required'),
        ):
            with self.subTest(options), self.assertRaises(SystemExit) as caught:
                self.start(*options)
            self.assertEqual(caught.exception.code, 2)
            self.assertIn(expected, self.output.getvalue())
            self.window.assert_not_called()

    def test_comparison_tools_run_without_a_window(self):
        settings = '--settings', self.folder / 'settings.json'
        with patch('document_search.search_benchmark.run', return_value=3) as run:
            self.assertEqual(self.start(*settings, '--benchmark-dsm-cases', 'in', '--benchmark-dsm-report', 'out', '--benchmark-mode',
                                        'parallel', '--benchmark-max-pages', 5, '--benchmark-cancel-file', 'stop'), 3)
        self.assertEqual(run.call_args.args[1:], (Path('in'), Path('out')))
        self.assertEqual(run.call_args.kwargs, dict(mode='parallel', max_seconds=600, max_pages=5, cancel_file=Path('stop')))
        with patch('document_search.verification.run', return_value=4) as run:
            self.assertEqual(self.start(*settings, '--verify-dsm-cases', 'in', '--verify-dsm-report', 'out'), 4)
        self.assertEqual(run.call_args.args[1:], (Path('in'), Path('out')))
        with patch('document_search.test_run.run_cli', return_value=5) as run:
            self.assertEqual(self.start(*settings, '--test-run', 'a', 'b', '--test-run', 'c', '--report', 'out'), 5)
        self.assertEqual(run.call_args.args[3:], ([Path('a'), Path('b'), Path('c')], Path('out')))
        with patch('document_search.self_test.run', return_value=6) as run:
            self.assertEqual(self.start('--self-test', '--self-test-report', 'out', '--credential-test-target', 'x'), 6)
        self.assertEqual(run.call_args.args[1:], (Path('out'),))
        self.assertEqual(run.call_args.kwargs, dict(credential_target='x', credential_mode=None))
        self.window.assert_not_called()

    def test_normal_start(self):
        captures = self.folder / 'api-diagnostics-private'
        captures.mkdir()
        (captures / 'x.dpapi').touch()
        (captures / 'kept.txt').touch()
        settings = '--settings', self.folder / 'settings.json'
        self.assertEqual(self.start(*settings), 0)
        self.assertEqual([item.name for item in captures.iterdir()], ['kept.txt'])
        options = self.window.call_args.kwargs
        self.assertEqual(options, dict(service=None, demo=False, auto_check_updates=True, auto_check_tools=True,
                                       check_session_on_start=True))
        self.window.return_value.show.assert_called_once_with()
        self.assertEqual(self.start(*settings, '--setup-extras=tesseract'), 0)
        options = self.window.call_args.kwargs
        self.assertEqual([options[key] for key in ('auto_check_updates', 'auto_check_tools', 'check_session_on_start')],
                         [False, True, False])
        self.window.return_value.open_setup_extras.assert_called_once()
        self.assertEqual(self.start(*settings, '--demo'), 0)
        options = self.window.call_args.kwargs
        self.assertEqual((options['demo'], type(options['service']).__name__, options['auto_check_tools']), (True, 'DemoService', False))

    def test_the_restored_search_reaches_the_window(self):
        session = dict(account='x')
        with patch('document_search.language_session.consume', side_effect=[session, None]) as consume, \
                patch('document_search.language_session.account_config', side_effect=lambda config, _: config) as account, \
                patch('document_search.language_session.restore') as restore:
            for _ in range(2):
                self.start('--settings', self.folder / 'settings.json', '--restore-language-session', 'key')
        self.assertEqual(consume.call_args.args, (self.folder / 'settings.json', 'key'))
        account.assert_called_once()
        self.assertEqual(restore.call_count, 1)
        self.assertEqual(restore.call_args.args[1], session)


if __name__ == '__main__':
    unittest.main()
