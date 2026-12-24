import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QTimer, Qt, QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from document_search.i18n import using_region
from document_search.api.client import DsmClient, Session, INDICATE_API
from document_search.config.settings import Config, SettingsStore
from document_search.search.service import DocumentService
from document_search.ui.main_window import MainWindow
from tests.fakes import MemoryStore
from tests.test_client import hit, page
from tests.waiting import COMPLETION_TIMEOUT, wait_for


class CountingBackend:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.block = False
        self.count_requests = []
        self.search_requests = []
        self.native_override = None

    def post(self, values):
        if values.get("api") == "SYNO.API.Info":
            return dict(success=True, data={})
        keyword = json.loads(values["keyword"])
        technical, native = (5267, 1202) if keyword == "first" else (1527, 348)
        if values["api"] == INDICATE_API:
            self.count_requests.append(dict(values))
            if self.block and keyword == "first":
                self.started.set()
                self.release.wait(5)
            return dict(
                success=True,
                data=dict(
                    file=(
                        self.native_override
                        if self.native_override is not None
                        else native
                    ),
                    document=native,
                    image=0,
                    audio=0,
                    video=0,
                ),
            )
        self.search_requests.append(dict(values))
        offset = json.loads(values["from"])
        rows = (
            [
                hit(keyword + ".pdf", "/synthetic/" + keyword + ".pdf"),
                hit(keyword + "2.pdf", "/synthetic/" + keyword + "2.pdf"),
            ]
            if offset == 0
            else []
        )
        return page(rows, technical)


class NativeCountUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.backend = CountingBackend()
        self.config = Config(
            dsm_url="https://nas.example.invalid", username="synthetic", page_size=2
        )
        self.service = DocumentService(
            self.config,
            store=MemoryStore(),
            client_factory=lambda s: DsmClient(self.backend, session=s),
        )
        self.service.vault().save_session(Session("synthetic", time.time() + 60))
        self.window = MainWindow(
            self.config,
            SettingsStore(Path(self.folder.name) / "settings.json"),
            service=self.service,
            update_checker=lambda *a: ("current", ""),check_session_on_start=False,
        )
        self.window.set_connection_status('connected')
        self.window.search_flow_part.maybe_probe_related=lambda:None
        # Feste Folge von Seitenanfragen: ohne Suche nach Schreibweisen (Abnahme S-d)
        self.window.search_flow_part.related.name_spellings_enabled = False
        self.addCleanup(self.dispose)

    def wait(self, predicate, seconds=COMPLETION_TIMEOUT, *, state=None):
        wait_for(predicate, seconds, state=state)

    def dispose(self):
        self.backend.release.set()
        for task in self.window.jobs.values():
            task.cancelled.set()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.window.close()
        self.window.pool.waitForDone(5000)
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def search(self, keyword):
        self.window.search_input.setText(keyword)
        QTest.mouseClick(self.window.search_button, Qt.MouseButton.LeftButton)

    def stage_spellings(self):
        related = self.window.search_flow_part.related
        related.name_spellings_enabled = True
        related.name_spelling_plan = lambda query: {query.text: ('zwirbelqusat',)}
        related.content_spelling_words = lambda query: (query.text,)
        name_started, name_release = threading.Event(), threading.Event()
        content_started, content_release = threading.Event(), threading.Event()

        def name(*_args):
            name_started.set()
            name_release.wait(5)
            return {}

        def content(*_args):
            content_started.set()
            content_release.wait(5)
            from document_search.errors import SearchError
            raise SearchError('Gestellter Fehler')

        for module, replacement in (('search_name_spellings.run_spellings', name),
                                    ('search_content_spellings.run_content', content)):
            patcher = patch('document_search.ui.main.' + module, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(name_release.set)
        self.addCleanup(content_release.set)
        return name_started, name_release, content_started, content_release

    def test_waits_for_both_spelling_jobs_even_if_the_second_fails(self):
        name_started, name_release, content_started, content_release = self.stage_spellings()
        self.search('zwirbelquast')
        self.wait(name_started.is_set)
        self.assertIn('at least 2 files', self.window.count_presentation().summary())
        self.assertEqual(self.backend.count_requests, [])
        name_release.set()
        self.wait(content_started.is_set)
        self.assertEqual(self.backend.count_requests, [])
        content_release.set()
        self.wait(lambda: self.window.count_state == 'confirmed')
        self.assertEqual(len(self.backend.count_requests), 1)

    def test_aborting_spellings_does_not_skip_the_waiting_count(self):
        flow = self.window.search_flow_part
        name_started, name_release, content_started, _ = self.stage_spellings()
        self.search('zwirbelquast')
        self.wait(name_started.is_set)
        flow.cancel_current()
        name_release.set()
        self.wait(lambda: self.window.count_state == 'confirmed')
        self.assertFalse(content_started.is_set())
        self.assertEqual(len(self.backend.count_requests), 1)

    def test_count_starts_once_when_spelling_jobs_exceed_the_deadline(self):
        name_started, name_release, content_started, content_release = self.stage_spellings()
        with patch('document_search.ui.main.search_paging.COUNT_WAIT_MS', 100):
            self.search('zwirbelquast')
            self.wait(name_started.is_set)
            self.wait(lambda: self.window.count_state == 'confirmed')
        self.assertFalse(content_started.is_set())
        name_release.set()
        self.wait(content_started.is_set)
        content_release.set()
        related = self.window.search_flow_part.related
        self.wait(lambda: not related.spellings_pending())
        self.assertEqual(len(self.backend.count_requests), 1)

    def test_aborting_spellings_after_the_deadline_keeps_the_count_result(self):
        flow = self.window.search_flow_part
        self.backend.block = True
        name_started, name_release, content_started, _ = self.stage_spellings()
        with patch('document_search.ui.main.search_paging.COUNT_WAIT_MS', 100):
            self.search('first')
            self.wait(name_started.is_set)
            self.wait(self.backend.started.is_set)
        flow.cancel_current()
        name_release.set()
        self.backend.release.set()
        self.wait(lambda: self.window.count_state == 'confirmed')
        self.assertFalse(content_started.is_set())
        self.assertEqual(self.window.native_counts.file, 1202)

    def test_internal_cancellation_discards_a_waiting_count(self):
        flow = self.window.search_flow_part
        name_started, name_release, _, _ = self.stage_spellings()
        self.search('zwirbelquast')
        self.wait(name_started.is_set)
        # Account and connection changes cancel the old search before replacing its service.
        flow.cancel_search()
        name_release.set()
        self.wait(lambda: not self.window.jobs)
        self.assertEqual(self.window.count_state, 'unavailable')
        self.assertEqual(self.backend.count_requests, [])

    def test_stale_count_is_ignored_and_ui_remains_responsive(self):
        self.backend.block = True
        self.search("first")
        self.wait(self.backend.started.is_set)
        heartbeat = []
        QTimer.singleShot(0, lambda: heartbeat.append(True))
        self.wait(lambda: bool(heartbeat))
        # During a running query the button now cancels. Enter explicitly
        # starts the replacement query while the stale count is still returning.
        self.window.search_input.setText("second")
        QTest.keyClick(self.window.search_input, Qt.Key.Key_Return)
        self.wait(lambda: self.window.native_counts is not None)
        self.assertEqual(self.window.native_counts.file, 348)
        self.backend.release.set()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(self.window.native_counts.file, 348)
        self.assertIn('348 file(s)', self.window.result_status.summary.text())
        self.assertEqual(self.window.last_results.page.total, 1527)

    def test_editing_the_draft_does_not_change_active_count_context(self):
        self.backend.block = True
        self.search("first")
        self.wait(self.backend.started.is_set)
        self.window.search_input.setText("second")
        self.backend.release.set()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(self.window.native_counts.file, 1202)
        self.assertEqual(json.loads(self.backend.count_requests[0]["keyword"]), "first")

    def test_cancel_invalidates_a_pending_count_without_discarding_loaded_hits(self):
        self.backend.block = True
        self.search("first")
        self.wait(self.backend.started.is_set)
        self.window.cancel()
        self.backend.release.set()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertIsNone(self.window.native_counts)
        self.assertEqual(self.window.model.rowCount(), 2)
        self.assertEqual(self.window.count_state, "unavailable")

    def test_native_count_is_never_a_pagination_cap(self):
        self.backend.native_override = 1
        self.search("second")
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(self.window.model.rowCount(), 2)
        self.assertEqual(self.window.native_counts.file, 1)
        self.assertEqual(
            [json.loads(r["from"]) for r in self.backend.search_requests], [0, 2, 2]
        )

    def test_5279_technical_total_1214_rows_and_two_empty_probes(self):
        self.enterContext(using_region("de_DE"))
        from dataclasses import replace

        self.window.config = replace(self.config, page_size=20)
        order = []

        def post(values):
            if values.get("api") == "SYNO.API.Info":
                return dict(success=True, data={})
            if values["api"] == INDICATE_API:
                order.append("indicate")
                return dict(
                    success=True,
                    data=dict(file=1213, document=1200, image=0, audio=0, video=0),
                )
            offset, size = json.loads(values["from"]), json.loads(values["size"])
            order.append(offset)
            rows = [
                hit(f"file-{i}.pdf", f"/synthetic/file-{i}.pdf")
                for i in range(offset, min(1214, offset + size))
            ]
            if offset == 0:
                rows[0]["SYNOMDIsDir"] = True
            return page(rows, 5279)

        self.backend.post = post
        self.search("Urlaub")
        # 1,214 synthetic rows require multiple Qt model updates. This is a
        # functional completion test, not a strict eight-second benchmark.
        # Keep a finite bulk-test budget while checking all results below.
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending,
                  seconds=30)
        self.assertEqual(order[:3], [0, "indicate", 20])
        self.assertEqual(order[-3:], [1120, 1214, 1214])
        self.assertEqual(self.window.model.rowCount(), 1214)
        self.assertEqual(self.window.native_counts.file, 1213)
        self.assertEqual(self.window.last_results.page.total, 5279)
        self.assertEqual(self.window.end_state, "observed")
        for text in (
            self.window.total.text(),
            self.window.result_status.summary.text(),
        ):
            self.assertNotIn("5.279", text)
            self.assertNotIn("abweich", text)
            self.assertNotIn("unvollständig", text)
        self.assertIn('1.213 file(s)', self.window.total.text())
        self.assertIn('Loaded: 1.214', self.window.result_status.summary.text())
        self.assertIn('Displayed: 1.214', self.window.result_status.summary.text())
        self.assertIn('1 folder(s)', self.window.total.text())
        self.assertIn("5.279", self.window.result_status.extra)
        self.assertIn('End of results observed', self.window.total.text())

    def test_count_timeout_releases_pagination_and_keeps_error_details(self):
        from document_search.errors import TransportError

        # A different keyword must survive the count retry.
        original = self.backend.post
        order = []

        def post(values):
            if values.get("api") == "SYNO.API.Info":
                return original(values)
            if values["api"] == INDICATE_API:
                order.append("indicate")
                raise TransportError(
                    "Zeitüberschreitung bei der DSM-Abfrage (Timeout: 60 Sekunden).",
                    retryable=True,
                    kind="timeout",
                )
            order.append(json.loads(values["from"]))
            return original(values)

        self.backend.post = post
        self.search("a different keyword")
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(order[0], 0)
        self.assertEqual([item for item in order if item != "indicate"], [0, 2, 2])
        self.assertEqual(order.count("indicate"), 2)
        self.assertEqual(self.window.model.rowCount(), 2)
        self.assertEqual(self.window.end_state, "observed")
        self.assertEqual(self.window.count_state, "unavailable")
        self.assertIn("Zeitüberschreitung", self.window.result_status.extra)
        self.assertIn("unknown", self.window.total.text())
        self.assertNotIn("1.527", self.window.total.text())
        self.assertNotIn("unvollständig", self.window.total.text())
        self.assertEqual(self.service.sessions().state, 'connected')

    def test_pending_count_does_not_block_pagination_or_independent_search(
        self,
    ):
        from document_search.errors import TransportError

        original = self.backend.post
        self.backend.block = True

        def post(values):
            if values["api"] == INDICATE_API:
                self.backend.count_requests.append(dict(values))
                self.backend.started.set()
                self.backend.release.wait(5)
                raise TransportError(
                    "Zeitüberschreitung", retryable=False, kind="timeout"
                )
            return original(values)

        self.backend.post = post
        self.search("first")
        self.wait(self.backend.started.is_set)
        self.wait(lambda: len(self.backend.search_requests) > 1)
        self.assertEqual(self.window.count_state, "pending")
        # Simulate a successful already-in-flight request from another consumer.
        result = self.service.search("first", "all", 2, threading.Event())
        self.assertEqual(result.page.total, 5267)
        self.assertEqual(self.service.sessions().state, 'connected')
        self.backend.release.set()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(self.window.model.rowCount(), 2)
        self.assertEqual(self.service.sessions().state, 'connected')
        self.assertIn("Zeitüberschreitung", self.window.result_status.extra)

    def test_one_empty_page_does_not_cut_off_later_hits(self):
        original = self.backend.post
        self.backend.native_override = 3
        offsets = []

        def post(values):
            if values["api"] == INDICATE_API:
                return original(values)
            offset = json.loads(values["from"])
            offsets.append(offset)
            if offset == 2 and offsets.count(2) == 2:
                return page([hit("later.pdf", "/synthetic/later.pdf")], 1527)
            return original(values)

        self.backend.post = post
        self.search("second")
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(offsets, [0, 2, 2, 3, 3])
        self.assertEqual(self.window.model.rowCount(), 3)
        self.assertEqual(self.window.end_state, "observed")
        self.assertNotIn("abweich", self.window.result_status.summary.text())
