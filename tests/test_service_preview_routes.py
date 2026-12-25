"""Which source ``DocumentService.preview`` uses, and in which order it tries them."""
import tempfile
import threading
import types
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from document_search.config.settings import Config
from document_search.drive.paths import Availability, ResolvedPath
from document_search.errors import ApiError, ConfigurationError, SessionExpired, UserCancelled
from document_search.preview import reader
from document_search.preview.reader import Preview
from document_search.search.models import SearchHit
from document_search.search.service import DocumentService
from tests.fakes import MemoryStore

IMAGE = Preview("image", b"raw", "note")
REFUSED = ApiError(120)


class PreviewRouteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "example.pdf"
        self.file.write_bytes(b"12345")
        config = Config.from_settings({"dsm_url": "https://nas.example.invalid", "username": "tester"})
        self.config = replace(config, preview_online_external_mb=1, preview_smb_external_mb=1)

    def preview(self, name="example.pdf", *, size=5, source="universal", copies=True, **answers):
        """Result of a preview and the sources asked; ``answers`` holds what a source returns or raises."""
        self.asked = []

        def ask(source_name, default=None):
            def answer(*args, **kwargs):
                self.asked.append(source_name)
                value = answers.get(source_name, default)
                if isinstance(value, Exception):
                    raise value
                return value
            return answer

        service = DocumentService(self.config, store=MemoryStore(), client_factory=lambda session: None,
                                  resolver=types.SimpleNamespace(validated=ask("mapping", ConfigurationError("no mapping"))),
                                  download_store=types.SimpleNamespace() if copies else None)
        for source_name, attribute in (("route", "route"), ("copy", "cached_file"), ("photos", "photos_thumbnail"),
                                       ("thumbnail", "_thumbnail"), ("confirm", "prepare_full_preview"),
                                       ("placeholder", "preview_full"), ("download", "remote_file")):
            setattr(service, attribute, ask(source_name))
        service.file_station = lambda cancelled: types.SimpleNamespace(read_prefix=ask("text start"))
        service.touch_cached = lambda hit, route: self.asked.append("touched")
        hit = SearchHit(name, "/home/" + name, "", False, size=size, source=source)
        with patch.object(reader, "read_preview", ask("read", IMAGE)), \
                patch.object(reader, "image_preview", lambda raw, cancelled, notice="": Preview("image", raw, notice)):
            return service.preview(hit, threading.Event())

    def offered(self, result, *, size, route="nas"):
        self.assertEqual((result.kind, result.online, result.requires_download, result.size, result.transfer_route),
                         ("message", True, True, size, route))

    def route(self, local, availability, path=None):
        return ResolvedPath(str(path or self.file), local, availability)

    def test_local_copy_and_network_files_are_read(self):
        local = self.route(True, Availability.LOCAL)
        self.assertEqual(self.preview(mapping=(local, None)), IMAGE)
        self.assertEqual(self.asked, ["mapping", "read", "touched"])
        cached = self.route(True, Availability.CACHED)
        self.assertEqual(self.preview(route=cached), IMAGE)
        self.assertEqual(self.asked, ["mapping", "route", "read", "touched"])
        self.assertEqual(self.preview(copies=False, copy=self.file), IMAGE)
        self.assertEqual(self.asked, ["mapping", "copy", "read", "touched"])

    def test_missing_and_large_windows_files(self):
        missing = self.file.with_name("missing.pdf")
        with self.assertRaisesRegex(ConfigurationError, "could not be read through the chosen access route"):
            self.preview(mapping=(self.route(True, Availability.LOCAL, missing), None))
        share = self.route(False, Availability.LOCAL, missing)
        self.offered(self.preview(mapping=(share, None)), size=None, route="smb")
        with self.file.open("wb") as target:
            target.truncate(2_000_000)
        self.offered(self.preview(mapping=(self.route(False, Availability.LOCAL), None)), size=2_000_000, route="smb")
        self.assertEqual(self.asked, ["mapping", "route", "copy"])

    def test_text_starts_come_from_the_nas(self):
        result = self.preview("example.txt", **{"text start": (b"abc", 9)})
        self.assertEqual((result.kind, result.content), ("text", "abc"))
        for answer in (None, REFUSED, OSError()):
            self.offered(self.preview("example.txt", **{"text start": answer}), size=5)
            self.assertEqual(self.asked, ["mapping", "route", "copy", "text start"])
        for error in (UserCancelled(), SessionExpired()):
            with self.assertRaises(type(error)):
                self.preview("example.txt", **{"text start": error})

    def test_photos_then_thumbnail_then_file(self):
        result = self.preview("example.jpg", photos=b"raw")
        self.assertEqual((result.content, result.size, result.mapping_notice), (b"raw", 5, "no mapping"))
        self.assertEqual(self.preview("example.jpg", photos=REFUSED, thumbnail=IMAGE),
                         replace(IMAGE, mapping_notice="no mapping"))
        self.assertEqual(self.asked, ["mapping", "route", "copy", "photos", "thumbnail"])
        self.assertEqual(self.preview("example.jpg", thumbnail=REFUSED, download=self.file), IMAGE)
        self.assertEqual(self.asked[3:], ["photos", "thumbnail", "download", "read", "touched"])
        self.assertEqual(self.preview("example.jpg", source="drive", download=self.file), IMAGE)
        self.assertEqual(self.asked[3:], ["photos", "download", "read", "touched"])
        only_photos = self.preview("example.jpg", source="photos")
        self.assertEqual((only_photos.content, only_photos.requires_download), ("Synology Photos provides no preview.", False))

    def test_thumbnail_notices(self):
        large = self.preview("example.jpg", size=2_000_000, thumbnail=IMAGE)
        self.assertEqual(large.notice, "note\nOnline file. Choose “Load preview” for the document content.")
        self.assertEqual((large.online, large.size, large.transfer_route), (True, 2_000_000, "nas"))
        video = self.preview("example.mp4", size=2_000_000, thumbnail=IMAGE)
        self.assertEqual((video.notice, video.online), ("Still image from the NAS", False))

    def test_files_above_the_limit_and_failed_downloads_are_offered(self):
        self.offered(self.preview(size=2_000_000), size=2_000_000)
        self.offered(self.preview(size=None), size=None)
        self.assertEqual(self.asked, ["mapping", "route", "copy", "photos"])
        for error in (REFUSED, OSError()):
            self.offered(self.preview(download=error), size=5)
        for error in (UserCancelled(), SessionExpired()):
            with self.assertRaises(type(error)):
                self.preview(download=error)

    def test_placeholders_go_through_synology_drive(self):
        mapping = (self.route(True, Availability.ONLINE), None)
        self.assertEqual(self.preview(mapping=mapping, confirm=types.SimpleNamespace(size=5), placeholder=IMAGE), IMAGE)
        self.assertEqual(self.asked, ["mapping", "route", "copy", "photos", "confirm", "placeholder"])
        self.offered(self.preview(mapping=mapping, confirm=types.SimpleNamespace(size=2_000_000)), size=2_000_000)


if __name__ == "__main__":
    unittest.main()
