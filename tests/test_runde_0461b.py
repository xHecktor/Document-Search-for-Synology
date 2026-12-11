"""Auftrag 42, Runde nach 0461b (2, 3): Thread-Stapel ab 200 ms, Zeiten je Block."""
import json
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from document_search import diagnostics
from document_search.api.client import DsmClient, Session
from document_search.config.settings import Config
from document_search.drive.paths import PathMapping, PathResolver
from document_search.search.service import DocumentService
from document_search.ui.latency import StallWatchdog
from tests.fakes import MemoryStore
from tests.test_api_diagnostics import Backend
from tests.test_client import hit


class StallThreadsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_stall_from_200_ms_lists_other_threads(self):
        watch = StallWatchdog(self.app)
        self.addCleanup(watch.stop)
        release = threading.Event()

        def synthetic_short_stall_worker():
            release.wait()

        worker = threading.Thread(target=synthetic_short_stall_worker, name='synthetic-short')
        worker.start()
        records = []
        diagnostics.add_listener(records.append)
        try:
            watch.beat()
            with watch.lock:
                watch.last = time.monotonic() - .3
            deadline = time.monotonic() + 2
            while watch.other_threads is None and time.monotonic() < deadline:
                time.sleep(.02)  # ohne Ereignisschleife: der Qt-Takt beendete sonst den Hänger
            watch.beat()
        finally:
            diagnostics.remove_listener(records.append)
            release.set()
            worker.join()
        stall = next(record for record in records if record['event'] == 'ui_stall')
        self.assertLess(stall['elapsed_ms'], 1000)
        self.assertIn('synthetic_short_stall_worker', stall['thread_frames'])


class SearchBackend(Backend):
    count = 3

    def post(self, values):
        if values['api'] == 'SYNO.Finder.FileIndexing.Search':
            rows = [hit(f'synthetic-{index}.pdf', f'/home/Drive/synthetic-{index}.pdf') for index in range(self.count)]
            return {'success': True, 'data': {'hits': rows, 'total': getattr(self, 'total', self.count)}}
        return super().post(values)


class BatchTimingTests(unittest.TestCase):
    def test_batch_ready_names_own_route_and_the_slow_sub_call(self):
        folder = r'C:\Synthetic'
        config = Config(dsm_url='https://nas.example.invalid', username='synthetic')
        backend = SearchBackend()
        service = DocumentService(config, store=MemoryStore(),
                                  resolver=PathResolver((PathMapping('/home/Drive', folder),),
                                                        root_probe=lambda _: True, canonicalize=lambda path: path,
                                                        stat=lambda _: SimpleNamespace(st_file_attributes=0)),
                                  client_factory=lambda session: DsmClient(backend, session=session))
        service.vault().save_session(Session('synthetic-test-session', 1))
        original = PathResolver._local_evidence

        def slow(resolver, path, **options):
            if path.endswith('synthetic-1.pdf'):
                time.sleep(.08)
            return original(resolver, path, **options)

        records = []
        diagnostics.add_listener(records.append)
        try:
            with patch.object(PathResolver, '_local_evidence', slow):
                service.search('synthetic', 'all', 0, threading.Event(), size=100)
        finally:
            diagnostics.remove_listener(records.append)
        ready = next(record for record in records if record['event'] == 'search_batch_ready')
        self.assertEqual(ready['hits'], 3)
        for key in ('own_ms', 'route_ms', 'route_max_ms', 'route_part_ms'):
            self.assertIsInstance(ready[key], (int, float), key)
        self.assertGreaterEqual(ready['route_max_ms'], 80)
        self.assertGreaterEqual(ready['route_ms'], ready['route_max_ms'])
        self.assertEqual(ready['route_part'], 'drive_client')
        self.assertGreaterEqual(ready['route_part_ms'], 80)
        self.assertTrue(ready['route_state'] and ready['route_reason'])
        parts = json.loads(ready['route_parts'])
        self.assertIn('einordnung', parts)
        # Kein Pfad im Ereignis.
        self.assertNotIn('Synthetic', json.dumps(ready))
        self.assertNotIn('synthetic-1.pdf', json.dumps(ready))


class SlowProbe:
    """Erzeugter Prüfer: jeder Zugriff wartet; Laufwerk Z: ist nicht erreichbar."""

    def __init__(self):
        self.calls = []

    def __call__(self, path):
        self.calls.append(path)
        time.sleep(.05)  # deutlich über der übrigen Arbeit je Treffer, auch unter Last
        return not path.upper().startswith('Z:')


