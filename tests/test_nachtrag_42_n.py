"""Auftrag 42, Nachtrag N (Testlauf 0440k)."""
import ast
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def window_runner(case):
    from tests.main_parts_fixture import composition

    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    window = composition(case)
    case.app = QApplication.instance()
    window.search_flow_part.related.load_sources = lambda **_: None
    deadline = 50
    while window.jobs and deadline:  # Hintergrundaufträge beim Start (Ablage) mit dem echten Dienst
        QTest.qWait(20)
        deadline -= 1
    return SimpleNamespace(window=window)


class PhotosResultTests(unittest.TestCase):
    def test_two_searches_in_quick_succession_apply_the_second_photos_result(self):
        from document_search.testlauf_nachtrag_n import photos_two_searches_step

        values = photos_two_searches_step(window_runner(self))
        self.assertEqual(values['photos_status'], 'vollständig')
        self.assertEqual(values['photos_treffer'], 1)
        self.assertIn('applied', values['photos_result'])

    def test_result_of_the_running_search_is_applied_although_its_identifier_was_lost(self):
        from PySide6.QtWidgets import QApplication
        from tests.test_ui import UiTests

        runner = window_runner(self)
        window = runner.window
        flow = window.search_flow_part
        release = threading.Event()

        def photos(query, cancelled):
            release.wait(5)
            return (), True, ()

        window.search_input.setText('urlaub')
        with patch.object(window.service, 'photos_search', side_effect=photos):
            flow.start_search()
            self.assertEqual(flow.search_progress.photos_status, 'läuft')
            flow.search_progress.photos_id = None  # Nummer geht verloren (Befund 0440k)
            release.set()
            UiTests.wait(self, lambda: flow.search_progress.photos_status != 'läuft' and not window.jobs)
        QApplication.processEvents()
        self.assertEqual(flow.search_progress.photos_status, 'Keine passenden Fotos in den zugänglichen Bereichen.')
        self.assertFalse(flow.search_running())

    def test_stale_result_and_stop_without_job_never_keep_running_state(self):
        runner = window_runner(self)
        flow = runner.window.search_flow_part
        progress = flow.search_progress
        progress.photos_status, progress.photos_id = 'läuft', 999
        flow.stop_loading()
        self.assertEqual(progress.photos_status, 'abgebrochen')
        self.assertIsNone(progress.photos_id)
        progress.photos_status = 'läuft'
        from document_search.photos.search import PhotoSearchResult

        events = []
        with patch('document_search.ui.main.search_paging.diagnostics.event',
                   lambda name, **values: events.append((name, values))):
            flow.completed(4242, 'photos_search', PhotoSearchResult((), True, ()))
        self.assertEqual(progress.photos_status, 'abgebrochen')
        self.assertEqual(events, [('photos_result', {'count': 0, 'complete': True, 'errors': 0, 'outcome': 'stale'})])


class UniversalFailureTests(unittest.TestCase):
    def test_failed_universal_search_with_drive_timeout_finishes_with_notice(self):
        from document_search.testlauf_nachtrag_n import universal_failure_step

        values = universal_failure_step(window_runner(self))
        self.assertEqual(values['abschnitt_universal'], 'Universal Search meldet Fehler 1600')
        self.assertEqual(values['knopf'], 'Erneut versuchen')
        self.assertEqual(values['drive'], 'begrenzt')

    def test_expansions_never_hold_the_search_open(self):
        from document_search.search.nas_query import NasQuery

        runner = window_runner(self)
        related = runner.window.search_flow_part.related
        related.prepare(NasQuery(text='urlaub', expand=True))
        self.assertIsNone(related._pending_expansions)


class DiagnosticFieldTests(unittest.TestCase):
    EVENTS = {'photo_map_menu', 'photos_account_error', 'storage_account_switch', 'smb_owner',
              'photos_result', 'search_retry'}

    def test_events_from_parts_l_to_n_keep_their_fields(self):
        from document_search import diagnostics

        found = {}
        for path in (ROOT / 'document_search').rglob('*.py'):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if not isinstance(node, ast.Call) or not node.args or not isinstance(node.args[0], ast.Constant):
                    continue
                name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, 'id', '')
                if name == 'event' and node.args[0].value in self.EVENTS:
                    found.setdefault(node.args[0].value, set()).update(k.arg for k in node.keywords if k.arg)
        self.assertEqual(set(found), self.EVENTS)
        for event, keys in found.items():
            with self.subTest(event=event):
                self.assertLessEqual(keys, diagnostics.FIELDS)
        records = []
        diagnostics.add_listener(records.append)
        try:
            diagnostics.event('smb_owner', match='account', accounts=2, overlap=0.8, windows_count=4,
                              nas_count=5, outcome='owner', complete=True, errors=0, name_of_share='x')
        finally:
            diagnostics.remove_listener(records.append)
        self.assertEqual(records[-1]['overlap'], 0.8)
        self.assertNotIn('name_of_share', records[-1])
        for key in ('match', 'accounts', 'windows_count', 'nas_count', 'outcome', 'complete', 'errors'):
            self.assertIn(key, records[-1])


