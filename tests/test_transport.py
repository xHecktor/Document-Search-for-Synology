import io
import ssl
import threading
import unittest
import urllib.error
import urllib.parse
from unittest.mock import Mock, MagicMock, patch

from document_search.errors import ConfigurationError, ProtocolError, TransportError, UserCancelled
from document_search.api.transport import HttpsTransport, _NoRedirect, normalize_url


class TransportTests(unittest.TestCase):
    def test_page_slot_is_shared_across_accounts_and_reserved_for_pages(self):
        from contextlib import ExitStack
        from document_search.search.search_load import bound, request

        accounts = [HttpsTransport(f"https://slots.example.invalid:{port}") for port in range(5001, 5005)]
        elsewhere = HttpsTransport("https://other.example.invalid")
        cancelled = threading.Event()
        sent = threading.Event()
        rejected = threading.Event()

        def background():
            try:
                with request('Fundstelle', cancelled=cancelled), accounts[3].request_slot(None):
                    sent.set()
            except UserCancelled:
                rejected.set()

        def page(event):
            with accounts[3].request_slot(None):
                self.assertEqual(accounts[0]._request_slots.snapshot(), (4, 4))

        with ExitStack() as stack:
            for transport in accounts[:3]:
                stack.enter_context(transport.request_slot(None))
            stack.enter_context(elsewhere.request_slot(None))
            listener = threading.Thread(target=background, daemon=True)
            listener.start()
            try:
                self.assertFalse(sent.wait(.1))
                timeout = threading.Timer(1, cancelled.set)
                timeout.start()
                try:
                    bound('Seite', page)(cancelled)
                finally:
                    timeout.cancel()
            finally:
                cancelled.set()
                listener.join(2)
            self.assertTrue(rejected.is_set())
            self.assertFalse(sent.is_set())
            self.assertEqual(accounts[0]._request_slots.snapshot(), (3, 4))

    def test_only_https_without_embedded_credentials_is_accepted(self):
        for url in (
            "http://nas.example.invalid",
            "https://u:p@nas.example.invalid",
            "https://nas.example.invalid?token=a",
            "https://nas.example.invalid/#secret",
            "https://",
            "https://nas.example.invalid:0",
            "https://nas.example.invalid/../x",
        ):
            with self.subTest(url=url), self.assertRaises(ConfigurationError):
                normalize_url(url)
        self.assertEqual(
            normalize_url("https://NAS.example.invalid:5001/"),
            "https://nas.example.invalid:5001",
        )

    def test_tls_verification_and_post_body(self):
        with patch(
            "document_search.api.transport.urllib.request.build_opener"
        ) as factory:
            transport = HttpsTransport("https://nas.example.invalid")
            handler = factory.call_args.args[0]
            self.assertEqual(handler._context.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(handler._context.check_hostname)
            factory.return_value.open.return_value = io.BytesIO(
                b'{"success":true,"data":{}}'
            )
            transport.post({"passwd": "test & Ü +", "_sid": "session-for-tests"})
            request = factory.return_value.open.call_args.args[0]
            self.assertEqual(
                request.full_url, "https://nas.example.invalid/webapi/entry.cgi"
            )
            self.assertEqual(request.get_method(), "POST")
            self.assertNotIn("session-for-tests", request.full_url)
            decoded = urllib.parse.parse_qs(request.data.decode("ascii"))
            self.assertEqual(decoded["passwd"], ["test & Ü +"])

    def test_redirects_never_resend_credentials(self):
        with self.assertRaises(TransportError):
            _NoRedirect().redirect_request(
                None, None, 307, "", {}, "https://elsewhere.example.invalid"
            )

    def test_invalid_or_oversized_payload_is_rejected(self):
        transport = HttpsTransport("https://nas.example.invalid")
        for raw in (
            b"not json",
            b"[]",
            b"\xff",
            b" " * (transport.MAX_RESPONSE_BYTES + 1),
        ):
            with self.subTest(length=len(raw)):
                transport._opener = Mock()
                transport._opener.open.return_value = io.BytesIO(raw)
                with self.assertRaises(ProtocolError):
                    transport.post({})

    def test_transport_error_does_not_echo_sensitive_exception(self):
        transport = HttpsTransport("https://nas.example.invalid")
        transport._opener = Mock()
        transport._opener.open.side_effect = urllib.error.URLError("password-for-tests")
        with self.assertRaises(TransportError) as caught:
            transport.post({})
        self.assertNotIn("password-for-tests", str(caught.exception))

    def test_binary_transport_is_bounded_and_preserves_utf8_post(self):
        transport = HttpsTransport("https://nas.example.invalid")
        transport._opener = Mock()
        transport._opener.open.return_value = io.BytesIO(b"image")
        self.assertEqual(
            transport.post_binary(
                {"full_path": "/photo/Müller & Meer.jpg", "_sid": "test-session"},
                max_bytes=20,
            ),
            b"image",
        )
        request = transport._opener.open.call_args.args[0]
        self.assertNotIn("test-session", request.full_url)
        self.assertEqual(
            urllib.parse.parse_qs(request.data.decode("ascii"))["full_path"],
            ["/photo/Müller & Meer.jpg"],
        )
        transport._opener.open.return_value = io.BytesIO(b"x" * 21)
        with self.assertRaises(ProtocolError):
            transport.post_binary({}, max_bytes=20)

    def test_discovered_cgi_paths_stay_within_same_https_origin(self):
        transport = HttpsTransport("https://nas.example.invalid")
        for unsafe in (
            "https://other.invalid/entry.cgi",
            "../entry.cgi",
            "/entry.cgi",
            "entry.cgi?secret=1",
            "entry.cgi#fragment",
        ):
            transport.api_paths = {"SYNO.API.Info": unsafe}
            transport._opener = Mock()
            with self.assertRaises(ConfigurationError):
                transport.post({"api": "SYNO.API.Info"})
            transport._opener.open.assert_not_called()
        transport.api_paths = {"SYNO.API.Info": "auth/entry.cgi"}
        transport._opener.open.return_value = io.BytesIO(b'{"success":true}')
        transport.post({"api": "SYNO.API.Info"})
        self.assertEqual(
            transport._opener.open.call_args.args[0].full_url,
            "https://nas.example.invalid/webapi/auth/entry.cgi",
        )

    def test_indicate_timeout_is_separate_bounded_and_does_not_mutate_search_timeout(
        self,
    ):
        transport = HttpsTransport(
            "https://nas.example.invalid", timeout=8, count_timeout=60
        )
        transport._opener = Mock()
        for api, expected in (
            ("SYNO.Finder.FileIndexing.Indicate", 60),
            ("SYNO.Finder.FileIndexing.Search", 8),
        ):
            transport._opener.open.return_value = io.BytesIO(b'{"success":true}')
            transport.post({"api": api})
            self.assertEqual(
                transport._opener.open.call_args.kwargs["timeout"], expected
            )
        self.assertEqual(transport.timeout, 8)
        for value in (0, 121):
            with self.assertRaises(ConfigurationError):
                HttpsTransport("https://nas.example.invalid", count_timeout=value)

    def test_timeout_disconnect_and_tls_have_distinct_safe_diagnostics(self):
        transport = HttpsTransport("https://nas.example.invalid")
        transport._opener = Mock()
        for error, kind, text in (
            (TimeoutError("private"), "timeout", "Timeout of the DSM request"),
            (
                urllib.error.URLError(TimeoutError("private")),
                "timeout",
                "Timeout of the DSM request",
            ),
            (ConnectionResetError("private"), "network", "interrupted"),
            (urllib.error.URLError(ssl.SSLError("private")), "tls", "TLS"),
        ):
            transport._opener.open.side_effect = error
            with (
                patch("document_search.api.transport.event") as event,
                self.assertRaises(TransportError) as caught,
            ):
                transport.post({"api": "SYNO.Finder.FileIndexing.Indicate"})
            self.assertEqual(caught.exception.kind, kind)
            self.assertIn(text, str(caught.exception))
            self.assertNotIn("private", str(caught.exception))
            self.assertEqual(event.call_args.kwargs["kind"], kind)
            self.assertEqual(event.call_args.kwargs["timeout_seconds"], 60)

    def test_timeout_while_reading_the_response_is_classified(self):
        transport = HttpsTransport("https://nas.example.invalid")
        transport._opener = Mock()
        transport._opener.open.return_value = MagicMock()
        transport._opener.open.return_value.__enter__.return_value.read.side_effect = (
            TimeoutError()
        )
        with self.assertRaises(TransportError) as caught:
            transport.post({"api": "SYNO.Finder.FileIndexing.Indicate"})
        self.assertEqual(caught.exception.kind, "timeout")
