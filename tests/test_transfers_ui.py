"""UI concurrency under blocked downloads, using actual search tasks and Qt events."""
from dataclasses import replace
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox

from document_search.drive.paths import Availability, ResolvedPath
from document_search.errors import UserCancelled
from document_search.search.models import SearchHit, SearchPage
from document_search.search.service import SearchResults
from document_search.transfer_progress import report
from tests import test_ui as fixture


class TransferUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = fixture.UiTests.setUp
    wait = fixture.UiTests.wait

    def tearDown(self):
        if hasattr(self, 'release'):
            self.release.set()
        self.window.transfers.cancel()
        self.wait(lambda: not self.window.transfers.busy)
        fixture.UiTests.tearDown(self)

    def hits(self, number):
        return tuple(SearchHit(f'Datei-{i}.bin',f'/Freigabe/Datei-{i}.bin','',False,
            'bin',4,'1',doc_id=f'synthetic-{i}') for i in range(number))

    def test_two_blocked_downloads_leave_search_events_views_and_local_pdf_available(self):
        w = self.window
        self.release = threading.Event()
        started = []
        def download(hit, event):
            started.append(hit.name)
            report('downloading', 0, hit.size)
            while not self.release.wait(.01):
                if event.is_set():
                    raise UserCancelled()
            path = Path(self.directory.name)/hit.name
            path.write_bytes(b'abcd')
            report('copying', 4, 4)
            return path
        searches = {}
        def search(*args, **kwargs):
            searches.setdefault(args[0],time.monotonic())
            return SearchResults(SearchPage((),0,0,kwargs.get('size',2)),(),args[0],args[1])
        with patch.object(w.files,'prepare',return_value=(None,4,True)), \
             patch.object(w.service,'download_to_folder',side_effect=download), \
             patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes) as confirm, \
             patch.object(w.service,'search',side_effect=search):
            w.transfers.request(self.hits(5))
            self.wait(lambda: len(started) == 2)
            confirm.assert_not_called()
            self.assertEqual(len(w.transfers.manager.snapshots()), 5)
            # A real event-driven search worker must run before either transfer ends.
            for index in range(3):
                heartbeat = []
                begin = time.monotonic()
                QTimer.singleShot(0, lambda: heartbeat.append(time.monotonic()))
                w.search_input.setText(f'synthetisch-{index}')
                # Enter explicitly starts a replacement; the running button cancels.
                QTest.keyClick(w.search_input,Qt.Key.Key_Return)
                self.wait(lambda: f'synthetisch-{index}' in searches and bool(heartbeat), timeout=1)
                self.assertLess(heartbeat[0] - begin, .250)
                self.assertLess(searches[f'synthetisch-{index}'] - begin, .250)
                w.set_result_view('tiles_medium' if index%2 else 'compact',save=False)
                w.table.verticalScrollBar().setValue(0)
                self.assertEqual(len(started), 2)
            # Real PDF parsing/rendering stays in the normal document worker pool.
            from tests.test_pdf_viewer import pages_pdf
            from document_search.preview.reader import read_preview
            pdf = Path(self.directory.name)/'Lokal.pdf'
            pdf.write_bytes(pages_pdf(['Synthetischer Inhalt']))
            local_done = threading.Event()
            w.start_document_task('preview',self.hits(1)[0],lambda event:(read_preview(str(pdf),event),local_done.set())[0])
            self.wait(local_done.is_set, timeout=1)
            w.transfers.show()
            self.assertEqual(w.transfers.table.rowCount(), 5)
            self.assertEqual(w.transfers.progress.maximum(), 0)
            self.release.set()
            self.wait(lambda: not w.transfers.busy)
            self.assertTrue(all(row.state == 'completed' for row in w.transfers.manager.snapshots()))
            confirm.assert_not_called()
            w.transfers.refresh()
            self.assertEqual(w.transfers.progress.value(), 100)
            self.assertTrue(w.files.show_folder.isVisible())

    def test_completed_download_updates_storage_symbol_without_double_click(self):
        from document_search.storage_status import storage_status

        w = self.window
        hit = self.hits(1)[0]
        w.model.append_rows([(hit, None)])
        self.assertEqual(storage_status(w.model.rows[0][1], hit).icon, "online_cloud")
        destination = Path(self.directory.name) / hit.name
        destination.write_bytes(b"abcd")
        validated_cache = ResolvedPath(str(destination), True, Availability.CACHED)

        with (
            patch.object(w.files, "prepare", return_value=(None, 4, True)),
            patch.object(w.files, "confirm", return_value=True),
            patch.object(w.service, "download_to_folder", return_value=destination),
            patch.object(w.service, "route", return_value=validated_cache) as route,
            patch.object(w.files, "perform") as opened,
        ):
            w.transfers.request((hit,))
            self.wait(
                lambda: not w.transfers.busy and
                w.model.rows[0][1] == validated_cache,
                timeout=8,
            )
            self.wait(lambda: not w.jobs)
            opened.assert_not_called()
            route.assert_called()
        self.assertEqual(w.transfers.manager.snapshots()[0].state, "completed")
        self.assertEqual(storage_status(w.model.rows[0][1], hit).icon, "app_cache")

    def test_failed_download_does_not_change_storage_symbol(self):
        from document_search.errors import ConfigurationError

        w = self.window
        hit = self.hits(1)[0]
        w.model.append_rows([(hit, None)])
        with (
            patch.object(w.files, "prepare", return_value=(None, 4, True)),
            patch.object(w.files, "confirm", return_value=True),
            patch.object(w.service, "download_to_folder",
                         side_effect=ConfigurationError("Synthetischer Fehler")),
            patch.object(w.service, "route") as route,
        ):
            w.transfers.request((hit,))
            self.wait(lambda: not w.transfers.busy)
            w.transfers.refresh()
            route.assert_not_called()
        self.assertIsNone(w.model.rows[0][1])
        self.assertEqual(w.transfers.manager.snapshots()[0].state, "failed")

    def test_completed_download_can_be_revealed_and_disappears_on_close(self):
        w = self.window
        hit = self.hits(1)[0]
        saved = Path(self.directory.name) / hit.name
        saved.write_bytes(b'abcd')
        with (patch.object(w.files, 'prepare', return_value=(None, 4, True)),
              patch.object(w.service, 'download_to_folder', return_value=saved),
              patch.object(w.transfers, 'refresh_download_route')):
            w.transfers.request((hit,))
            self.wait(lambda: not w.transfers.busy and bool(w.transfers.manager.snapshots()))
            w.transfers.show()
        table = w.transfers.table
        self.assertEqual(table.columnCount(), 4)
        self.assertEqual(table.item(0, 3).text(), 'Im Ordner zeigen')
        self.assertTrue(w.transfers.cancel_all.isHidden())
        with patch('document_search.ui.transfers.external.reveal') as reveal:
            w.transfers.action_delegate.triggered.emit(table.model().index(0, 3))
            self.assertEqual(reveal.call_args.args[0], (str(saved),))
        w.transfers.dialog.close()
        self.assertTrue(w.layout_settings.contains('windows/Downloads/geometry'))
        w.transfers.show()
        self.assertEqual(table.rowCount(), 0)
        self.assertTrue(saved.is_file())

    def test_failure_survives_dialog_close_and_row_action_retries(self):
        from document_search.errors import ConfigurationError
        w = self.window
        hit = self.hits(1)[0]
        saved = Path(self.directory.name) / hit.name
        saved.write_bytes(b'data')
        with (patch.object(w.files, 'prepare', return_value=(None, 4, True)),
              patch.object(w.service, 'download_to_folder',
                           side_effect=[ConfigurationError('Synthetischer Fehler'), saved]) as transfer):
            w.transfers.request((hit,))
            self.wait(lambda: not w.transfers.busy and bool(w.transfers.manager.snapshots()))
            w.transfers.show()
            w.transfers.dialog.close()
            w.transfers.show()
            table = w.transfers.table
            self.assertEqual(table.item(0, 3).text(), 'Erneut')
            self.assertTrue(w.transfers.summary_banner.isVisible())
            w.transfers.action_delegate.triggered.emit(table.model().index(0, 3))
            self.wait(lambda: not w.transfers.busy)
            w.transfers.refresh()
            self.assertEqual(transfer.call_count, 2)
            self.assertEqual(table.item(0, 3).text(), 'Im Ordner zeigen')
            self.assertTrue(w.transfers.summary_banner.isHidden())

    def test_failed_manual_transfer_remains_visible_without_success_claim(self):
        from document_search.errors import ConfigurationError
        w=self.window
        with patch.object(w.files,'prepare',return_value=(None,4,True)), \
             patch.object(w.files,'confirm',return_value=True), \
             patch.object(w.service,'download_to_folder',side_effect=ConfigurationError('Synthetischer Downloadfehler')):
            w.transfers.request(self.hits(1))
            self.wait(lambda:not w.transfers.busy and len(w.transfers.manager.snapshots())==1)
        rows=w.transfers.manager.snapshots()
        self.assertEqual(rows[0].state,'failed')
        self.assertFalse(rows[0].result)
        self.assertIn('Synthetischer Downloadfehler',rows[0].error)
        w.transfers.show()
        self.assertEqual(w.transfers.table.rowCount(),1)
        self.assertIn('Fehlgeschlagen',w.transfers.table.item(0,2).text())
        self.assertIsNone(w.files.last_download)
        self.assertFalse(w.files.show_folder.isVisible())

    def test_decline_and_metadata_only_selection_never_download(self):
        w = self.window
        hits = self.hits(3)
        w.preview_button.setChecked(False)
        with patch.object(w.service,'download_to_folder') as original:
            w.model.append_rows([(hit,None) for hit in hits])
            w.table.setCurrentIndex(w.proxy.index(0,0))
            w.set_result_view('tiles_medium',save=False)
            self.app.processEvents()
            original.assert_not_called()
            with patch.object(w.files,'prepare',return_value=(None,4,True)), \
                 patch.object(w.service,'download_to_folder',side_effect=__import__('document_search.errors',fromlist=['UserCancelled']).UserCancelled()) as requested:
                w.transfers.request(hits)
                self.wait(lambda: not w.transfers.busy)
            original.assert_not_called()
            self.assertTrue(all(item.state!='completed' for item in w.transfers.manager.snapshots()))

    def test_close_cancels_download_and_waits_for_owned_workers(self):
        w = self.window
        started = threading.Event()
        def download(hit,event):
            started.set()
            event.wait(3)
            raise UserCancelled()
        with patch.object(w.files,'prepare',return_value=(None,4,True)), \
             patch.object(w.service,'download_to_folder',side_effect=download):
            w.transfers.request(self.hits(1))
            self.wait(started.is_set)
            w.close()
            self.wait(lambda:not w.transfers.busy)
            self.app.processEvents()
        self.assertTrue(w.closing)
        self.assertEqual(w.transfers.manager.snapshots()[0].state,'cancelled')

    def test_logout_stops_the_independent_queue(self):
        w = self.window
        started = threading.Event()
        def download(hit, event):
            started.set()
            event.wait(3)
            raise UserCancelled()
        with patch.object(w.files, 'prepare', return_value=(None, 4, True)), \
             patch.object(w.service, 'download_to_folder', side_effect=download):
            w.transfers.request(self.hits(1))
            self.wait(started.is_set)
            w.start('logout', lambda event: None)
            self.wait(lambda: not w.transfers.busy and not w.jobs)
        self.assertEqual(w.transfers.manager.snapshots()[0].state, 'cancelled')
