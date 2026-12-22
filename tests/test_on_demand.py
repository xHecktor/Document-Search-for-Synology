"""Synthetic read permissions, immutable originals and real bounded workers.

No test here claims that a Synology Drive provider hydrated a Windows file.
"""

from dataclasses import replace
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from document_search.errors import ConfigurationError, UserCancelled
from document_search.preview.access import PreviewRequest, ReadPermission
from document_search.preview.reader import MAX_FILE, MAX_TEXT, read_preview
from document_search.preview.on_demand import load_preview


class OnDemandTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.path = self.root / "synthetic.txt"
        self.path.write_text("Büro Müller", encoding="utf-8")
        self.event = threading.Event()
        self.request = PreviewRequest.capture(str(self.path), str(self.root))

    def info(self, **changes):
        info = self.path.stat()
        return SimpleNamespace(**{**{name: getattr(info, name) for name in
                                      ("st_size", "st_mtime_ns", "st_ino", "st_dev", "st_mode")}, **changes})

    def test_only_a_single_use_file_specific_permission_allows_online_read(self):
        info = self.info(st_file_attributes=0x400000)
        with patch("document_search.preview.reader.os.stat", return_value=info), patch("builtins.open") as opened:
            with self.assertRaises(ConfigurationError):
                read_preview(self.path, self.event)
            opened.assert_not_called()
        permission = ReadPermission(self.request)
        with patch.object(PreviewRequest, "check", return_value=info):
            result = read_preview(self.path, self.event, online_permission=permission)
            self.assertEqual(result.content, "Büro Müller")
            with self.assertRaises(ConfigurationError):
                read_preview(self.path, self.event, online_permission=permission)
        other = self.root / "other.txt"
        other.write_text("other", encoding="utf-8")
        with patch("builtins.open") as opened:
            with self.assertRaises(ConfigurationError):
                read_preview(other, self.event, online_permission=ReadPermission(self.request))
            opened.assert_not_called()
        self.assertEqual(self.path.read_text(encoding="utf-8"), "Büro Müller")

    def test_pre_read_limits_apply_to_pdf_office_and_images(self):
        for extension in (".pdf", ".docx", ".png"):
            path = self.root / ("large" + extension)
            with path.open("wb") as source:
                source.truncate(MAX_FILE + 1)
            request = PreviewRequest.capture(str(path), str(self.root))
            with patch("builtins.open") as opened:
                with self.assertRaises(ConfigurationError):
                    read_preview(path, self.event, online_permission=ReadPermission(request))
                opened.assert_not_called()

    def test_growth_during_read_has_a_hard_byte_budget(self):
        info = self.info(st_size=1)
        reads = []

        class Source(io.BytesIO):
            def fileno(self):
                return -1

            def read(self, amount):
                reads.append(amount)
                return super().read(amount)

        source = Source(b"x" * (MAX_TEXT + 100))
        with patch("document_search.preview.reader.os.stat", return_value=info), \
             patch("document_search.preview.reader.os.fstat", return_value=info), \
             patch("builtins.open", return_value=source):
            with self.assertRaises(ConfigurationError):
                read_preview(self.path.with_suffix(".pdf"), self.event, max_bytes=MAX_TEXT)
        self.assertLessEqual(max(reads), 64 * 1024)
        self.assertEqual(sum(reads), MAX_TEXT + 1)

    def test_changes_before_and_during_read_and_status_changes_are_rejected(self):
        self.path.write_text("changed", encoding="utf-8")
        with patch("builtins.open") as opened:
            with self.assertRaises(ConfigurationError):
                read_preview(self.path, self.event, online_permission=ReadPermission(self.request))
            opened.assert_not_called()
        info = self.path.stat()
        after = self.info(st_mtime_ns=info.st_mtime_ns + 1)
        with patch("document_search.preview.reader.os.fstat", side_effect=[info, after]):
            with self.assertRaises(ConfigurationError):
                read_preview(self.path, self.event)
        online = self.info(st_file_attributes=0x1000)
        with patch("document_search.preview.reader.os.fstat", return_value=online):
            with self.assertRaises(ConfigurationError):
                read_preview(self.path, self.event)

    def test_link_replacement_cannot_redirect_an_authorized_read(self):
        outside = self.root / "outside"
        outside.mkdir()
        target = outside / "other.txt"
        target.write_text("private", encoding="utf-8")
        self.path.unlink()
        try:
            self.path.symlink_to(target)
        except OSError:
            self.skipTest("Creating native symlinks requires platform permission")
        with patch("builtins.open") as opened:
            with self.assertRaises(ConfigurationError):
                read_preview(self.path, self.event, online_permission=ReadPermission(self.request))
            opened.assert_not_called()

    def test_real_worker_decodes_copy_keeps_original_and_removes_private_files(self):
        from document_search.preview import on_demand

        original = self.path.read_bytes()
        jobs = []
        popen = subprocess.Popen

        def launch(command, **options):
            job = Path(command[-2])
            self.assertEqual(json.loads(job.read_text(encoding="utf-8"))["language"], "de")
            jobs.append(job.parent)
            return popen(command, **options)

        with patch("document_search.i18n.interface_language", return_value="de"), \
             patch.object(on_demand.subprocess, "Popen", side_effect=launch):
            result = load_preview(self.request, self.event)
        self.assertEqual(result.kind, "text")
        self.assertEqual(result.content, "Büro Müller")
        self.assertEqual(self.path.read_bytes(), original)
        self.assertTrue(jobs)
        self.assertTrue(all(not root.exists() for root in jobs))

    def test_real_worker_timeout_and_cancel_stop_only_the_started_process(self):
        popen = subprocess.Popen
        processes = []

        def blocked(command, **options):
            process = popen([sys.executable, "-c", "import time; time.sleep(30)"], **options)
            processes.append(process)
            return process

        with patch("document_search.preview.on_demand.subprocess.Popen", side_effect=blocked):
            with self.assertRaises(ConfigurationError):
                load_preview(self.request, self.event, timeout=0.1)
            timer = threading.Timer(0.15, self.event.set)
            timer.start()
            try:
                with self.assertRaises(UserCancelled):
                    load_preview(self.request, self.event, timeout=10)
            finally:
                timer.cancel()
        self.assertEqual(len(processes), 2)
        self.assertTrue(all(process.poll() is not None for process in processes))

    def test_missing_and_denied_reads_have_no_private_exception_text(self):
        for error, message in ((FileNotFoundError("private filename"), "not found"),
                               (PermissionError("private filename"), "permission"),
                               (OSError("private filename"), "Synology Drive")):
            with patch("builtins.open", side_effect=error):
                with self.assertRaises(ConfigurationError) as caught:
                    read_preview(self.path, self.event)
            self.assertIn(message, str(caught.exception))
            self.assertNotIn("private filename", str(caught.exception))

    def test_changed_mapping_or_file_is_refused_before_worker_launch(self):
        from document_search.config.settings import Config
        from document_search.search.service import DocumentService
        from document_search.search.models import SearchHit

        service = DocumentService(Config())
        item = SearchHit("synthetic.txt", "/test/synthetic.txt", "", False)
        with patch.object(service, "prepare_full_preview", return_value=replace(self.request, root=str(self.root.parent))), \
             patch("document_search.preview.on_demand.load_preview") as loader:
            with self.assertRaises(ConfigurationError):
                service.preview_full(item, self.request, self.event)
            loader.assert_not_called()

    def test_service_prepares_without_content_read_and_uses_existing_worker_pipeline(self):
        from document_search.config.settings import Config
        from document_search.drive.paths import Availability, ResolvedPath
        from document_search.search.service import DocumentService
        from document_search.search.models import SearchHit

        resolver = SimpleNamespace(validated=lambda path: (
            ResolvedPath(str(self.path), True, Availability.ONLINE),
            SimpleNamespace(windows_root=str(self.root)),
        ))
        service = DocumentService(Config(), resolver=resolver)
        item = SearchHit("synthetic.txt", "/test/synthetic.txt", "", False)
        with patch("builtins.open") as opened:
            request = service.prepare_full_preview(item, self.event)
            opened.assert_not_called()
        result = service.preview_full(item, request, self.event)
        self.assertEqual(result.content, "Büro Müller")
        self.event.set()
        with patch("document_search.preview.on_demand.load_preview") as loader:
            with self.assertRaises(UserCancelled):
                service.preview_full(item, request, self.event)
            loader.assert_not_called()
