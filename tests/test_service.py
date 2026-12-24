import json
import threading
import time
import unittest
import tempfile
from pathlib import Path

from PySide6.QtWidgets import QApplication

from document_search.i18n import using_language, using_region
from document_search.downloads import DownloadStore

from document_search.api.client import DsmClient, Session
from document_search.config.settings import Config
from document_search.drive.paths import PathMapping, PathResolver
from document_search.errors import (
    AuthenticationError,
    SessionExpired,
    TransportError,
    UserCancelled,
    ConfigurationError,
)
from document_search.search.service import DocumentService
from document_search.search.models import SearchHit
from document_search.preview.reader import Preview
from tests.fakes import MemoryStore
from tests.test_client import FakeTransport, hit, page


class ServiceTests(unittest.TestCase):
    def test_folder_browsing_reuses_session_and_discards_cancelled_response(self):
        self.logged_in()
        class Client:
            transport = self.transport
            def folders(inner, path, offset):
                self.assertEqual((path, offset), ("/home", 200))
                self.event.set()
                return dict(folders=(), next_offset=None)
        self.service.client_factory = lambda session: Client()
        with self.assertRaises(UserCancelled):
            self.service.folders("/home", self.event, offset=200)
        self.assertEqual(self.transport.requests, [])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = MemoryStore()
        self.transport = FakeTransport()
        self.event = threading.Event()
        self.opened = []
        self.config = Config.from_settings(
            {"dsm_url": "https://nas.example.invalid", "username": "tester"}
        )
        self.service = DocumentService(
            self.config,
            download_store=DownloadStore(Path(self.directory.name)/"Ablage"),
            store=self.store,
            client_factory=lambda s: DsmClient(self.transport, session=s),
            resolver=PathResolver(
                [PathMapping("/home/Drive", "C:\\Drive")], exists=lambda p: True
            ),
            startfile=self.opened.append,
        )

    def logged_in(self):
        self.service.vault().save_session(
            Session("session-for-tests", time.time() + 600)
        )

    def test_login_persists_only_sid_never_password_or_otp(self):
        self.transport.responses = [
            {"success": True, "data": {"sid": "session-for-tests"}}
        ]
        self.service.login("password-for-tests", "123456", self.event)
        saved = json.dumps(self.store.values)
        self.assertIn("session-for-tests", saved)
        self.assertNotIn("password-for-tests", saved)
        self.assertNotIn("123456", saved)
        self.assertEqual(len(self.transport.requests), 1)

    def test_failed_login_is_not_retried_and_otp_error_not_saved(self):
        self.transport.responses = [{"success": False, "error": {"code": 404}}]
        with self.assertRaises(AuthenticationError):
            self.service.login("password-for-tests", "123456", self.event)
        self.assertEqual(self.store.values, {})
        self.assertEqual(len(self.transport.requests), 1)

    def test_missing_session_never_triggers_login(self):
        with self.assertRaises(SessionExpired):
            self.service.search("rechnung", "all", 0, self.event)
        self.assertEqual(self.transport.requests, [])

    def test_session_error_removes_sid_without_automatic_login(self):
        self.logged_in()
        self.transport.responses = [{"success": False, "error": {"code": 106}}]
        with self.assertRaises(SessionExpired):
            self.service.search("rechnung", "all", 0, self.event)
        self.assertIsNone(self.service.vault().session())
        self.assertEqual(len(self.transport.requests), 1)

    def test_transient_search_failure_is_retried_once(self):
        self.logged_in()
        original = self.transport.post
        calls = []

        def transient(parameters):
            calls.append(1)
            if len(calls) == 1:
                raise TransportError("Temporary failure", retryable=True)
            return original(parameters)

        self.transport.post = transient
        self.transport.responses = [page([hit()])]
        results = self.service.search("rechnung", "all", 0, self.event)
        self.assertEqual(results.page.total, 1)
        self.assertEqual(len(calls), 2)

    def test_tls_errors_are_not_retried(self):
        self.logged_in()
        calls = []

        def bad_certificate(parameters):
            calls.append(1)
            raise TransportError("TLS rejected", retryable=False)

        self.transport.post = bad_certificate
        with self.assertRaises(TransportError):
            self.service.search("rechnung", "all", 0, self.event)
        self.assertEqual(len(calls), 1)

    def test_first_search_retries_timeout_with_twenty_seconds(self):
        from unittest.mock import patch

        self.logged_in()
        self.transport.timeout = 8
        observed = []
        manager = self.service.sessions()
        manager.state = 'connected'

        def post(parameters):
            observed.append((self.transport.timeout, manager.state))
            if len(observed) == 1:
                raise TransportError('Zeitüberschreitung', retryable=True, kind='timeout')
            return page()

        with patch.object(self.transport, 'post', side_effect=post):
            self.service.search('rechnung', 'all', 0, self.event)
        self.assertEqual(observed, [(8, 'connected'), (20, 'connected')])
        self.assertEqual(manager.state, 'connected')

    def test_finder_1600_retries_same_page_and_context_without_login(self):
        from unittest.mock import patch

        waits = []
        self.logged_in()
        self.transport.responses = [
            {"success": False, "error": {"code": 1600}},
            {"success": False, "error": {"code": 1600}},
            page([hit()], 1202),
        ]
        with patch.object(self.event, "wait", side_effect=lambda delay: waits.append(delay) or False):
            result = self.service.search(
                "rechnung",
                "all",
                920,
                self.event,
                size=100,
                query_id="synthetic-context",
                query_serial=12,
            )
        # Teil N4: Wartezeiten 2 und 5 s vor dem zweiten und dritten Versuch.
        self.assertEqual(waits, [2, 5])
        self.assertEqual(len(result.page.hits), 1)
        self.assertEqual(len(self.transport.requests), 3)
        # Abnahme S-d, Punkt 1: gleiche Seite und query_id, je Wiederholung query_serial + 1.
        first = self.transport.requests[0]
        self.assertTrue(all({key: value for key, value in request.items() if key != "query_serial"}
                            == {key: value for key, value in first.items() if key != "query_serial"}
                            for request in self.transport.requests))
        self.assertEqual([request["query_serial"] for request in self.transport.requests],
                         [str(serial) for serial in (12, 13, 14)])
        self.assertIsNotNone(self.service.vault().session())

    def test_finder_retries_are_bounded_and_other_api_errors_are_not_retried(self):
        from document_search.errors import ApiError

        self.service.sessions().state = "connected"
        from unittest.mock import patch

        for code, attempts in ((1600, 4), (105, 1), (120, 1)):
            self.logged_in()
            self.transport.requests.clear()
            self.transport.responses = [
                {"success": False, "error": {"code": code}}
            ] * attempts
            waits = []
            with self.assertRaises(ApiError), patch.object(
                    self.event, "wait", side_effect=lambda delay: waits.append(delay) or False):
                self.service.search("rechnung", "all", 0, self.event)
            # Teil N4: 1600 dreimal wiederholt nach 2, 5 und 10 s, dann Fehler.
            self.assertEqual(waits, [2, 5, 10] if code == 1600 else [])
            self.assertEqual(len(self.transport.requests), attempts)
            self.assertEqual(self.service.sessions().state, "connected")

    def test_cancellation_during_finder_backoff_stops_before_another_request(self):
        from unittest.mock import patch

        self.logged_in()
        self.transport.responses = [{"success": False, "error": {"code": 1600}}]
        with patch.object(self.event, "wait", return_value=True):
            with self.assertRaises(UserCancelled):
                self.service.search("rechnung", "all", 0, self.event)
        self.assertEqual(len(self.transport.requests), 1)

    def test_cancelled_login_discards_and_logs_out_new_sid(self):
        original = self.transport.post

        def cancel_after_login(parameters):
            if parameters["method"] == "login":
                self.event.set()
            return original(parameters)

        self.transport.post = cancel_after_login
        self.transport.responses = [
            {"success": True, "data": {"sid": "session-for-tests"}},
            {"success": True},
        ]
        with self.assertRaises(UserCancelled):
            self.service.login("password-for-tests", "123456", self.event)
        self.assertEqual(self.store.values, {})
        self.assertEqual(
            [r["method"] for r in self.transport.requests], ["login", "logout"]
        )

    def test_logout_cleans_local_session_even_on_network_failure(self):
        self.logged_in()
        self.transport.post = lambda p: (_ for _ in ()).throw(TransportError("Offline"))
        with self.assertRaises(TransportError):
            self.service.logout()
        self.assertIsNone(self.service.vault().session())

    def test_unreadable_hit_is_not_resolved_or_opened(self):
        self.logged_in()
        payload = hit()
        payload["readable"] = False
        self.transport.responses = [page([payload])]
        results = self.service.search("rechnung", "all", 0, self.event)
        self.assertIsNone(results.paths[0])
        with self.assertRaises(ConfigurationError):
            self.service.open(results.page.hits[0])
        self.assertEqual(self.opened, [])

    def test_connection_test_checks_both_required_api_versions(self):
        self.transport.responses = [
            {
                "success": True,
                "data": {
                    "SYNO.API.Auth": {"minVersion": 1, "maxVersion": 6},
                    "SYNO.Finder.FileIndexing.Search": {
                        "minVersion": 1,
                        "maxVersion": 1,
                    },
                },
            }
        ]
        self.service.check_connection()
        self.assertEqual(self.transport.requests[0]["api"], "SYNO.API.Info")
        self.assertNotIn("_sid", self.transport.requests[0])

    def test_search_uses_directory_option_and_background_batch_size(self):
        from dataclasses import replace

        self.service.config = replace(self.config, directories_first=True)
        self.logged_in()
        self.transport.responses = [page([hit()])]
        self.service.search("rechnung", "all", 0, self.event, size=100)
        self.assertTrue(
            json.loads(self.transport.requests[0]["sorter_show_directory_first"])
        )
        self.assertEqual(json.loads(self.transport.requests[0]["size"]), 100)

    def test_preview_reads_smb_below_automatic_limit_and_keeps_unmapped_metadata_only(self):
        from dataclasses import replace
        from unittest.mock import patch
        from document_search.search.models import SearchHit

        self.service.resolver = PathResolver(
            (), [PathMapping("/home", "Z:\\")], smb_fallback=True, exists=lambda p: True
        )
        item = SearchHit.from_payload(hit())
        from document_search.preview.reader import Preview
        from types import SimpleNamespace
        import os
        expected=self.service.resolver.validated(item.share_path)[0].path
        original_stat=os.stat
        def stat(path,*args,**kwargs):
            return SimpleNamespace(st_size=100) if str(path)==expected else original_stat(path,*args,**kwargs)
        with patch("document_search.preview.reader.read_preview",return_value=Preview('text','Synthetic SMB text')) as reader:
            with patch('os.stat',side_effect=stat):
                result=self.service.preview(item,self.event)
            self.assertEqual(result.content,'Synthetic SMB text');reader.assert_called_once();reader.reset_mock()
            result=self.service.preview(replace(item,share_path='/other/file.txt'),self.event)
            self.assertIn('File information is available',result.content);self.assertTrue(result.online);reader.assert_not_called()
            for candidate in (replace(item,readable=False),replace(item,is_dir=True)):
                with self.subTest(candidate=candidate),self.assertRaises(ConfigurationError):self.service.preview(candidate,self.event)

    def test_online_text_range_does_not_cache_and_missing_range_offers_manual_preview(self):
        self.enterContext(using_region("de_DE"))
        app = QApplication.instance() or QApplication([])
        self.enterContext(using_language(app, "de"))
        hit = SearchHit('ohne-endung', '/Synthetisch/ohne-endung', '', False, size=59_500_000)
        from document_search.preview.reader import MAX_TEXT
        from unittest.mock import Mock, patch

        nas = Mock()
        nas.read_prefix.return_value = (b'x' * MAX_TEXT, hit.size)
        with patch.object(self.service, 'remote_file') as download, \
             patch.object(self.service, 'file_station', return_value=nas):
            result = self.service.preview(hit, self.event)
            self.assertEqual((result.kind, len(result.content)), ('text', MAX_TEXT))
            self.assertEqual(result.notice, 'Anfang der Datei (2 MB von 59,5 MB)')
            nas.read_prefix.assert_called_once_with(hit.share_path, MAX_TEXT)
            nas.read_prefix.return_value = None
            fallback = self.service.preview(hit, self.event)
            self.assertTrue(fallback.online)
            download.assert_not_called()

    def test_unmapped_image_uses_nas_thumbnail_and_expired_session_is_removed(self):
        from document_search.search.models import SearchHit
        from unittest.mock import patch

        self.logged_in()
        api = "SYNO.Finder.File.Thumbnail"
        self.transport.responses = [
            {"success": True, "data": {api: {"minVersion": 1, "maxVersion": 1}}}
        ]
        requests = []
        self.transport.post_binary = (
            lambda parameters: requests.append(parameters) or b"image"
        )
        image = SearchHit.from_payload(hit("Urlaub.jpg", "/photo/Urlaub.jpg"))
        with patch(
            "document_search.preview.reader.image_preview",
            return_value=Preview("image", "decoded"),
        ):
            result = self.service.preview(image, self.event)
            self.assertEqual(result.content, "decoded")
            self.assertIn("mapping", result.mapping_notice)
        self.assertEqual(requests[0]["full_path"], "/photo/Urlaub.jpg")
        self.transport.responses = [
            {"success": True, "data": {api: {"minVersion": 1, "maxVersion": 1}}}
        ]
        self.transport.post_binary = (
            lambda parameters: b'{"success":false,"error":{"code":106}}'
        )
        with self.assertRaises(SessionExpired):
            self.service.preview(image, self.event)
        self.assertIsNone(self.service.vault().session())

    def test_online_video_uses_nas_still_without_loading_original(self):
        from document_search.search.models import SearchHit
        from unittest.mock import patch
        self.logged_in()
        api="SYNO.Finder.File.Thumbnail"
        self.transport.responses=[{"success":True,"data":{api:{"minVersion":1,"maxVersion":1}}}]
        requests=[]
        self.transport.post_binary=lambda params:requests.append(params) or b"synthetic image"
        video=SearchHit.from_payload(hit("clip.mp4","/video/clip.mp4"))
        with patch("document_search.preview.reader.image_preview",return_value=Preview("image","decoded")),patch.object(self.service,"download_to_folder") as download:
            result=self.service.preview(video,self.event)
        self.assertEqual(result.notice,"Still image from the NAS");self.assertEqual(requests[0]["full_path"],"/video/clip.mp4")
        download.assert_not_called()

    def test_online_pdf_uses_metadata_without_reading_or_unconfirmed_nas_thumbnail(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from document_search.drive.paths import Availability

        self.service.resolver.stat = lambda p: SimpleNamespace(st_file_attributes=0x400000)
        item = SearchHit.from_payload(hit("Online.pdf"))
        with patch("document_search.preview.reader.read_preview") as reader:
            result = self.service.preview(item, self.event)
        self.assertTrue(result.online)
        self.assertEqual(result.kind, "message")
        reader.assert_not_called()
        self.assertEqual(self.transport.requests, [])
        self.assertEqual(self.service.resolver.resolve(item.share_path).availability, Availability.ONLINE)

    def test_missing_online_image_thumbnail_falls_back_and_is_not_repeated(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        self.logged_in()
        self.service.resolver.stat = lambda p: SimpleNamespace(st_file_attributes=0x1000)
        api = "SYNO.Finder.File.Thumbnail"
        self.transport.responses = [{"success": True, "data": {api: {"minVersion": 1, "maxVersion": 1}}}]
        self.transport.post_binary = lambda p: b'{"success":false,"error":{"code":105}}'
        image = SearchHit.from_payload(hit("Online.jpg"))
        with patch("document_search.preview.reader.read_preview") as reader:
            first = self.service.preview(image, self.event)
            count = len(self.transport.requests)
            second = self.service.preview(image, self.event)
        self.assertTrue(first.online and second.online)
        self.assertEqual(len(self.transport.requests), count)
        reader.assert_not_called()

    def test_highlight_120_is_not_repeated_for_same_session_but_new_session_can_retry(
        self,
    ):
        from document_search.errors import ApiError

        self.logged_in()
        payload = hit()
        payload["additional"] = {"doc_id": "synthetic-document"}
        item = SearchHit.from_payload(payload)
        self.transport.responses = [{"success": False, "error": {"code": 120}}] * 2
        for offset in (0, 1, 2):
            with self.assertRaises(ApiError) as error:
                self.service.highlight(item, "synthetic", offset, self.event)
            self.assertEqual(error.exception.code, 120)
        self.assertEqual(len(self.transport.requests), 1)
        self.service.vault().save_session(
            Session("new-test-session", time.time() + 600)
        )
        with self.assertRaises(ApiError):
            self.service.highlight(item, "synthetic", 0, self.event)
        self.assertEqual(len(self.transport.requests), 2)

    def test_indicate_retries_once_without_marking_working_nas_offline(self):
        from document_search.search.nas_query import NasQuery

        self.logged_in()
        self.service.sessions().state = "connected"
        for succeeds, retryable, expected_calls in (
            (True, True, 2),
            (False, True, 2),
            (False, False, 1),
        ):
            calls = []

            def post(values):
                calls.append(values)
                if len(calls) == 1 or not succeeds:
                    raise TransportError(
                        "Zeitüberschreitung", retryable=retryable, kind="timeout"
                    )
                return dict(
                    success=True,
                    data=dict(file=1214, document=1214, image=0, audio=0, video=0),
                )

            self.transport.post = post
            if succeeds:
                self.assertEqual(
                    self.service.indicate(NasQuery(text="other"), self.event).file, 1214
                )
            else:
                with self.assertRaises(TransportError):
                    self.service.indicate(NasQuery(text="other"), self.event)
            self.assertEqual(len(calls), expected_calls)
            self.assertEqual(self.service.sessions().state, "connected")
            self.assertIsNotNone(self.service.vault().session())

    def test_pdf_filter_and_other_keyword_are_identical_for_search_and_count_retry(
        self,
    ):
        from document_search.api.client import INDICATE_API
        from document_search.search.nas_query import NasQuery

        self.logged_in()
        query = NasQuery(text="Überweisung & Bank", extensions="pdf", mode="content")
        requests = []

        def post(values):
            requests.append(dict(values))
            if values["api"] != INDICATE_API:
                return page([hit("Bank.pdf")], 5279)
            if sum(v["api"] == INDICATE_API for v in requests) == 1:
                raise TransportError(
                    "Zeitüberschreitung", retryable=True, kind="timeout"
                )
            return dict(
                success=True, data=dict(file=1, document=1, image=0, audio=0, video=0)
            )

        self.transport.post = post
        self.service.search(query.text, query.mode, 0, self.event, filters=query)
        self.service.indicate(query, self.event)
        self.assertEqual(len(requests), 3)
        for name in ("keyword", "criteria_list", "search_weight_list"):
            self.assertEqual(requests[0][name], requests[1][name])
            self.assertEqual(requests[1][name], requests[2][name])
        self.assertTrue(
            any(
                c["field"] == "SYNOMDExtension"
                for c in json.loads(requests[1]["criteria_list"])
            )
        )