class SmbOwnerTests(unittest.TestCase):
    def test_owner_with_system_folders_and_one_missing_folder(self):
        from document_search.drive.smb_owner import match_owner, owner_match

        nas = frozenset({'dokumente', 'fotos', 'musik', 'rechnungen', 'vorlagen'})
        windows = frozenset({'#recycle', '@eadir', 'dokumente', 'fotos', 'musik', 'rechnungen'})
        self.assertEqual(match_owner(windows, {'a': nas, 'b': frozenset({'projekte'})}), 'a')
        owner, score, _ = owner_match(windows, {'a': nas})
        self.assertEqual((owner, round(score, 2)), ('a', 0.8))
        self.assertIsNone(match_owner(frozenset({'dokumente', 'fotos'}), {'a': nas}))  # 0,4
        close = frozenset({'archiv', 'dokumente', 'fotos', 'musik', 'rechnungen', 'filme'})
        self.assertIsNone(match_owner(windows, {'a': nas, 'c': close}))  # 0,8 gegen 0,67

    def test_testlauf_step(self):
        from document_search.testlauf_nachtrag_n import smb_deviations_step

        values = smb_deviations_step()
        self.assertEqual(values['uebereinstimmung'], 0.8)
        self.assertEqual(values['ereignisse'], 4)


class DriveTimeoutTests(unittest.TestCase):
    def service(self):
        from document_search.config.settings import Config
        from document_search.search.service import DocumentService

        return DocumentService(Config.from_settings({'dsm_url': 'https://nas.example.invalid', 'username': 'tester'}))

    def test_timeout_inside_search_pages_is_retried_once_with_twenty_seconds(self):
        from document_search.drive.api import DriveResult
        from document_search.search.nas_query import NasQuery

        service = self.service()
        transport = SimpleNamespace(timeout=8)
        api = SimpleNamespace(client=SimpleNamespace(transport=transport))
        calls, events = [], []

        def execute(*args, **kwargs):
            calls.append(transport.timeout)
            if len(calls) == 1:
                return DriveResult((), False, 'Zeitüberschreitung', None, 'timeout')
            return DriveResult()

        with patch.object(service, 'drive_api', return_value=api), \
                patch.object(service, 'drive_supported', return_value=True), \
                patch('document_search.drive.query.execute', execute), \
                patch('document_search.search.service.event', lambda name, **values: events.append((name, values))):
            ok, result, _ = service.drive_search(NasQuery(text='Probe'), threading.Event())
        self.assertTrue(ok and result.complete)
        self.assertEqual(calls, [8, 20])
        self.assertEqual(transport.timeout, 8)
        self.assertEqual(events.count(('search_retry', {'source': 'drive', 'kind': 'timeout', 'timeout_seconds': 20})), 1)

    def test_capability_timeout_is_retried_and_only_once_per_search(self):
        from document_search.drive.api import DriveResult
        from document_search.errors import TransportError
        from document_search.search.nas_query import NasQuery

        service = self.service()
        transport = SimpleNamespace(timeout=8)
        api = SimpleNamespace(client=SimpleNamespace(transport=transport))
        probes = []

        def supported(_api):
            probes.append(transport.timeout)
            if len(probes) == 1:
                raise TransportError('Zeitüberschreitung', kind='timeout')
            return True

        timeout = DriveResult((), False, 'Zeitüberschreitung', None, 'timeout')
        with patch.object(service, 'drive_api', return_value=api), \
                patch.object(service, 'drive_supported', side_effect=supported), \
                patch('document_search.drive.query.execute', return_value=timeout):
            ok, result, _ = service.drive_search(NasQuery(text='Probe'), threading.Event())
        self.assertEqual(probes, [8, 20])
        self.assertTrue(ok)
        self.assertFalse(result.complete)  # zweite Zeitüberschreitung wird nicht erneut wiederholt

    def test_search_pages_reports_the_timeout_kind(self):
        from document_search.drive.api import DriveApi
        from document_search.errors import TransportError

        api = DriveApi.__new__(DriveApi)
        api.check_cancelled = lambda: None
        api.request = lambda *args, **kwargs: (_ for _ in ()).throw(TransportError('Zeitüberschreitung', kind='timeout'))
        result = api.search_pages({'keyword': 'Probe'})
        self.assertEqual((result.complete, result.kind), (False, 'timeout'))


if __name__ == '__main__':
    unittest.main()
