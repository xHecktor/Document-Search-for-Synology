import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import threading
import unittest
from dataclasses import replace
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from document_search.drive.api import DriveResult, to_hit
from document_search.search.models import SearchHit
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.ui.results_model import ResultsModel, ResultsProxy, SECTION_ROLE, LABEL_COLORS_ROLE
from tests import test_ui as fixture
from tests.test_drive_api import item
from tests.test_client import page, hit


class DriveUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
    setUp = fixture.UiTests.setUp
    tearDown = fixture.UiTests.tearDown
    wait = fixture.UiTests.wait

    def test_where_default_legacy_folder_and_global_setting(self):
        self.assertTrue(self.config.include_drive_shared)
        self.assertIsNone(self.window.findChild(__import__("PySide6.QtWidgets", fromlist=["QToolButton"]).QToolButton, "whereChip"))
        query = NasQuery(text="Beispiel")
        legacy = query.to_dict()
        legacy.pop("where")
        legacy.pop("labels")
        self.window.load_saved_search(dict(schema=2, nas_query=legacy, result_filters=ResultFilters(share_prefix="/home/Drive").to_dict()))
        self.assertEqual(self.window.prepared_query().where, "folder")
        self.assertEqual(self.window.filters.values().share_prefix, "/home/Drive")

    def test_sections_sort_collapse_and_local_filters(self):
        w = self.window
        w.model.append_rows([(SearchHit("Z.pdf", "/home/Z.pdf", "/volume/home/Z.pdf", False, extension="pdf"), None), (to_hit(item(1)), None)])
        w.proxy.set_sections(True, dict(universal="1 Treffer", drive="1 geladen · vollständig"))
        self.assertEqual(w.proxy.rowCount(), 4)
        w.table.setCurrentIndex(w.proxy.index(1, 0))
        selected, _ = w.selected()
        w.proxy.set_sections(True, dict(universal="1 Treffer", drive="Status geändert"))
        self.assertEqual(w.selected()[0], selected)
        self.assertEqual(w.proxy.index(0, 0).data(SECTION_ROLE), "universal")
        self.assertFalse(w.proxy.mapToSource(w.proxy.index(0, 0)).isValid())
        w.proxy.toggle_section(w.proxy.index(2, 0))
        self.assertEqual(w.proxy.rowCount(), 3)
        self.assertEqual(w.proxy.visible_hits, 2)
        w.proxy.sort(0)
        self.assertEqual(w.proxy.rowCount(), 3)
        self.assertEqual(w.proxy.index(0, 0).data(SECTION_ROLE), "universal")
        self.assertEqual(w.proxy.index(2, 0).data(SECTION_ROLE), "drive")
        w.proxy.set_sections(False)
        self.assertEqual(w.proxy.rowCount(), 2)
        self.assertEqual(w.proxy.index(0, 0).data(Qt.ItemDataRole.UserRole).source, "drive")
        w.proxy.set_sections(True)
        w.proxy.sort(5)
        self.assertEqual(w.proxy.rowCount(), 3)
        w.proxy.toggle_section(w.proxy.index(2, 0))
        self.assertEqual(w.proxy.rowCount(), 4)
        w.proxy.set_filters(ResultFilters(extensions="pdf"))
        self.assertEqual(w.proxy.visible_hits, 2)

    def test_drive_header_updates_only_for_changed_title_or_status(self):
        proxy = self.window.proxy
        proxy.set_sections(True, {'drive': 'Lädt'})
        changes = []
        proxy.dataChanged.connect(lambda first, last, roles: changes.append(first.data(SECTION_ROLE)))

        proxy.set_sections(True, {'drive': 'Lädt'}, titles={'drive': 'Für mich freigegeben'})
        self.assertEqual(changes, [])
        proxy.set_sections(True, {'drive': 'Lädt'}, titles={'drive': 'Synology Drive'})
        proxy.set_sections(True, {'drive': 'Fertig'})
        proxy.set_sections(True, {'drive': 'Fertig'})
        self.assertEqual(changes, ['drive', 'drive'])

    def test_drive_header_repaints_without_resorting_the_hits(self):
        from document_search.ui.kit import Table
        from document_search.ui.result_delegate import SnippetDelegate
        from document_search.ui.results_filter_proxy import SORT_ROLE

        painted = []

        class RecordingDelegate(SnippetDelegate):
            def paint_group(self, painter, option, index):
                if index.data(SECTION_ROLE) == 'drive':
                    painted.append(index.data())
                super().paint_group(painter, option, index)

        table = Table(fill=0)
        self.addCleanup(table.close)
        source = ResultsModel(table)
        proxy = ResultsProxy(table)
        proxy.setSourceModel(source)
        proxy.setSortRole(SORT_ROLE)
        table.setModel(proxy)
        source.append_rows([(to_hit(item(number)), None) for number in (2, 1)])
        proxy.set_sections(True, {'drive': 'Lädt'})
        proxy.sort(0)
        table.setItemDelegateForColumn(0, RecordingDelegate(False, table))
        table.show()
        self.wait(lambda: 'Für mich freigegeben    Lädt' in painted)

        initial_entries = list(proxy.entries)
        roles = []
        layouts = []
        proxy.dataChanged.connect(lambda first, last, changed: roles.append(set(changed)))
        proxy.inner.layoutChanged.connect(lambda: layouts.append('inner'))
        proxy.layoutChanged.connect(lambda: layouts.append('outer'))
        proxy.modelReset.connect(lambda: layouts.append('reset'))
        proxy.set_sections(True, {'drive': 'Fertig'}, titles={'drive': 'Synology Drive'})
        self.wait(lambda: 'Synology Drive    Fertig' in painted)
        self.assertEqual(roles, [{Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.DecorationRole,
                                 Qt.ItemDataRole.ForegroundRole, Qt.ItemDataRole.BackgroundRole}])
        self.assertEqual(layouts, [])
        self.assertEqual(proxy.entries, initial_entries)

    def test_universal_arrives_before_slow_drive_and_drive_error_is_isolated(self):
        w = self.window
        released = threading.Event()
        entered = threading.Event()
        def drive(query, cancelled, **kwargs):
            entered.set()
            while not released.wait(.01):
                if cancelled.is_set():
                    return True, DriveResult((), False, "abgebrochen"), ()
            return True, DriveResult((to_hit(item(1)),), False, "Zeitüberschreitung"), ()
        self.transport.responses = [page([hit()])]
        with patch.object(self.service, "drive_search", side_effect=drive):
            w.search_input.setText("Beispiel")
            w.start_search()
            self.wait(lambda: entered.is_set() and any(h.source == "universal" for h, p in w.model.rows))
            self.assertTrue(w.drive.running)
            self.assertEqual(len(w.model.rows), 1)
            released.set()
            self.wait(lambda: not w.jobs and not w.prefetch_pending)
        self.assertEqual(len(w.model.rows), 2)
        self.assertIn("unvollständig", w.drive.status)
        self.assertEqual(w.native_counts, None)
        self.assertEqual(w.end_state, "observed")

    def test_label_search_empty_word_skips_universal_and_preserves_ids(self):
        w = self.window
        query = NasQuery(labels=("synthetic-label",))
        w.nas_filters.restore(query)
        self.assertTrue(w.search_button.isEnabled())
        with patch.object(self.service, "drive_search", return_value=(True, DriveResult((to_hit(item(1)),)), ())) as search:
            w.start_search()
            self.wait(lambda: not w.jobs)
        search.assert_called_once()
        self.assertFalse(self.transport.requests)
        self.assertTrue(w.proxy.sections)
        self.assertIn("Synology Drive", w.proxy.index(0, 0).data())
        self.assertIn("Drive: 1 geladen", w.result_status.summary.text())
        self.assertIn("Synology Drive", w.result_status.extra)
        self.assertNotIn("Für mich freigegeben:", w.result_status.summary.text())
        self.assertEqual(w.prepared_query().labels, ("synthetic-label",))
        self.assertIn("nur in Synology Drive", w.search_bar.sentence)

    def test_selecting_unmapped_drive_above_limit_offers_manual_preview(self):
        w = self.window
        self.service.config = w.config = replace(w.config, preview_online_external_mb=1)
        drive_hit = to_hit(dict(item(1), size=2_000_000))
        w.model.append_rows([(drive_hit, None)])
        w.preview_button.setChecked(True)
        w.table.setCurrentIndex(w.proxy.index(0, 0))
        with patch.object(self.service, "remote_file") as download:
            w.start_preview()
            self.assertIn("Vorschau laden", w.preview.full_preview_button.text())
            download.assert_not_called()
            self.wait(lambda: w.preview_id is None)
            download.assert_not_called()
            self.assertIn("Vorschau laden", w.preview.message.text())
        menu = w.result_context_menu(drive_hit, None)
        action = next(a for root in menu.actions() if root.menu() for a in root.menu().actions() if a.text() == "Windows-Pfad")
        self.assertFalse(action.isEnabled())
        self.assertTrue(action.toolTip())

    def test_drive_rows_never_consume_universal_load_step(self):
        # Abnahme L, Punkt 1: Drive liegt außerhalb der Ladeschritte.
        w = self.window
        w.config = replace(w.config, load_step=2)
        self.transport.responses = [page([hit("A.pdf", "/home/Drive/A.pdf")], total=2), page([hit("B.pdf", "/home/Drive/B.pdf")], total=2)]
        def drive(query, cancelled, **kwargs):
            rows = tuple(to_hit(item(i)) for i in range(100))
            kwargs["progress"](rows)
            return True, DriveResult(rows), ()
        with patch.object(self.service, "drive_search", side_effect=drive):
            w.search_input.setText("Beispiel")
            w.start_search()
            self.wait(lambda: not w.jobs and not w.prefetch_pending)
        self.assertEqual(w.universal_count(), 2)
        self.assertEqual(len(w.model.rows), 102)
        self.assertTrue(w._search_progress.step_done)
        self.assertEqual(w.drive.status, "vollständig")

    def test_failed_download_preview_can_be_requested_again(self):
        w = self.window
        w.preview_id = 123
        w.preview.set_online(True, busy=True)
        w.drive.action_failed(123, "drive_preview", "Drive antwortet mit HTTP 400.", False)
        self.assertIsNone(w.preview_id)
        self.assertTrue(w.preview.full_preview_button.isEnabled())

    def test_final_drive_path_resolution_runs_outside_gui_thread(self):
        w = self.window
        main_thread = threading.get_ident()
        threads = []
        original = self.service.drive_rows
        def resolve(hits):
            threads.append(threading.get_ident())
            return original(hits)
        self.transport.responses = [page([hit()])]
        with patch.object(self.service, "drive_rows", side_effect=resolve), patch.object(self.service, "drive_search", return_value=(True, DriveResult((to_hit(item(1)),)), ())):
            w.search_input.setText("Beispiel")
            w.start_search()
            self.wait(lambda: not w.jobs and not w.prefetch_pending)
        self.assertTrue(threads)
        self.assertTrue(all(thread != main_thread for thread in threads))

    def test_section_headers_have_no_vertical_number_and_hits_are_consecutive(self):
        w = self.window
        w.model.append_rows([(SearchHit("Z.pdf", "/home/Z.pdf", "/home/Z.pdf", False), None),
                             (to_hit(item(1)), None)])
        w.proxy.set_sections(True, dict(universal="1 Treffer", drive="1 Treffer"))
        def numbers():
            return [w.proxy.headerData(row, Qt.Orientation.Vertical) for row in range(w.proxy.rowCount())]
        self.assertEqual(numbers(), ["", 1, "", 2])
        w.proxy.toggle_section(w.proxy.index(0, 0))
        self.assertEqual(numbers(), ["", "", 1])
        w.proxy.sort(0)
        self.assertEqual(numbers(), ["", "", 1])
        w.proxy.set_sections(False)
        self.assertEqual(numbers(), [1, 2])
        self.assertEqual(w.proxy.headerData(0, Qt.Orientation.Horizontal), "Dateiname")

    def test_label_dots_are_after_filename_in_both_result_views(self):
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtWidgets import QStyleOptionViewItem
        from document_search.ui.result_delegate import SnippetDelegate
        w = self.window
        w.model.labels = {"red": dict(name="Beispiel", color="#ff0000")}
        w.model.append_rows([(to_hit(dict(item(1, labels=["red"]), name="Kurz.pdf")), None)])
        index = w.proxy.index(0, 0)
        self.assertEqual(index.data(LABEL_COLORS_ROLE), ("#ff0000",))
        self.assertIsNone(w.proxy.index(0, 1).data(Qt.ItemDataRole.DecorationRole))
        self.assertIsNone(w.proxy.index(0, 1).data(LABEL_COLORS_ROLE))
        for expanded in (False, True):
            with self.subTest(expanded=expanded):
                image = QImage(400, 80, QImage.Format.Format_ARGB32)
                image.fill(Qt.GlobalColor.white)
                painter = QPainter(image)
                option = QStyleOptionViewItem()
                option.widget = w.table
                option.rect = QRect(0, 0, 400, 68 if expanded else 28)
                option.font = w.table.font()
                SnippetDelegate(expanded, w.table).paint(painter, option, index)
                painter.end()
                # The approved PDF icon is red too. Compare the same row without
                # labels so only the painted label dot contributes to this check.
                labels=w.model.labels;w.model.labels={}
                reference=QImage(image.size(),image.format());reference.fill(Qt.GlobalColor.white)
                painter=QPainter(reference);SnippetDelegate(expanded,w.table).paint(painter,option,index);painter.end();w.model.labels=labels
                red_x = [x for y in range(image.height()) for x in range(image.width())
                         if image.pixelColor(x,y)!=reference.pixelColor(x,y)
                         and image.pixelColor(x, y).red() > 200
                         and image.pixelColor(x, y).green() < 80
                         and image.pixelColor(x, y).blue() < 80]
                self.assertTrue(red_x, "Kennzeichnung muss tatsächlich gezeichnet werden")
                self.assertGreater(min(red_x), option.fontMetrics.horizontalAdvance("Kurz.pdf"))
