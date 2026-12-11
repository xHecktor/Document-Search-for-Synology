"""Batch manifests keep all existing per-file permissions and size checks."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest
from unittest.mock import Mock

from document_search.drive.paths import Availability, ResolvedPath
from document_search.errors import ConfigurationError, UserCancelled
from document_search.preview.batch import prepare, execute
from document_search.preview.policy import MAX_DOWNLOAD_BYTES
from document_search.search.models import SearchHit
from document_search.search.service import DocumentService
from document_search.config.settings import Config


class PreviewBatchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.path = self.root / "synthetic.txt"
        self.path.write_text("Synthetische Vorschau", encoding="utf-8")
        self.hit = SearchHit("synthetic.txt", "/test/synthetic.txt", "", False, size=1)
        self.event = threading.Event()
        self.state = Availability.ONLINE
        self.resolver = SimpleNamespace(
            validated=lambda path: (ResolvedPath(str(self.path), True, self.state), SimpleNamespace(windows_root=str(self.root))),
            resolve=lambda path: ResolvedPath(str(self.path), True, self.state),
        )
        self.service = DocumentService(Config(), resolver=self.resolver)

    def test_preparation_reads_no_contents_and_uses_actual_size_then_real_bounded_worker(self):
        original = self.service.preview_full
        self.service.preview_full = Mock(wraps=original)
        plan = prepare(self.service, (self.hit, self.hit), "preview", self.event)
        self.service.preview_full.assert_not_called()
        self.assertEqual(len(plan.items), 1)
        self.assertEqual(plan.duplicates, 1)
        self.assertEqual(plan.total_bytes, self.path.stat().st_size)
        path, value = execute(self.service, plan.items[0], "preview", self.event)
        self.assertEqual(value.content, "Synthetische Vorschau")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "Synthetische Vorschau")

    def test_changed_file_invalidates_its_confirmed_manifest_entry(self):
        plan = prepare(self.service, (self.hit,), "preview", self.event)
        self.path.write_text("Veränderter Inhalt", encoding="utf-8")
        with self.assertRaises(ConfigurationError):
            execute(self.service, plan.items[0], "preview", self.event)

    def test_local_unreadable_unsupported_missing_and_oversize_do_not_read(self):
        self.state = Availability.LOCAL
        self.assertEqual(prepare(self.service, (self.hit,), "preview", self.event).local, 1)
        self.state = Availability.ONLINE
        for item in (replace(self.hit, readable=False), replace(self.hit, is_dir=True),
                     replace(self.hit, name="unsupported.mp4")):
            self.assertEqual(prepare(self.service, (item,), "preview", self.event).skipped, 1)
        self.path.unlink()
        self.assertEqual(prepare(self.service, (self.hit,), "preview", self.event).skipped, 1)
        with self.path.open("wb") as stream:
            stream.truncate(MAX_DOWNLOAD_BYTES + 1)
        self.assertEqual(prepare(self.service, (self.hit,), "preview", self.event).skipped, 1)

    def test_folder_actions_deduplicate_parents_without_file_reads(self):
        self.resolver.validated = lambda path: (ResolvedPath("C:\\Drive" + path.replace("/", "\\"), True, Availability.ONLINE), None)
        self.service.open = Mock(return_value=None)
        self.service.reveal = Mock()
        hits = (replace(self.hit, share_path="/test/a.txt"), replace(self.hit, share_path="/test/b.txt"))
        plan = prepare(self.service, hits, "folder", self.event)
        self.assertEqual((len(plan.items), plan.duplicates, plan.total_bytes), (1, 0, 0))
        self.service.open.assert_not_called()
        execute(self.service, plan.items[0], "folder", self.event)
        self.service.reveal.assert_called_once_with(tuple(hits))

    def test_cancel_before_read_executes_nothing(self):
        plan = prepare(self.service, (self.hit,), "preview", self.event)
        self.event.set()
        with self.assertRaises(UserCancelled):
            prepare(self.service, (self.hit,), "preview", self.event)
        with self.assertRaises(UserCancelled):
            execute(self.service, plan.items[0], "preview", self.event)
