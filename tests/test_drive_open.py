import io
import json
from pathlib import Path
import threading
import time
import unittest
import urllib.error
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch
from document_search.api.client import DsmClient, Session
from document_search.api.transport import HttpsTransport
from document_search.config.settings import Config
from document_search.drive.api import DriveApi, to_hit
from document_search.drive.browser import drive_url, file_station_url, is_office
from document_search.drive.paths import PathMapping, PathResolver
from document_search.errors import ConfigurationError, ProtocolError, TransportError, UserCancelled
from document_search.preview.policy import MAX_DOWNLOAD_BYTES
from document_search.search.models import SearchHit
from document_search.search.service import DocumentService
from tests.fakes import MemoryStore
from tests.test_drive_api import item


class DriveOpenTests(unittest.TestCase):
    def test_links_encode_full_identity_and_paths_without_auth(self):
        config = Config(dsm_url="https://nas.example.invalid:5001", drive_web_url="https://drive.example.invalid/drive")
        identifier = "Beispiel ä #&/id"
        url = drive_url(config, identifier)
        self.assertEqual(urlsplit(url).path, "/drive/")
        self.assertEqual(parse_qs(urlsplit(url).query)["launchParam"], ["file_id=" + identifier])
        path = "/home/Drive/Ä & #/Beispiel.pdf"
        self.assertEqual(parse_qs(urlsplit(file_station_url(config, path)).query)["launchParam"], ["openfile=" + path])
        for generated in (url, file_station_url(config, path)):
            self.assertNotIn("_sid", generated)
            self.assertNotIn("SynoToken", generated)
        for extension in ("odoc", "osheet", "oslides"):
            self.assertTrue(is_office(SearchHit("Beispiel." + extension, path, path, False)))
        with self.assertRaises(ConfigurationError):
            Config.from_settings(dict(drive_web_url="https://u:p@drive.example.invalid"))

    def service(self):
        config = Config(dsm_url="https://nas.example.invalid", username="synthetic")
        import tempfile
        from document_search.downloads import DownloadStore
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        service = DocumentService(config, store=MemoryStore(), download_store=DownloadStore(Path(directory.name)/'Ablage'))
        service.vault().save_session(Session("synthetic", time.time() + 600, True))
        return service

    def test_browser_lookup_requires_full_path_not_name_or_size(self):
        service = self.service()
        hit = SearchHit("Beispiel.pdf", "/home/Drive/Ordner/Beispiel.pdf", "/volume1/home/Drive/Ordner/Beispiel.pdf", False, size=200)
        api = Mock()
        api.request.return_value = dict(items=[item("wrong"), dict(item("correct"), display_path="/mydrive/Ordner/Beispiel.pdf")])
        with patch.object(service, "drive_api", return_value=api), patch.object(service, "drive_supported", return_value=True):
            url = service.browser_url(hit, threading.Event())
        self.assertTrue(url.endswith("file_id%3Dcorrect"))
        self.assertEqual(api.request.call_count, 1)
        service._browser_links.clear()
        api.request.return_value = dict(items=[item("wrong")])
        with patch.object(service, "drive_api", return_value=api), patch.object(service, "drive_supported", return_value=True):
            self.assertIn("FileStation3", service.browser_url(hit, threading.Event()))
        service.close()

    def test_shared_mapping_and_private_download_lifetime(self):
        resolver = PathResolver([PathMapping("/shared-with-me", "C:\\Geteilt")], exists=lambda p: True, canonicalize=lambda p: p)
        self.assertEqual(resolver.resolve("/shared-with-me/Ä.pdf").path, "C:\\Geteilt\\Ä.pdf")
        service = self.service()
        api = Mock()
        def download(identity, target, **kwargs):
            Path(target).write_bytes(b"complete")
            return Path(target)
        api.download.side_effect = download
        with patch.object(service, "drive_api", return_value=api):
            target = service.drive_download(to_hit(dict(item(1),size=len(b'complete'))), threading.Event())
            self.assertEqual(target.read_bytes(), b"complete")
            self.assertEqual(target.name,"Beispiel ä.pdf")
            self.assertEqual(api.download.call_args.kwargs["max_bytes"], MAX_DOWNLOAD_BYTES)
        service.close()
        self.assertTrue(target.exists())
        service.storage().remove(service.storage().key('drive','drive:1'))

    def stream(self, raw, declared=None):
        transport = HttpsTransport("https://nas.example.invalid")
        response = io.BytesIO(raw)
        response.headers = {} if declared is None else {"Content-Length": str(declared)}
        transport._opener = Mock()
        transport._opener.open.return_value = response
        return transport, response

    def test_range_reads_only_a_verified_prefix_and_closes_ignored_ranges(self):
        transport, response = self.stream(b'abc')
        response.status = 206
        response.headers['Content-Range'] = 'bytes 0-2/800'
        event = threading.Event()
        self.assertEqual(transport.read_prefix({}, max_bytes=3, cancelled=event), (b'abc', 800))
        self.assertEqual(transport._opener.open.call_args.args[0].get_header('Range'), 'bytes=0-2')
        self.assertTrue(response.closed)
        for status, header in ((200, ''), (206, 'bytes 1-3/800'), (206, 'bytes 0-798/800')):
            transport, response = self.stream(b'abc')
            response.status = status
            response.headers['Content-Range'] = header
            response.read = Mock(side_effect=AssertionError('do not read a full response'))
            self.assertIsNone(transport.read_prefix({}, max_bytes=3, cancelled=event))
            response.read.assert_not_called()
            self.assertTrue(response.closed)

    def test_transport_streaming_budget_truncation_cancel_and_http400(self):
        transport, response = self.stream(b"x" * 150000, 150000)
        blocks = list(transport.stream({}, max_bytes=150000, cancelled=threading.Event()))
        self.assertEqual([len(v) for v in blocks], [65536, 65536, 18928])
        self.assertTrue(response.closed)
        for raw, declared, limit, error in ((b"abc", 3, 2, ConfigurationError), (b"abc", None, 2, ConfigurationError), (b"abc", 4, 10, ProtocolError)):
            transport, response = self.stream(raw, declared)
            with self.assertRaises(error):
                list(transport.stream({}, max_bytes=limit, cancelled=threading.Event()))
            self.assertTrue(response.closed)
        transport, response = self.stream(b"abc")
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(UserCancelled):
            list(transport.stream({}, max_bytes=10, cancelled=cancelled))
        transport, _ = self.stream(b"")
        transport._opener.open.side_effect = urllib.error.HTTPError("https://nas.example.invalid", 400, "", {}, io.BytesIO())
        with self.assertRaises(TransportError) as caught:
            list(transport.stream({}, max_bytes=10, cancelled=threading.Event()))
        self.assertEqual(caught.exception.status, 400)

    def test_non_home_drive_paths_never_attempt_drive_lookup(self):
        service = self.service()
        try:
            for path in ("/photo/Beispiel.jpg", "/music/Beispiel.mp3", "/Team/Beispiel.pdf"):
                with self.subTest(path=path), patch.object(service, "drive_api") as drive, patch.object(service, "drive_supported") as supported:
                    hit = SearchHit("Beispiel.pdf", path, path, False)
                    url = service.browser_url(hit, threading.Event())
                    self.assertIn("FileStation3", url)
                    drive.assert_not_called()
                    supported.assert_not_called()
        finally:
            service.close()