class UnreachableShareTests(unittest.TestCase):
    """Runde nach 0461b (5): eine nicht erreichbare Freigabe je Abruf nur einmal versuchen."""

    def resolver(self, probe):
        return PathResolver((PathMapping('/home', 'Z:\\'), PathMapping('/archiv', r'C:\Archiv')),
                            exists=probe, root_probe=probe)

    def test_hundred_hits_of_an_unreachable_share_need_one_access(self):
        probe = SlowProbe()
        resolver = self.resolver(probe)
        routes = [resolver.resolve(f'/home/Drive/synthetic-{index}.pdf') for index in range(100)]
        self.assertEqual(routes, [None] * 100)
        self.assertEqual(probe.calls, ['Z:\\'])
        self.assertEqual(resolver.unreachable_roots(), ['z:'])
        resolver.forget_unreachable()  # nächste Suche oder erfolgreiches „Verbinden“
        resolver.resolve('/home/Drive/synthetic-0.pdf')
        self.assertEqual(probe.calls, ['Z:\\', 'Z:\\'])

    def test_reachable_drive_is_probed_once_and_used(self):
        probe = SlowProbe()
        resolver = self.resolver(probe)
        routes = [resolver.resolve(f'/archiv/synthetic-{index}.pdf') for index in range(3)]
        self.assertTrue(all(route is not None and route.is_local for route in routes))
        self.assertEqual(probe.calls.count('C:\\'), 1)

    def test_search_probes_once_per_request_and_names_the_probe(self):
        probe = SlowProbe()
        backend = SearchBackend()
        backend.count, backend.total = 100, 300
        service = DocumentService(Config(dsm_url='https://nas.example.invalid', username='synthetic'),
                                  store=MemoryStore(), resolver=self.resolver(probe),
                                  client_factory=lambda session: DsmClient(backend, session=session))
        service.vault().save_session(Session('synthetic-test-session', 1))
        records = []
        diagnostics.add_listener(records.append)
        try:
            service.search('synthetic', 'all', 0, threading.Event(), size=100)
            service.search('synthetic', 'all', 100, threading.Event(), size=100)  # Folgeseite: kein neuer Versuch
            self.assertEqual(probe.calls, ['Z:\\'])
            service.search('synthetic', 'all', 0, threading.Event(), size=100)  # neue Suche: neu prüfen
            self.assertEqual(probe.calls, ['Z:\\', 'Z:\\'])
        finally:
            diagnostics.remove_listener(records.append)
        unreachable = [record for record in records if record['event'] == 'storage_share_unreachable']
        self.assertEqual([(record['freigabe'], record['letter']) for record in unreachable], [('laufwerk', 'Z:')] * 2)
        ready = next(record for record in records if record['event'] == 'search_batch_ready')
        self.assertEqual(ready['route_part'], 'freigabe_pruefen')


class RerouteTests(unittest.TestCase):
    def test_connect_forgets_unreachable_shares_and_reroutes_loaded_hits(self):
        from unittest.mock import Mock
        from PySide6.QtTest import QTest
        from document_search.drive.paths import Availability, ResolvedPath
        from document_search.search.models import SearchHit
        from document_search.ui.share_autostart import connected
        from tests.test_nachtrag_42_r import window_runner

        window = window_runner(self).window
        found = SearchHit('Rechnung.pdf', '/home/Drive/Rechnung.pdf', '', False, 'pdf')
        window.model.append_rows([(found, None)])
        fresh = ResolvedPath(r'Z:\Drive\Rechnung.pdf', True, Availability.LOCAL)
        forget = Mock()
        window.service.resolver.forget_unreachable = forget
        with patch.object(type(window.service), 'route', lambda service, hit, cancelled=None: fresh):
            task = connected(window)
            self.assertIsNotNone(task)
            deadline = time.monotonic() + 5
            while window.model.rows[0][1] is not fresh and time.monotonic() < deadline:
                QTest.qWait(20)
        forget.assert_called_once()
        self.assertIs(window.model.rows[0][1], fresh)


if __name__ == '__main__':
    unittest.main()


