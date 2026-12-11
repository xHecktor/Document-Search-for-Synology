"""Auftrag 44, Teil N: Verbindung zur NAS halten (``api/transport.py``).

Örtlicher Server mit HTTP/1.1 und Keep-Alive (ohne TLS: die Verbindungsklasse wird im Test durch
``http.client.HTTPConnection`` ersetzt; TLS ist die Standardbibliothek). Gezählt werden die angenommenen
Verbindungen und die Anfragen je Verbindung. Keine NAS, keine Nutzerdaten."""
import http.client
import http.server
import json
import threading
import unittest
from unittest import mock

from document_search.api import transport as transport_module
from document_search.api.transport import HttpsTransport, close_connections
from document_search.errors import TransportError, UserCancelled


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length).decode('ascii')
        with server.lock:
            server.requests.append((id(self.connection), body))
            close = server.close_next
            server.close_next = False
        if close:
            # Gegenseite schließt eine gehaltene Verbindung, ohne zu antworten (wie nach Ablauf bei DSM).
            self.close_connection = True
            self.connection.shutdown(2)
            return
        delay = server.delay
        if delay:
            server.delay_started.set()
            server.release.wait(delay)
        data = json.dumps({'success': True, 'data': {'n': len(server.requests)}}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(('127.0.0.1', 0), Handler)
        self.lock = threading.Lock()
        self.requests = []
        self.accepted = 0
        self.close_next = False
        self.delay = 0
        self.delay_started = threading.Event()
        self.release = threading.Event()
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    def get_request(self):
        request = super().get_request()
        with self.lock:
            self.accepted += 1
        return request

    @property
    def url(self):
        return f'https://127.0.0.1:{self.server_address[1]}'

    def stop(self):
        self.release.set()
        self.shutdown()
        self.server_close()


class PlainConnection(http.client.HTTPConnection):
    """Ohne TLS für den örtlichen Server; nimmt ``context`` wie ``HTTPSConnection`` an."""

    def __init__(self, host, *, timeout=None, context=None):
        super().__init__(host, timeout=timeout)


class KeepAliveTests(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        self.addCleanup(self.server.stop)
        patcher = mock.patch.object(transport_module, 'CONNECTION_CLASS', PlainConnection)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(close_connections)
        close_connections()

    def transport(self, account='konto-a'):
        return HttpsTransport(self.server.url, timeout=5, account=account)

    def test_one_connection_is_reused_across_transports_of_one_account(self):
        # ``service.client()`` baut je Vorgang einen neuen Transport; die Verbindung bleibt trotzdem.
        for _ in range(5):
            self.assertTrue(self.transport().post({'api': 'SYNO.API.Info', 'method': 'query'})['success'])
        self.assertEqual(self.server.accepted, 1)
        self.assertEqual(len({connection for connection, _ in self.server.requests}), 1)

    def test_accounts_use_separate_connections(self):
        self.transport('konto-a').post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.transport('konto-b').post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.transport('konto-a').post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.assertEqual(self.server.accepted, 2)

    def test_parallel_requests_hold_at_most_one_connection_per_slot(self):
        transport = self.transport()
        barrier = threading.Barrier(4)

        def request():
            barrier.wait(5)
            transport.post({'api': 'SYNO.API.Info', 'method': 'query'})

        threads = [threading.Thread(target=request) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        first = self.server.accepted
        self.assertLessEqual(first, 4)
        for _ in range(8):
            transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.assertEqual(self.server.accepted, first)
        self.assertLessEqual(len(transport_module._pool(transport.pool_key).idle), transport_module.MAX_IDLE)

    def test_closed_connection_is_rebuilt_once_for_reading_methods(self):
        transport = self.transport()
        transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.server.close_next = True
        self.assertTrue(transport.post({'api': 'SYNO.Finder.FileIndexing.Search', 'method': 'search'})['success'])
        self.assertEqual(self.server.accepted, 2)
        # Die geschlossene Anfrage kam an, aber ohne Antwort; neu gesendet genau einmal.
        self.assertEqual(sum('method=search' in body for _, body in self.server.requests), 2)

    def test_methods_with_effect_are_never_sent_twice(self):
        transport = self.transport()
        transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        for api, method in (('SYNO.API.Auth', 'login'), ('SYNO.API.Auth', 'logout'),
                            ('SYNO.FileStation.Delete', 'start')):
            with self.subTest(method=method):
                transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
                before = sum(f'method={method}' in body for _, body in self.server.requests)
                self.server.close_next = True
                with self.assertRaises(TransportError):
                    transport.post({'api': api, 'method': method})
                self.assertEqual(sum(f'method={method}' in body for _, body in self.server.requests), before + 1)

    def test_server_closed_while_idle_is_detected_before_sending(self):
        transport = self.transport()
        transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        pool = transport_module._pool(transport.pool_key)
        (_, connection, _), = pool.idle
        connection.sock.shutdown(2)  # wie eine von DSM geschlossene ruhende Verbindung
        transport.post({'api': 'SYNO.API.Auth', 'method': 'login'})
        self.assertEqual(self.server.accepted, 2)
        self.assertEqual(sum('method=login' in body for _, body in self.server.requests), 1)

    def test_send_failing_before_reaching_nas_is_sent_again_once(self):
        """Windows-CI 11.12.: ``select`` meldet die geschlossene ruhende Verbindung nicht; das Senden scheitert
        mit WSAESHUTDOWN (10058) oder WSAECONNABORTED (10053). Nichts kam an, also einmal neu senden, auch
        Anmelden."""
        for code in (10058, 10053):
            with self.subTest(winerror=code):
                transport = self.transport()
                transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
                pool = transport_module._pool(transport.pool_key)
                (_, connection, _), = pool.idle
                error = OSError(code, 'nicht gesendet')
                error.winerror = code
                with mock.patch.object(connection, 'request', side_effect=error), \
                        mock.patch.object(transport_module, '_closed', return_value=False):
                    before = self.server.accepted
                    logins = sum('method=login' in body for _, body in self.server.requests)
                    transport.post({'api': 'SYNO.API.Auth', 'method': 'login'})
                self.assertEqual(self.server.accepted, before + 1)
                self.assertEqual(sum('method=login' in body for _, body in self.server.requests), logins + 1)

    def test_send_failing_for_other_reasons_is_not_repeated(self):
        transport = self.transport()
        transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        pool = transport_module._pool(transport.pool_key)
        (_, connection, _), = pool.idle
        with mock.patch.object(connection, 'request', side_effect=OSError(5, 'anderer Fehler')), \
                mock.patch.object(transport_module, '_closed', return_value=False):
            with self.assertRaises(TransportError):
                transport.post({'api': 'SYNO.API.Auth', 'method': 'login'})
        self.assertEqual(sum('method=login' in body for _, body in self.server.requests), 0)

    def test_expired_connection_is_not_reused(self):
        transport = self.transport()
        transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        with mock.patch.object(transport_module, 'IDLE_S', -1):
            transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.assertEqual(self.server.accepted, 2)

    def test_cancel_closes_the_connection_and_it_is_not_reused(self):
        transport = self.transport()
        transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.server.delay = 5
        cancelled = threading.Event()
        outcome = {}

        def read():
            try:
                with transport.response({'api': 'SYNO.Finder.FileIndexing.Search', 'method': 'search'},
                                        cancelled=cancelled) as response:
                    response.read()
            except UserCancelled:
                outcome['abgebrochen'] = True

        thread = threading.Thread(target=read)
        thread.start()
        self.assertTrue(self.server.delay_started.wait(5))
        cancelled.set()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertTrue(outcome.get('abgebrochen'))
        self.assertEqual(transport_module._pool(transport.pool_key).idle, [])
        self.server.delay = 0
        self.server.release.set()
        transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.assertEqual(self.server.accepted, 2)

    def test_cancel_also_closes_the_handle_where_shutdown_does_not_wake_the_reader(self):
        """Nacharbeit 44 (11): Weg wie unter Windows (Handle nach ``shutdown`` schließen) auch hier prüfen."""
        with mock.patch.object(transport_module, 'CLOSE_AFTER_SHUTDOWN', True):
            self.test_cancel_closes_the_connection_and_it_is_not_reused()

    def test_a_later_abort_of_a_finished_request_spares_the_held_connection(self):
        from unittest import mock
        from document_search.api import transport as module
        watches = []
        original = module._AbortWatch.__init__

        def record(watch, *args, **kwargs):
            original(watch, *args, **kwargs)
            watches.append(watch)
        transport = self.transport()
        with mock.patch.object(module._AbortWatch, '__init__', record):
            transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.assertEqual([watch.sockets for watch in watches], [[]])
        watches[0].close()  # z. B. abort_reads beim Schließen kurz nach dem Ende der Anfrage
        transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.assertEqual(transport.last_connection['art'], 'gehalten')

    def test_closing_the_app_closes_all_held_connections(self):
        self.transport('konto-a').post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.transport('konto-b').post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.assertEqual(close_connections(), 2)
        self.transport('konto-a').post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.assertEqual(self.server.accepted, 3)

    def test_unread_or_failed_responses_close_their_connection(self):
        transport = self.transport()
        with transport.response({'api': 'SYNO.API.Info', 'method': 'query'}) as response:
            response.read(1)  # nicht ganz gelesen: Verbindung nicht zurück in den Vorrat
        self.assertEqual(transport_module._pool(transport.pool_key).idle, [])

    def test_each_request_reports_new_or_reused_connection(self):
        events = []
        with mock.patch.object(transport_module, 'event', lambda name, **values: events.append((name, values))):
            for _ in range(3):
                self.transport().post({'api': 'SYNO.API.Info', 'method': 'query'})
        states = [values['state'] for name, values in events if name == 'nas_connection']
        self.assertEqual(states, ['new', 'reused', 'reused'])
        self.assertTrue(all('latency_ms' in values for name, values in events if name == 'nas_connection'))

    def test_testlauf_report_records_new_and_held_connections(self):
        transport = self.transport()
        transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.assertEqual(transport.last_connection['art'], 'neu')
        transport.post({'api': 'SYNO.API.Info', 'method': 'query'})
        self.assertEqual(transport.last_connection['art'], 'gehalten')
        self.assertIsInstance(transport.last_connection['aufbau_ms'], float)

    def test_report_sums_connections_per_kind(self):
        from document_search.testlauf_report import RecordedTransport, RunReport
        published = []
        report = RunReport(publish=published.append)
        recorded = RecordedTransport(self.transport(), report, account_id='konto-a')
        for _ in range(3):
            recorded.post({'api': 'SYNO.API.Info', 'method': 'query', 'version': '1', 'query': 'all'})
        report.write('.')  # mit publish wird nichts geschrieben
        kinds = [row['verbindung']['art'] for row in published[0]['nas_aufrufe']]
        self.assertEqual(kinds, ['neu', 'gehalten', 'gehalten'])
        summary = published[0]['netzwerk_verbindungen']
        self.assertEqual((summary['neu']['anzahl'], summary['gehalten']['anzahl']), (1, 2))
        self.assertIn('aufbau_ms_mittel', summary['gehalten'])


if __name__ == '__main__':
    unittest.main()
