import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import threading
import time
import unittest

from tests.vocabulary_fixture import VocabularyDirectory
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document_search.api.client import DsmClient, Session
from document_search.config.settings import Config, SettingsStore
from document_search.drive.paths import PathMapping, PathResolver
from document_search.search.service import DocumentService
from document_search.testlauf_wait import wait_ms
from document_search.ui.dialogs import LoginDialog, SettingsDialog
from document_search.ui.main_window import MainWindow
from tests.fakes import MemoryStore,FakeToolCatalog
from tests.test_client import FakeTransport, hit as raw_hit, page


def hit(name='Büro & Rechnung ①.pdf',share=None,is_dir='n'):
    # Distinct synthetic names must refer to distinct files unless an explicit
    # shared path is the subject of the test.
    return raw_hit(name,share if share is not None else '/home/Drive/'+name,is_dir)


class UiTests(unittest.TestCase):
    def test_explicit_open_revalidates_even_when_search_cached_no_path(self):
        from dataclasses import replace

        self.transport.responses = [page([hit("Online.pdf")])]
        self.search()
        self.window.preview_button.setChecked(False)
        self.window.table.setCurrentIndex(self.window.proxy.index(0, 0))
        item, _ = self.window.model.rows[0]
        self.window.model.rows[0] = (item, None)
        main_thread = threading.get_ident()
        threads = []
        self.service.startfile = lambda path: (self.opened.append(path), threads.append(threading.get_ident()))
        self.window.open_selected()
        self.wait(lambda: not self.window.jobs)
        self.assertEqual(len(self.opened), 1)
        self.assertTrue(all(thread != main_thread for thread in threads))
        self.window.model.rows[0] = (replace(item, share_path="/unmapped/Online.pdf"), None)
        self.window.open_selected()
        self.wait(lambda: not self.window.jobs)
        self.assertEqual(len(self.opened), 1)
        self.assertTrue(self.window.status.text())

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = VocabularyDirectory()
        self.config = Config.from_settings(
            {
                "dsm_url": "https://nas.example.invalid",
                "username": "tester",
                "page_size": 2,
            }
        )
        # Existing fixture pages have exact totals; serve and separately record
        # explicit empty end probes without consuming the next search variant.
        self.transport = FakeTransport(simulate_end=True)
        self.store = MemoryStore()
        self.opened = []
        from document_search.downloads import DownloadStore
        self.service = DocumentService(
            self.config,
            download_store=DownloadStore(Path(self.directory.name)/"Ablage"),
            store=self.store,
            client_factory=lambda s: DsmClient(self.transport, session=s),
            resolver=PathResolver(
                [PathMapping("/home/Drive", "C:\\Drive")],
                exists=lambda p: True,
                canonicalize=lambda p: p,
            ),
            startfile=self.opened.append,
        )
        self.service.vault().save_session(
            Session("session-for-tests", time.time() + 600)
        )
        self.window = MainWindow(
            self.config,
            SettingsStore(Path(self.directory.name) / "settings.json"),
            service=self.service,
            tool_catalog=FakeToolCatalog(),check_session_on_start=False,
        )
        self.window.show()
        self.service.sessions().activity(session=self.service.vault().session())
        self.window.set_connection_status('Verbunden')
        # Other UI contracts isolate the optional background suggestion probe.
        self.window.search_flow_part.maybe_probe_related=lambda:None
        # Abnahme S-d: die Variantensuche (Schreibweisen im Dateinamen) ist eine eigene Anfrage nach der
        # ersten Seite; Tests mit fester Folge von Antworten schließen sie aus (eigene Tests in
        # test_schreibweisen_sd; dessen Schritte schalten sie über spelling_session wieder ein).
        self.window.search_flow_part.related.name_spellings_enabled=False

    def wait(self, predicate, timeout=30, *, state=None):
        """Pump Qt while waiting for completion. Pass an explicit budget for timing assertions."""
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() >= deadline:
                details = f": {state()}" if state is not None else ""
                self.fail(f"Qt operation did not complete within {timeout:g} s{details}")
            wait_ms(5)

    def close_window(self, window):
        for task in window.jobs.values():
            task.cancelled.set()
        self.wait(lambda: not window.jobs and not window.prefetch_pending)
        window.close()
        # A hidden window can still be waiting for the shutdown coordinator.
        self.wait(lambda: getattr(window, '_close_ready', False) and not window.isVisible()
                  and not window.jobs and not window.tool_updates.busy
                  and not window.transfers.busy and not window.tiles.jobs,
                  timeout=5)
        for pool in (window.pool, window.files.pool, window.tool_updates.pool,
                     window.transfers.pool, window.tiles.pool, window.tiles.local_pool):
            self.assertTrue(pool.waitForDone(5000))
        self.app.processEvents()

    def tearDown(self):
        UiTests.close_window(self, self.window)
        # A fixture owns its diagnostic file too. Stop the global handler before
        # removing this window's directory, including late worker records.
        from document_search import diagnostics
        diagnostics.shutdown()
        # Child cleanups must run before their owning native window is deleted.
        self.doCleanups()
        # The fixture owns the native window after all worker pools have stopped.
        from shiboken6 import delete,isValid
        if isValid(self.window):delete(self.window)
        self.directory.cleanup()

    def search(self, keyword="Büro & Rechnung", mode="all"):
        self.window.search_input.setText(keyword)
        self.window.mode.setCurrentIndex(self.window.mode.findData(mode))
        QTest.mouseClick(self.window.search_button, Qt.MouseButton.LeftButton)
        self.wait(
            lambda: not self.window.jobs and not self.window.prefetch_pending,
            timeout=30,
        )

    def test_search_populates_unicode_table_and_total_from_worker_thread(self):
        payload = hit()
        payload.update(
            SYNOMDExtension="pdf",
            SYNOMDFSSize="2048",
            SYNOMDContentModificationDate="2026-10-01",
        )
        empty = page([], 9704)
        empty["data"]["has_error"] = True
        self.transport.responses = [page([payload], 9704), empty]
        gui_thread = threading.get_ident()
        original = self.transport.post

        def record_thread(parameters):
            self.assertNotEqual(threading.get_ident(), gui_thread)
            return original(parameters)

        self.transport.post = record_thread
        self.search(mode="content")
        self.assertEqual(self.window.model.rowCount(), 1)
        self.assertIn("Büro", self.window.model.index(0, 0).data())
        self.assertNotIn("9.704", self.window.total.text())
        self.assertIn("9.704", self.window.result_status.extra)
        self.assertEqual(self.window.model.index(0, 6).data(), "Dauerhaft lokal")
        self.assertEqual(
            json.loads(self.transport.requests[0]["keyword"]), "Büro & Rechnung"
        )

    def test_background_cache_loads_all_batches_and_scrolling_needs_no_requests(self):
        self.transport.responses = [
            page([hit()], 3),
            page([hit("Zwei.pdf"), hit("Drei.pdf")], 3),
        ]
        self.search()
        self.assertEqual(self.window.model.rowCount(), 3)
        self.assertEqual(
            [json.loads(r["from"]) for r in self.transport.requests], [0, 1]
        )
        self.assertEqual(
            [json.loads(r["size"]) for r in self.transport.requests], [2, 100]
        )
        self.assertEqual(self.window.end_state, "observed")
        # Abnahme L, Punkt 4: kein Laden beim Scrollen.
        self.window.table.verticalScrollBar().setValue(self.window.table.verticalScrollBar().maximum())
        self.app.processEvents()
        self.assertEqual(len(self.transport.requests), 2)

    def test_thousands_of_hits_are_all_accessible_from_cache(self):
        total = 10000
        responses = [
            page([hit(f"{i}.pdf", f"/home/Drive/{i}.pdf") for i in range(2)], total)
        ]
        for offset in range(2, total, 100):
            responses.append(
                page(
                    [
                        hit(f"{i}.pdf", f"/home/Drive/{i}.pdf")
                        for i in range(offset, min(offset + 100, total))
                    ],
                    total,
                )
            )
        self.transport.responses = responses
        self.search()
        self.assertEqual(self.window.model.rowCount(), total)
        self.assertEqual(self.window.model.index(total - 1, 0).data(), "9999.pdf")
        requests = len(self.transport.requests)
        self.window.table.scrollToBottom()
        self.app.processEvents()
        self.assertEqual(len(self.transport.requests), requests)
        self.assertEqual(self.window.end_state, "observed")
        self.assertEqual(self.window.progress.maximum(), total)
        self.assertEqual(self.window.progress.value(), total)

    def test_load_step_caps_last_batch_and_stops_requests(self):
        # Abnahme L, Punkt 1 und 2: die letzte Seite erreicht den Ladeschritt genau, dann hält die App an.
        from dataclasses import replace

        self.window.config = replace(self.config, load_step=100)
        self.transport.responses = [
            page([hit("First.pdf")], 500),
            page([hit(f"{i}.pdf") for i in range(99)], 500),
        ]
        self.search()
        self.assertEqual(self.window.model.rowCount(), 100)
        self.assertEqual(json.loads(self.transport.requests[1]["size"]), 99)
        self.assertEqual(len(self.transport.requests), 2)
        self.assertIn("Ladeschritt fertig", self.window.total.text())
        self.assertEqual(self.window.load_state.text(), "Ladeschritt fertig")
        self.assertFalse(self.window.next_button.isHidden())
        self.assertEqual(self.window.next_button.text(), "Nächste 100")
        self.assertEqual(self.window.more_button.text(), "Alle laden")
        self.assertTrue(self.window.more_button.isEnabled())

    def test_manual_loading_appends_instead_of_replacing_cached_rows(self):
        from dataclasses import replace

        self.window.config = replace(self.config, load_step=1)
        self.transport.responses = [page([hit()], 2), page([hit("Zwei.pdf")], 2)]
        self.assertTrue(self.window.more_button.isHidden())
        self.assertFalse(self.window.more_button.isEnabled())
        self.assertFalse(self.window.more_button.sizePolicy().retainSizeWhenHidden())  # Runde N2
        self.search()
        self.assertEqual(self.window.model.rowCount(), 1)
        self.assertTrue(self.window.more_button.isVisible())
        self.assertTrue(self.window.more_button.isEnabled())
        self.assertEqual(self.window.more_button.text(), "Alle laden")
        QTest.mouseClick(self.window.more_button, Qt.MouseButton.LeftButton)
        self.assertFalse(self.window.more_button.isEnabled())
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(self.window.model.rowCount(), 2)
        self.assertEqual(json.loads(self.transport.requests[1]["from"]), 1)
        # „Alle laden“ bis zum Ende: danach kein Knopf mehr und kein reservierter Platz (Runde N2).
        self.assertTrue(self.window.more_button.isHidden())
        self.assertFalse(self.window.more_button.sizePolicy().retainSizeWhenHidden())  # Runde N2

    def test_background_failure_keeps_cached_rows_and_resume_uses_same_offset(self):
        self.transport.responses = [
            page([hit()], 2),
            {"success": False, "error": {"code": 105}},
        ]
        self.search()
        self.assertEqual(self.window.model.rowCount(), 1)
        self.assertIn("105", self.window.status.text())
        self.transport.responses = [page([hit("Zwei.pdf")], 2)]
        self.window.resume_loading()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(self.window.model.rowCount(), 2)
        self.assertEqual(
            [json.loads(r["from"]) for r in self.transport.requests], [0, 1, 1]
        )

    def test_empty_batch_at_1202_is_incomplete_and_can_resume_same_position(self):
        total = 1204
        self.transport.responses = [page([hit("First.pdf"), hit("Second.pdf")], total)]
        self.transport.responses += [
            page([hit(f"{offset + i}.pdf") for i in range(100)], total)
            for offset in range(2, 1202, 100)
        ]
        empty = page([], total)
        empty["data"]["has_error"] = True
        self.transport.responses.append(empty)
        self.search()
        self.assertEqual(self.window.model.rowCount(), 1202)
        self.assertIn("Abruf unvollständig", self.window.total.text())
        self.assertTrue(self.window.more_button.isEnabled())
        self.assertEqual(self.window.stalled_offset, 1202)
        self.transport.responses = [page([hit("Last.pdf"), hit("Final.pdf")], total)]
        self.window.resume_loading()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(json.loads(self.transport.requests[-1]["from"]), 1202)
        self.assertEqual(self.window.model.rowCount(), total)
        self.assertIn("Abruf unvollständig", self.window.total.text())

    def test_raw_total_is_preserved_and_reported_end_is_distinct_from_full_cache(self):
        total = 5267
        self.transport.responses = [page([hit("First.pdf"), hit("Second.pdf")], total)]
        self.transport.responses += [
            page([hit(f"{offset + i}.pdf") for i in range(100)], total)
            for offset in range(2, 1202, 100)
        ]
        self.transport.responses.extend([page([], total), page([], total)])
        self.search()
        self.assertEqual(self.window.model.rowCount(), 1202)
        self.assertEqual(self.window.last_results.page.total, 5267)
        self.assertEqual(self.window.reported_total, 5267)
        self.assertEqual(self.window.progress.maximum(), 1202)
        self.assertEqual(self.window.progress.value(), 1202)
        self.assertFalse(self.window.more_button.isEnabled())
        self.assertEqual(self.window.end_state, "observed")
        self.assertNotIn("Vollständigkeit unbestätigt", self.window.total.text())
        self.assertIn("5.267", self.window.result_status.extra)

    def test_finder_1600_during_preload_continues_without_manual_loading(self):
        self.transport.responses = [
            page([hit("First.pdf")], 3),
            {"success": False, "error": {"code": 1600}},
            {"success": False, "error": {"code": 1600}},
            page([hit("Second.pdf")], 3),
            page([hit("Third.pdf")], 3),
        ]
        self.search()
        self.assertEqual(self.window.model.rowCount(), 3)
        self.assertEqual(
            [json.loads(r["from"]) for r in self.transport.requests], [0, 1, 1, 1, 2]
        )
        self.assertFalse(self.window.more_button.isEnabled())

    def test_initial_failed_page_can_be_resumed_and_raw_total_is_provisional(self):
        from unittest.mock import patch

        # Teil N4: vier Antworten 1600 (Versuch und drei Wiederholungen), ohne Wartezeit im Test.
        self.transport.responses = [{"success": False, "error": {"code": 1600}}] * 4
        with patch('document_search.search.service.RETRY_1600_SECONDS', (0, 0, 0)):
            self.search()
        self.assertEqual(self.window.stalled_offset, 0)
        self.assertTrue(self.window.more_button.isEnabled())
        self.transport.responses = [page([hit()], 5267)]
        from dataclasses import replace

        self.window.config = replace(self.window.config, load_step=1)
        self.window.resume_loading()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(json.loads(self.transport.requests[-1]["from"]), 0)
        self.assertNotIn("5.267", self.window.total.text())
        self.assertIn("unbekannt", self.window.total.text())
        self.assertIn("1 Dateien", self.window.total.text())

    def test_local_source_filter_does_not_change_nas_mode(self):
        from document_search.search.filters import Filters

        self.window.filters.restore(Filters(match_source="content"))
        self.transport.responses = [page([hit()])]
        self.search(mode="content")
        weights = json.loads(self.transport.requests[0]["search_weight_list"])
        self.assertEqual({w["field"] for w in weights}, {"SYNOMDTextContent"})
        self.assertEqual(self.window.proxy.rowCount(), 1)
        self.assertEqual(self.window.model.index(0, 7).data(), "Name und Volltext")

    def test_preview_marks_positive_terms_and_keeps_information_on_missing_file(self):
        from document_search.preview.reader import Preview
        from document_search.search.highlights import START, END
        from document_search.search.models import SearchHit

        payload = hit("Bericht.pdf")
        payload.update(
            SYNOMDAuthors="Müller",
            highlight={"SYNOMDTextContent": [f"Ein {START}Urlaub{END} am Meer"]},
        )
        item = SearchHit.from_payload(payload)
        pane = self.window.preview
        pane.show_details(item, None, "Urlaub NOT Entwurf")
        pane.show_preview(
            Preview("text", "Urlaub am Meer, Entwurf. Noch ein Urlaub."), item.name
        )
        self.assertEqual(len(pane.text.extraSelections()), 2)
        pane.move_match(1)
        self.assertEqual(pane.text.textCursor().selectedText(), "Urlaub")
        self.assertIn("Urlaub", pane.snippet.toPlainText())
        self.assertTrue(
            any(
                pane.metadata.item(row, 1).text() == "Müller"
                for row in range(pane.metadata.rowCount())
            )
        )
        pane.show_message("Keine lokale Datei")
        self.assertIn("Urlaub", pane.snippet.toPlainText())
        self.assertGreater(pane.metadata.rowCount(), 0)

    def test_stale_highlight_does_not_replace_current_selection(self):
        self.window.highlight_id = 100
        self.window.completed(99, "highlight", ({"text": "old", "total": 1}, 0))
        self.assertNotIn("old", self.window.preview.snippet.toPlainText())
        self.window.completed(100, "highlight", ({"text": "new", "total": 1}, 0))
        self.assertEqual(self.window.preview.snippet.toPlainText(), "new")

    def test_doubleclick_status_sort_keeps_opened_hit_in_view(self):
        """A changing availability badge must not make an opened hit appear lost."""
        from document_search.search.models import SearchHit
        from document_search.drive.paths import Availability, ResolvedPath

        w = self.window
        hits = [
            SearchHit(f"Datei-{i:02}.bin", f"/Freigabe/Datei-{i:02}.bin",
                      "", False, "bin", 4, "1", doc_id=f"synthetic-{i}")
            for i in range(40)
        ]
        w.model.append_rows([(item, None) for item in hits])
        w.table.sortByColumn(6, Qt.SortOrder.AscendingOrder)
        self.app.processEvents()
        target = hits[-1]
        source = w.model.index(len(hits) - 1, 0)
        before = w.proxy.mapFromSource(source)
        w.table.scrollTo(before)
        w.table.setCurrentIndex(before)
        self.app.processEvents()
        after = ResolvedPath(str(Path(self.directory.name) / target.name),
                             True, Availability.CACHED)
        # Other UI tests verify native double-click dispatch. Here we test
        # the status change deterministically, without offscreen mouse geometry.
        w.files.update_path(target, after, keep_visible=True)
        self.app.processEvents()
        QTest.qWait(50)
        self.assertEqual(w.proxy.visible_hits, len(hits))
        current, _ = w.selected()
        self.assertEqual(current, target)
        moved = w.proxy.mapFromSource(source)
        self.assertTrue(moved.isValid())
        self.assertEqual(w.model.rows[-1][1], after)
        self.assertTrue(w.table.visualRect(moved).intersects(
            w.table.viewport().rect()))

    def test_sorting_keeps_open_action_bound_to_correct_hit(self):
        self.transport.responses = [
            page(
                [
                    hit("Zwei.pdf", "/home/Drive/Zwei.pdf"),
                    hit("A.pdf", "/home/Drive/A.pdf"),
                ]
            )
        ]
        self.search()
        self.window.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.window.table.setCurrentIndex(self.window.proxy.index(0, 0))
        self.window.open_selected()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(self.opened, [r"C:\Drive\A.pdf"])
        self.window.copy_path()
        self.assertEqual(self.app.clipboard().text(), r"C:\Drive\A.pdf")

    def test_cancel_keeps_ui_responsive_and_discards_late_results(self):
        started, release = threading.Event(), threading.Event()
        original = self.transport.post

        def delayed(parameters):
            started.set()
            release.wait(2)
            return original(parameters)

        self.transport.post = delayed
        self.transport.responses = [page([hit()])]
        self.window.search_input.setText("rechnung")
        self.window.start_search()
        self.wait(started.is_set)
        self.window.search_input.setFocus()
        QTest.keyClick(self.window.search_input,Qt.Key.Key_Escape)
        self.assertTrue(self.window.search_button.isEnabled())
        self.assertIn("Suche abgebrochen", self.window.status.text())
        release.set()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(self.window.model.rowCount(), 0)

    def test_login_dialog_masks_and_clears_password_without_preempting_dsm_code_request(self):
        dialog = LoginDialog(self.config)
        dialog.password.setText("password-for-tests")
        self.assertFalse(hasattr(dialog,"otp"))
        self.assertEqual(dialog.password.echoMode(), dialog.password.EchoMode.Password)
        self.assertEqual(dialog.take_credentials(), ("password-for-tests", None))
        self.assertEqual(dialog.password.text(), "")
        dialog.close()

    def test_new_search_discards_late_page_from_previous_query(self):
        started, release = threading.Event(), threading.Event()

        def post(parameters):
            keyword = json.loads(parameters["keyword"])
            if keyword == "old":
                started.set()
                release.wait(2)
                return page([hit("Old.pdf")])
            return page([hit("New.pdf")])

        self.transport.post = post
        self.window.search_input.setText("old")
        self.window.start_search()
        self.wait(started.is_set)
        self.window.search_input.setText("new")
        self.window.start_search()
        self.wait(lambda: self.window.model.rowCount() == 1)
        release.set()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(self.window.model.index(0, 0).data(), "New.pdf")

    def test_open_and_cancel_during_prefetch_keep_existing_cache(self):
        started, release = threading.Event(), threading.Event()
        original = self.transport.post

        def delayed(parameters):
            if parameters["api"].endswith(".Search") and json.loads(parameters["from"]) > 0:
                started.set()
                release.wait(2)
            return original(parameters)

        self.transport.post = delayed
        self.transport.responses = [
            page([hit("A.pdf", "/home/Drive/A.pdf")], 2),
            page([hit("Late.pdf")], 2),
        ]
        self.window.search_input.setText("rechnung")
        self.window.start_search()
        self.wait(started.is_set)
        self.window.table.setCurrentIndex(self.window.proxy.index(0, 0))
        self.window.open_selected()
        # File opening no longer owns the search/action slot. Wait for its
        # observable result while the independent fetch remains blocked.
        self.wait(lambda: bool(self.opened))
        self.assertEqual(self.opened, [r"C:\Drive\A.pdf"])
        self.window.cancel()
        release.set()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(self.window.model.rowCount(), 1)
        self.assertTrue(self.window.more_button.isEnabled())
        self.assertIn("Abgebrochen", self.window.status.text())
        self.assertEqual(self.window.progress.maximum(), 1)
        self.assertEqual(self.window.progress.value(), 1)

    def test_update_search_button_mouse_dispatches_without_network(self):
        """A native Qt click reaches the update checker but never queries a server."""
        from document_search.ui.update_dialog import UpdateDialog

        with patch.object(self.window, "check_updates") as check:
            dialog = UpdateDialog(self.window)
            dialog.show()
            self.app.processEvents()
            try:
                self.assertTrue(dialog.check.isEnabled())
                QTest.mouseClick(dialog.check, Qt.MouseButton.LeftButton)
                check.assert_called_once_with()
            finally:
                dialog.close()
                self.app.processEvents()

    def test_all_component_buttons_dispatch_without_installation(self):
        """Exercise install/check controls with spies; no installer is ever started."""
        from dataclasses import replace
        from document_search.ui.update_dialog import UpdateDialog

        manager = self.window.tool_updates
        with (
            patch.object(manager, "check_function") as check,
            patch.object(manager, "request") as request,
            patch.object(self.window, "install_update") as install,
        ):
            dialog = UpdateDialog(self.window)
            dialog.show()
            self.app.processEvents()
            try:
                key = "tesseract"
                manager.states[key]=replace(manager.states[key],installed=True)
                dialog.components.table.setCurrentCell(dialog.components.keys.index(key),0)
                dialog.components.refresh()
                button = dialog.components.function
                self.assertEqual(button.text(), "Erneut prüfen")
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                check.assert_called_once_with(key)
                request.assert_not_called()

                keys = list(manager.states)
                for identifier in keys:
                    manager.states[identifier] = replace(
                        manager.states[identifier], action="Installieren",
                        status="Nicht installiert",
                    )
                dialog.components.refresh()
                for identifier in keys:
                    dialog.components.table.setCurrentCell(dialog.components.keys.index(identifier),0)
                    self.app.processEvents()
                    button = dialog.components.primary_action
                    self.assertEqual(button.text(), "Installieren")
                    self.assertTrue(button.isEnabled())
                    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                self.assertEqual(
                    [call.args[0] for call in request.call_args_list], keys
                )
                install.assert_not_called()

                self.window.update_state = "available"
                dialog.refresh()
                dialog.components.table.setCurrentCell(dialog.components.keys.index('synology'),0)
                self.app.processEvents()
                self.assertTrue(dialog.install.isEnabled())
                self.assertTrue(dialog.components.primary_action.isVisible())
                QTest.mouseClick(dialog.components.primary_action, Qt.MouseButton.LeftButton)
                install.assert_called_once_with()
                self.assertEqual(request.call_count, len(keys))
            finally:
                dialog.close()
                self.app.processEvents()

    def test_update_check_is_async_and_notice_appears_without_installing(self):
        calls = []
        gui_thread = threading.get_ident()

        def check():
            calls.append(threading.get_ident())
            return "available"

        self.window.update_checker = check
        dialog = SettingsDialog(self.config, self.window)
        self.window.settings_dialog = dialog
        with patch("document_search.updates.restart_for_update") as install:
            self.window.check_updates()
            self.wait(lambda: not self.window.jobs)
            self.assertNotEqual(calls, [gui_thread])
            self.assertFalse(hasattr(self.window, "update_button"))
            with patch.object(self.window, "check_updates"):
                self.window.open_update_dialog()
            self.assertTrue(self.window.update_dialog.install.isEnabled())
            self.assertTrue(dialog.components.primary_action.isEnabled())
            self.assertIn("verfügbar", dialog.update_status.text())
            install.assert_not_called()
        self.window.update_checker = lambda: "current"
        self.window.check_updates()
        self.wait(lambda: not self.window.jobs)
        self.assertFalse(self.window.update_dialog.install.isEnabled())
        self.assertFalse(dialog.components.primary_action.isEnabled())
        self.window.settings_dialog = None
        dialog.close()

    def test_startup_checks_updates_and_shows_notice(self):
        window = MainWindow(
            self.config,
            self.window.settings_store,
            service=self.service,
            auto_check_updates=True,
            tool_catalog=FakeToolCatalog(),
            update_checker=lambda: "available",
        )
        window.show()
        self.wait(lambda: window.update_state == "available" and not window.jobs)
        self.assertFalse(hasattr(window, "update_button"))
        with patch.object(window, "check_updates"):
            window.open_update_dialog()
        self.assertIn("verfügbar", window.update_dialog.status.text())
        self.close_window(window)

    def test_split_layout_live_filters_and_saved_query_loading(self):
        from PySide6.QtWidgets import QSplitter
        from document_search.search.filters import Filters

        self.transport.responses = [
            page(
                [
                    {
                        **hit("Urlaub.pdf", "/home/Drive/Urlaub.pdf"),
                        "SYNOMDExtension": "pdf",
                    },
                    {
                        **hit("Entwurf.docx", "/home/Drive/Entwurf.docx"),
                        "SYNOMDExtension": "docx",
                    },
                ],
                3,
            ),
            page([hit("Urlaub Ordner", "/home/Drive/Urlaub Ordner", "y")], 3),
        ]
        self.search()
        self.assertIsInstance(self.window.splitter, QSplitter)
        self.assertEqual(self.window.right_splitter.count(), 2)
        requests = len(self.transport.requests)
        self.window.filters.extensions.setText("pdf")
        self.wait(lambda: self.window.proxy.rowCount() == 1)
        self.assertEqual(self.window.proxy.index(0, 0).data(), "Urlaub.pdf")
        self.assertEqual(len(self.transport.requests), requests)
        self.window.preview_button.setChecked(False)
        self.assertFalse(self.window.preview.isVisible())
        self.window.filters.store.save(
            "PDF Urlaub", "urlaub", "name", Filters(extensions="pdf")
        )
        entry = self.window.filters.store.load()["PDF Urlaub"]
        self.transport.responses = [
            page([{**hit("Urlaub.pdf"), "SYNOMDExtension": "pdf"}])
        ]
        self.window.load_saved_search(entry)
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        self.assertEqual(self.window.search_input.text(), "urlaub")
        self.assertEqual(self.window.mode.currentData(), "name")
        self.assertEqual(self.window.proxy.rowCount(), 1)

    def test_preview_reads_in_worker_and_discards_late_selection(self):
        self.window.preview_button.setChecked(True)  # automatic small-window default is hidden
        from document_search.preview.reader import Preview

        self.transport.responses = [
            page([hit("A.txt", "/home/Drive/A.txt"), hit("B.txt", "/home/Drive/B.txt")])
        ]
        self.search()
        started, release = threading.Event(), threading.Event()
        gui_thread = threading.get_ident()

        def preview(hit, cancelled, *, text_ready=None):
            self.assertNotEqual(threading.get_ident(), gui_thread)
            if hit.name == "A.txt":
                started.set()
                release.wait(2)
            return Preview("text", hit.name + " Müller")

        self.service.preview = preview
        self.window.table.setCurrentIndex(self.window.proxy.index(0, 0))
        self.wait(started.is_set)
        self.window.table.setCurrentIndex(self.window.proxy.index(1, 0))
        self.wait(lambda: self.window.preview.text.toPlainText() == "B.txt Müller")
        release.set()
        self.wait(lambda: not self.window.jobs)
        self.assertEqual(self.window.preview.text.toPlainText(), "B.txt Müller")

    def test_pdf_preview_is_rendered_by_integrated_qt_pdf_view(self):
        from tests.fakes import searchable_pdf
        from PySide6.QtPdf import QPdfDocument
        from document_search.preview.reader import Preview

        path = Path(self.directory.name) / "preview.pdf"
        path.write_bytes(searchable_pdf())
        self.window.preview.terms = ["Urlaub"]
        self.window.preview.show_preview(
            Preview("pdf", path.read_bytes()), "preview.pdf"
        )
        self.wait(
            lambda: self.window.preview.document.status() == QPdfDocument.Status.Ready
        )
        self.assertEqual(self.window.preview.document.pageCount(), 1)
        self.assertIn("Urlaub", self.window.preview.document.getAllText(0).text())
        self.wait(lambda: self.window.preview.search_model.count() == 2, timeout=10)
        self.window.preview.move_match(1)
        self.assertEqual(self.window.preview.pdf.currentSearchResultIndex(), 1)
        self.assertIs(
            self.window.preview.stack.currentWidget(), self.window.preview.pdf
        )
        self.window.preview.show_message("Cleared")
        self.assertEqual(self.window.preview.document.pageCount(), 0)

    def test_keyboard_can_search_focus_filters_toggle_preview_and_open(self):
        self.window.preview_button.setChecked(True)  # test hiding an explicitly open preview
        # Provide room for both panes; a splitter cannot grow a pane while the
        # neighbouring pane is already at its minimum on an offscreen laptop.
        self.window.resize(1280, 800)
        self.window.activateWindow()
        self.app.processEvents()
        self.window.filter_button.setChecked(True)
        self.app.processEvents()
        handle = self.window.splitter.handle(1)
        before = self.window.splitter.sizes()
        handle.setFocus()
        QTest.keyClick(handle, Qt.Key.Key_Right)
        self.assertGreater(self.window.splitter.sizes()[0], before[0])
        self.window.search_input.setFocus()
        QTest.keyClick(self.window, Qt.Key.Key_F8)
        self.assertFalse(self.window.preview_button.isChecked())
        self.transport.responses = [page([hit("A.pdf", "/home/Drive/A.pdf")])]
        self.window.search_input.setText("urlaub")
        QTest.keyClick(self.window.search_input, Qt.Key.Key_Return)
        self.wait(lambda: not self.window.jobs)
        self.window.table.setCurrentIndex(self.window.proxy.index(0, 0))
        self.window.table.setFocus()
        QTest.keyClick(self.window.table, Qt.Key.Key_Return)
        self.wait(lambda: not self.window.jobs)
        self.assertEqual(self.opened, [r"C:\Drive\A.pdf"])

    def test_preview_positions_zoom_detach_and_layout_round_trip(self):
        from PySide6.QtPdfWidgets import QPdfView

        self.window.set_preview_position("right")
        self.assertEqual(
            self.window.right_splitter.orientation(), Qt.Orientation.Horizontal
        )
        self.window.right_splitter.setSizes([600, 400])
        right_sizes = self.window.right_splitter.sizes()
        self.window.set_preview_position("bottom")
        self.assertEqual(
            self.window.right_splitter.orientation(), Qt.Orientation.Vertical
        )
        self.window.set_preview_position("right")
        self.assertEqual(self.window.right_splitter.sizes(), right_sizes)
        self.window.preview.zoom.setCurrentIndex(
            self.window.preview.zoom.findData("page")
        )
        self.assertEqual(
            self.window.preview.pdf.zoomMode(), QPdfView.ZoomMode.FitInView
        )
        self.window.preview.zoom.setCurrentIndex(
            self.window.preview.zoom.findData("custom")
        )
        self.window.preview.zoom_percent.setValue(175)
        self.assertEqual(self.window.preview.pdf.zoomFactor(), 1.75)
        self.window.detach_preview()
        self.assertEqual(self.window.right_splitter.count(), 1)
        self.window.preview_dialog.close()
        self.app.processEvents()
        self.assertEqual(self.window.right_splitter.count(), 2)
        self.close_window(self.window)
        restored = MainWindow(
            self.config, self.window.settings_store, service=self.service
        )
        try:
            self.assertEqual(restored.preview_position, "right")
            self.assertEqual(restored.preview.zoom.currentData(), "custom")
            self.assertEqual(restored.preview.zoom_percent.value(), 175)
            self.assertEqual(restored.config, self.config)
        finally:
            self.close_window(restored)

    def test_facets_show_loaded_counts_combine_and_remove(self):
        from document_search.search.filters import Filters

        self.transport.responses = [
            page(
                [
                    {**hit("A.pdf"), "SYNOMDExtension": "pdf"},
                    {**hit("B.xlsx"), "SYNOMDExtension": "xlsx"},
                ],
                2,
            )
        ]
        self.search()
        self.assertEqual(self.window.filters.category_counts["documents"], 1)
        self.assertEqual(self.window.filters.category_counts["tables"], 1)
        self.window.filters.restore(
            Filters(categories=("documents",), availability="local")
        )
        self.wait(lambda: self.window.proxy.rowCount() == 1)
        self.assertGreater(self.window.filters.chips.count(), 0)
        self.window.filters.remove_filter("categories")
        self.wait(lambda: self.window.proxy.rowCount() == 2)
        self.assertEqual(self.window.filters.values().availability, ("synology_pinned", "local_available"))

    def test_settings_ui_round_trip_and_secret_free_local_persistence(self):
        from dataclasses import replace
        dialog = SettingsDialog(replace(self.config,directories_first=True))
        dialog.add_mapping("/home/Drive", r"C:\Drive", "Lokal")
        self.assertFalse(hasattr(dialog,"directories_first"))
        dialog.load_step.setValue(1000)
        dialog.result_memory_mb.set_limit(777)
        config = dialog.collect()
        self.window.settings_store.save(config)
        normalized = replace(config.with_account_settings(), account_storage_id=config.account_id)
        self.assertEqual(self.window.settings_store.load(), normalized)
        self.assertTrue(config.directories_first)
        self.assertEqual(config.load_step, 1000)
        self.assertEqual(config.result_memory_mb, 777)
        values = json.loads(self.window.settings_store.path.read_text(encoding="utf-8"))
        self.assertNotIn("password", values)
        self.assertNotIn("sid", values)
        self.assertEqual(values["local_mappings"][0]["windows_root"], r"C:\Drive")
        dialog.close()

    def test_session_expiry_is_visible_without_a_login_request(self):
        self.transport.responses = [{"success": False, "error": {"code": 106}}]
        with patch("document_search.ui.main.connection.LoginDialog") as dialog:
            dialog.return_value.exec.return_value = 0
            self.search()
            self.wait(lambda: dialog.call_count == 1)
            self.assertEqual(dialog.call_count, 1)
        self.assertIn("Sitzung abgelaufen", self.window.status.text())
        self.assertEqual(len(self.transport.requests), 1)
        self.assertIsNone(self.service.vault().session())

    def test_native_comparison_uses_actual_first_executed_request_context(self):
        from document_search.api_diagnostics.native import (
            application_parameters,
            decode,
        )

        self.transport.responses = [page([hit()])]
        self.search("synthetic & Urlaub")
        actual = {
            key: decode(value)
            for key, value in self.transport.requests[0].items()
            if key != "_sid"
        }
        reconstructed = application_parameters(**self.window.first_search_request)
        self.assertEqual(reconstructed, actual)
        self.assertEqual(reconstructed["query_serial"], 1)

    def test_slow_query_syntax_shows_warning_without_blocking_search(self):
        self.transport.responses = [page([hit("A.pdf", "/home/Drive/A.pdf")])]
        self.search("?rlaub")
        self.assertTrue(self.window.slow_query_notice.isVisible())
        self.assertIn("Wortanfang", self.window.slow_query_notice.text())
        self.assertTrue(self.transport.requests)
        self.window.search_input.setText("Urla*")
        self.app.processEvents()
        self.assertFalse(self.window.slow_query_notice.isVisible())
        self.assertEqual(self.window.slow_query_notice.text(), "")
        self.assertTrue(self.window.search_bar.sentence.startswith("Nach ‚Suche aktualisieren‘:"))
        self.assertEqual(self.window.search_button.text(), "Neu suchen" if self.window.search_bar.compact else "Suche aktualisieren")

    def test_invalid_search_displays_validation_message(self):
        self.window.search_input.setText("x" * 1025)
        self.window.start_search()
        self.assertTrue(self.window.status.isVisible())
        self.assertIn("1024", self.window.status.text())
        self.assertFalse(self.transport.requests)

    def test_unified_nas_editor_commits_draft_only_then_transmits_both_conditions(self):
        from document_search.ui.nas_query_dialog import NasQueryDialog
        from PySide6.QtCore import QTimer, QDate
        from PySide6.QtWidgets import QDialogButtonBox

        self.transport.responses = [page([hit("A.pdf", "/home/Drive/A.pdf")])]
        self.search("synthetic")
        # Incomplete set: confirmed operators would otherwise apply at once.
        self.window.stalled_offset = 0
        requests = len(self.transport.requests)
        failures = []

        def edit():
            dialog = self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog, NasQueryDialog)
                dialog.add(
                    dict(
                        field="SYNOMDContentModificationDate",
                        operator="atleast",
                        value="2025-01-01",
                        end="",
                    )
                )
                dialog.add(
                    dict(field="SYNOMDExtension", operator="exact", value="pdf", end="")
                )
                QTest.mouseClick(
                    dialog.buttons.button(QDialogButtonBox.StandardButton.Apply),
                    Qt.MouseButton.LeftButton,
                )
            except Exception as error:
                failures.append(error)
                if dialog:
                    dialog.reject()

        QTimer.singleShot(0, edit)
        # The permanent button is the main entry for the complete editor.
        QTest.mouseClick(self.window.all_filters_button, Qt.MouseButton.LeftButton)
        self.assertFalse(failures, failures)
        self.assertTrue(self.window.search_state.dirty)
        self.assertEqual(len(self.transport.requests), requests)
        self.assertEqual(self.window.model.rowCount(), 1)
        self.assertEqual(self.window.search_state.active.query.extra_criteria, ())
        prepared = self.window.prepared_query()
        self.assertEqual(len(prepared.extra_criteria), 2)
        self.transport.responses = [page([hit("B.pdf", "/home/Drive/B.pdf")])]
        self.window.start_search()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
        wire = json.loads(self.transport.requests[-1]["criteria_list"])
        self.assertEqual(
            {item["field"] for item in wire},
            {"SYNOMDContentModificationDate", "SYNOMDExtension"},
        )
        self.assertEqual(self.window.search_state.active.query, prepared)

    def test_local_filters_never_change_active_request_and_draft_requires_execute(self):
        self.transport.responses = [page([hit("A.pdf", "/home/Drive/A.pdf")])]
        self.search("rechnung")
        active = self.window.search_state.active
        requests = len(self.transport.requests)
        self.window.filters.extensions.setText("pdf")
        self.app.processEvents()
        QTest.qWait(160)
        self.app.processEvents()
        self.assertEqual(len(self.transport.requests), requests)
        self.assertEqual(self.window.search_state.active, active)
        # Incomplete set: no local fast path, the change stays a draft.
        self.window.stalled_offset = 0
        self.window.nas_filters.set_kind("files")
        self.assertEqual(self.window.search_button.text(), "Neu suchen" if self.window.search_bar.compact else "Suche aktualisieren")
        self.assertFalse(self.window.slow_query_notice.isVisible())
        self.assertEqual(len(self.transport.requests), requests)
        self.transport.responses = [page([hit("B.pdf", "/home/Drive/B.pdf")])]
        self.window.start_search()
        self.wait(lambda: not self.window.jobs)
        self.assertEqual(self.window.filters.values().extensions, "pdf")
        self.assertEqual(self.window.search_state.active.query.kind, "files")
        self.assertEqual(self.window.search_button.text(), "Suchen")
        self.assertFalse(self.window.slow_query_notice.isVisible())
        self.assertEqual(self.window.model.rowCount(), 1)

    def test_preview_details_layout_and_small_windows_keep_search_accessible(self):
        self.window.preview.set_information_mode('auto',save=False)
        for position in ("right", "bottom"):
            self.window.set_preview_position(position)
            self.app.processEvents()
            if position == "right":
                self.assertEqual(
                    self.window.preview.splitter.orientation(), Qt.Orientation.Horizontal
                )
            else:
                self.assertEqual(self.window.preview.tabs.tabText(1), "Informationen")
        for width, height in (
            (1280, 720),
            (1366, 768),
            (1440, 900),
            (1920, 1080),
            (640, 360),
        ):
            self.window.resize(width, height)
            self.app.processEvents()
            self.assertLessEqual(
                self.window.search_button.mapTo(
                    self.window, self.window.search_button.rect().bottomRight()
                ).x(),
                self.window.width(),
            )
            self.assertFalse(hasattr(self.window.search_bar,'expand_toggle'))
            self.assertTrue(self.window.search_input.isVisible())

    def test_facets_keep_widget_identity_selection_scroll_and_group_state(self):
        self.transport.responses = [page([hit("A.pdf", "/home/Drive/A.pdf")])]
        self.search()
        self.window.filter_button.setChecked(True)
        self.window.filters.extra.set_expanded(True)
        item = self.window.filters.extension_choices.checkboxes["pdf"]
        item.setChecked(True)
        self.window.filters.extensions.setFocus()
        focus = self.app.focusWidget()
        self.window.refresh_facets()
        self.app.processEvents()
        self.assertIs(item, self.window.filters.extension_choices.checkboxes["pdf"])
        self.assertTrue(item.isChecked())
        self.assertTrue(self.window.filters.extra.expanded)
        self.assertIs(self.app.focusWidget(), focus)

    def test_expansion_variants_do_not_start_additional_searches(self):
        # Teil M2/N2: ähnliche Begriffe stehen im Menü des Wortes und werden nur
        # angehakt als ODER in derselben Suche gesucht; keine Zusatzsuche je
        # Variante, und die Suche wird fertig (vorher blieb sie „läuft“).
        original = hit("Original.pdf", "/home/Drive/Original.pdf")
        expanded = hit("Nachweis.pdf", "/home/Drive/Nachweis.pdf")
        self.transport.responses = [page([original]), page([original, expanded])]
        self.window.expand_check.setChecked(True)
        self.search('"Erika" Impfung')
        self.window.search_flow_part.related.refresh_after_source_load()
        self.app.processEvents()
        self.assertEqual(len(self.transport.requests), 1)
        self.assertEqual(self.window.model.rowCount(), 1)
        self.assertEqual(self.window.model.rows[0][0].variant_index, 0)
        self.assertFalse(self.window.search_flow_part.search_running())

    def test_extension_condition_editor_has_real_multi_selection(self):
        from document_search.ui.condition_value import ConditionValue

        value = ConditionValue("extensions", "pdf")
        action = next(
            action
            for action in value.selection_menu.actions()
            if action.text() == "docx"
        )
        action.setChecked(True)
        self.assertEqual(set(value.text().split(", ")), {"docx", "pdf"})
        value.deleteLater()

    def test_settings_pages_and_new_preferences_survive_collect(self):
        from dataclasses import replace
        dialog = SettingsDialog(replace(self.config,expand_default=True,preview_default="right"), self.window)
        self.assertEqual(
            [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())],
            [
                "Verbindung",
                "Konten",
                "Speicherorte",
                "Suche",
                "Photos",
                "Dateien und Downloads",
                "Dokumentenverarbeitung",
                "Programme und Updates",
                "Diagnose und Entwicklung",
            ],
        )
        dialog.history_enabled.setChecked(False)
        self.assertFalse(hasattr(dialog,"expand_default"))
        dialog.synonym_groups = (("Beleg", "Belege"),)
        dialog.ocr_executable.setText("synthetic-tool")
        self.assertFalse(hasattr(dialog,"preview_default"))
        config = dialog.collect()
        self.assertFalse(config.history_enabled)
        self.assertTrue(config.expand_default)
        self.assertEqual(config.synonym_groups, (("Beleg", "Belege"),))
        self.assertEqual(config.preview_default, "right")
        self.assertEqual(config.ocr_executable, "synthetic-tool")
        dialog.close()

    def test_start_layout_fits_required_logical_laptop_sizes_and_scalings(self):
        from PySide6.QtCore import QRect
        from document_search.ui.demo import DemoService

        for width, height in ((1280, 720), (1366, 768), (1440, 900), (1920, 1080)):
            for scale in (1, 1.25, 1.5, 2):
                logical_width, logical_height = int(width / scale), int(height / scale)
                screen = type(
                    "Screen",
                    (),
                    {
                        "availableGeometry": lambda self: QRect(
                            0, 0, logical_width, logical_height
                        )
                    },
                )()
                with patch(
                    "document_search.ui.main_window.QApplication.primaryScreen",
                    return_value=screen,
                ):
                    path = (
                        Path(self.directory.name)
                        / f"layout-{width}-{scale}"
                        / "settings.json"
                    )
                    window = MainWindow(
                        Config(),
                        SettingsStore(path),
                        service=DemoService(Config()),
                        demo=True,
                    )
                    window.show()
                    self.app.processEvents()
                    try:
                        self.assertEqual(
                            window.preview_position,
                            MainWindow.initial_preview_layout(window.width(), window.height())[0],
                        )
                        self.assertEqual(
                            window.preview_button.isChecked(),
                            MainWindow.initial_preview_layout(window.width(), window.height())[1],
                        )
                        self.assertLessEqual(
                            window.width(),
                            logical_width,
                            (width, height, scale, window.size()),
                        )
                        self.assertLessEqual(
                            window.height(),
                            logical_height,
                            (width, height, scale, window.size()),
                        )
                        self.assertTrue(window.search_input.isVisible())
                        self.assertLessEqual(
                            window.search_button.mapTo(
                                window, window.search_button.rect().bottomRight()
                            ).x(),
                            window.width(),
                        )
                    finally:
                        self.close_window(window)

    def test_small_start_layout_also_fits_large_native_font_metrics(self):
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QFont
        from document_search.ui.demo import DemoService

        previous_font = QFont(self.app.font())
        screen = type(
            "Screen", (), {"availableGeometry": lambda self: QRect(0, 0, 640, 360)}
        )()
        try:
            # Geometry is expressed in logical pixels. Point sizes also depend
            # on the runner's native logical DPI; use explicit logical font
            # pixels so this checks the same enlarged metrics on both systems.
            large_font = QFont("Sans Serif")
            large_font.setPixelSize(19)
            self.app.setFont(large_font)
            for demo in (False, True):
                with patch(
                    "document_search.ui.main_window.QApplication.primaryScreen",
                    return_value=screen,
                ):
                    window = MainWindow(
                        Config(),
                        SettingsStore(
                            Path(self.directory.name) / str(demo) / "settings.json"
                        ),
                        service=DemoService(Config()) if demo else self.service,
                        demo=demo,
                    )
                    window.show()
                    self.app.processEvents()
                    try:
                        from PySide6.QtWidgets import QWidget

                        metrics = sorted(
                            (
                                (
                                    widget.minimumSizeHint().width(),
                                    type(widget).__name__,
                                    (widget.text()[:80] if callable(getattr(widget,"text",None)) else ""),
                                )
                                for widget in window.findChildren(QWidget)
                                if widget.isVisible()
                            ),
                            reverse=True,
                        )[:12]
                        detail = (
                            demo,
                            window.size(),
                            window.minimumSizeHint(),
                            window.font().pixelSize(),
                            metrics,
                        )
                        self.assertLessEqual(window.width(), 640, detail)
                        self.assertLessEqual(window.height(), 360, detail)
                        for widget in (
                            window.search_button,
                            window.saved_button,
                            window.refine_button,
                            window.batch.all_button,
                        ):
                            self.assertTrue(widget.isVisible())
                            self.assertLessEqual(
                                widget.mapTo(window, widget.rect().bottomRight()).x(),
                                window.width(),
                            )
                        # Controls use the kit's logical pixel font while the
                        # surrounding native font still exercises a large-font layout.
                        from document_search.ui.kit import tokens
                        self.assertEqual(window.search_input.font().pixelSize(),tokens.FONT_BODY)
                    finally:
                        self.close_window(window)
        finally:
            self.app.setFont(previous_font)

    def test_sorting_keeps_original_before_expansion_and_does_not_compare_cross_query_relevance(
        self,
    ):
        from dataclasses import replace
        from document_search.search.models import SearchHit, SearchPage
        from document_search.search.service import SearchResults

        first = SearchHit("Z Original", "/home/original", "", False, relevance=1)
        second = SearchHit(
            "A Erweitert",
            "/home/extra",
            "",
            False,
            relevance=100,
            variant_index=1,
            variant_text="Alternative",
        )
        self.window.model.append(
            SearchResults(
                SearchPage((first, second), 2, 0, 2), (None, None), "Begriff", "all"
            )
        )
        for column in (0, 5):
            for order in (Qt.SortOrder.AscendingOrder, Qt.SortOrder.DescendingOrder):
                self.window.proxy.sort(column, order)
                self.app.processEvents()
                self.assertEqual(
                    self.window.proxy.index(0, 0)
                    .data(Qt.ItemDataRole.UserRole)
                    .variant_index,
                    0,
                )

    def test_planned_expansions_keep_raw_total_and_finish(
        self,
    ):
        from dataclasses import replace

        self.window.config = replace(
            self.config, synonym_groups=(("Testwort", "Alternativwort"),)
        )
        self.window.expand_check.setChecked(True)
        self.transport.responses = [
            page([hit("Original.pdf", "/home/Drive/Original.pdf")]),
            page([hit("Extra.pdf", "/home/Drive/Extra.pdf")], 7),
        ]
        self.window._runtime.related.add('Testwort','Alternativwort')
        from document_search.search.expansion import SearchExpansionPlanner
        planner=SearchExpansionPlanner(store=self.window._runtime.related)
        self.window._runtime.expansion_planner=lambda **options:__import__('types').SimpleNamespace(plan=lambda query:planner.plan(query)[:2])
        self.search('"Erika" Testwort',mode='name')
        self.assertEqual(self.window.model.rowCount(), 1)
        self.assertEqual(len(self.transport.requests), 1)
        self.assertEqual(self.window.end_state, "observed")
        self.assertEqual(self.window.original_total, 1)
        self.assertFalse(self.window.search_flow_part.search_running())


class ApiDiagnosticsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_registration_and_password_storage_require_explicit_checked_options(self):
        config = Config.from_settings(
            {"dsm_url": "https://nas.example.invalid", "username": "tester"}
        )
        dialog = LoginDialog(config)
        self.assertFalse(dialog.trust.isChecked())
        self.assertFalse(dialog.remember.isChecked())
        dialog.remember.setChecked(True)
        self.assertFalse(dialog.trust.isChecked())
        from PySide6.QtWidgets import QMessageBox
        from document_search.ui.message_dialog import MessageBox as QMessageBox

        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.No
        ) as question:
            dialog.confirm_login()
            self.assertEqual(dialog.result(), 1)
            question.assert_not_called()
        dialog.trust.setChecked(False)
        self.assertTrue(dialog.remember.isChecked())
        dialog.close()