class WindowsCredentialsTests(unittest.TestCase):
    """Runde nach 0461b (9): Kennwort der App, sonst Windows-Anmeldedaten, erst dann ohne_kennwort."""

    def test_connect_without_user_stays_quiet_and_reports_missing_password(self):
        from unittest.mock import Mock
        from document_search.drive.windows_shares import MissingPassword, WindowsShares

        backend = WindowsShares()
        mpr = Mock()
        mpr.WNetAddConnection3W.side_effect = [0, 1326]
        with patch.object(backend, '_mpr', return_value=mpr), \
                patch.object(backend, 'remembered_connections', return_value=()), \
                patch('document_search.drive.explorer_labels.update_explorer_label'), \
                patch('document_search.drive.explorer_labels.notify_drive'), \
                patch('document_search.diagnostics.event'):
            backend.connect(r'\\nas.invalid\home', 'Z:', username='', password=None, interactive=False)
            arguments = mpr.WNetAddConnection3W.call_args.args
            self.assertEqual((arguments[2], arguments[3], arguments[4]), (None, None, 1))  # keine Abfrage
            with self.assertRaises(MissingPassword):
                backend.connect(r'\\nas.invalid\home', 'Z:', username='', password=None, interactive=False)
        self.assertEqual(mpr.WNetAddConnection3W.call_count, 2)  # kein zweiter Versuch mit Abfrage

    def test_three_ways(self):
        from document_search.drive import share_autoconnect
        from document_search.drive.windows_shares import Connection
        from document_search.testlauf_runde_0460g import _fake_shares

        rows = (Connection(r'\\nas.invalid\home', 'Z:', remembered=True, connected=False),)
        share_autoconnect.reset()
        self.addCleanup(share_autoconnect.reset)
        events = []
        record = lambda name, **data: events.append(data)
        app = share_autoconnect.connect_quietly(_fake_shares(rows), rows[0], 'synthetic', source='start',
                                                record=record, password='kennwort-example')
        windows = share_autoconnect.connect_quietly(_fake_shares(rows, windows_saved=('nas.invalid',)), rows[0],
                                                    'synthetic', source='start', record=record)
        refused = share_autoconnect.connect_quietly(_fake_shares(rows), rows[0], 'synthetic', source='start',
                                                    record=record)
        self.assertEqual([(item['weg'], item['ergebnis']) for item in (app, windows, refused)],
                         [('app', 'verbunden'), ('windows', 'verbunden'), ('windows', 'ohne_kennwort')])
        self.assertEqual([event['weg'] for event in events], ['app', 'windows', 'windows'])
        self.assertIsNone(share_autoconnect.failure_for(r'\\nas.invalid\home', 'Z:'))  # Start: still
        share_autoconnect.connect_quietly(_fake_shares(rows), rows[0], 'synthetic', source='knopf', record=record)
        self.assertEqual(share_autoconnect.failure_for(r'\\nas.invalid\home', 'Z:')['art'], 'anmeldung')


class OwnDialogTests(unittest.TestCase):
    """Runde nach 0461b (11): Fenster des Schritts sind beim Testlauf angemeldet und am Ende zu."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def run_with_watch(self, step):
        from types import SimpleNamespace
        from PySide6.QtCore import QTimer
        from document_search.drive import share_autoconnect

        share_autoconnect.reset()
        self.addCleanup(share_autoconnect.reset)
        runner = SimpleNamespace(surface_dialogs=set())
        unexpected = []

        def watch():  # wie ExtendedSteps.handle_dialog: modales Fenster, das der Schritt nicht angemeldet hat
            dialog = QApplication.activeModalWidget()
            if dialog is not None and dialog not in runner.surface_dialogs:
                unexpected.append(dialog.windowTitle())
                dialog.reject()

        timer = QTimer()
        timer.setInterval(10)
        timer.timeout.connect(watch)
        timer.start()
        try:
            values = step(runner)
        finally:
            timer.stop()
        return runner, unexpected, values

    def test_storage_logins_step_owns_and_closes_the_settings(self):
        from document_search.testlauf_runde_0460g import storage_logins_step

        runner, unexpected, values = self.run_with_watch(storage_logins_step)
        self.assertEqual(unexpected, [])
        self.assertEqual(runner.surface_dialogs, set())
        self.assertIsNone(QApplication.activeModalWidget())
        self.assertIsInstance(values['geschlossen'], int)

    def test_network_restart_step_owns_and_closes_its_window(self):
        from document_search.testlauf_runde_0460g import network_restart_step

        runner, unexpected, values = self.run_with_watch(network_restart_step)
        self.assertEqual(unexpected, [])
        self.assertEqual(runner.surface_dialogs, set())


class MissingCredentialsTextTests(unittest.TestCase):
    """Runde nach 0461b (12): beide Abhilfen, kein leeres „Für „““."""

    def test_without_user_names_server_and_both_remedies(self):
        from document_search.drive.windows_shares import MissingPassword

        text = str(MissingPassword('', 'nas.example'))
        self.assertNotIn('„“', text)
        self.assertEqual(text, 'Windows hat für nas.example keine Anmeldedaten gespeichert, und in der App ist kein '
                               'Kennwort gespeichert. Die Freigabe einmal im Explorer mit „Anmeldedaten speichern“ '
                               'verbinden oder in der App „Kennwort merken“ wählen.')
        self.assertIn('„synthetic“', str(MissingPassword('synthetic')))  # mit Benutzer wie Teil P3

    def test_windows_shares_names_the_server(self):
        from unittest.mock import Mock
        from document_search.drive.windows_shares import MissingPassword, WindowsShares

        backend = WindowsShares()
        mpr = Mock()
        mpr.WNetAddConnection3W.return_value = 1326
        with patch.object(backend, '_mpr', return_value=mpr), \
                patch.object(backend, 'remembered_connections', return_value=()), \
                patch('document_search.diagnostics.event'), self.assertRaises(MissingPassword) as caught:
            backend.connect(r'\\Nas.Example\home', 'Z:', username='', password=None, interactive=False)
        self.assertIn('für nas.example keine Anmeldedaten', str(caught.exception))
