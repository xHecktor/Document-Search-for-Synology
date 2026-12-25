"""NAS check: orchestration of existing checks and per-NAS operator status."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
from pathlib import Path
import tempfile
import threading
import unittest

from document_search.api_diagnostics.nas_check import GREY, run_check, store_result
from document_search.config.settings import Config
from document_search.search import operator_status
from tests.test_filter_validation import FilterBackend, make_service


class NasCheckTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(operator_status.activate, None)
        self.path = Path(self.folder.name) / "operator-status.json"

    def test_check_runs_every_area_and_updates_open_combinations(self):
        # The published state has no open combination left; use the reconstructed one.
        operator_status.activate(dict(table=dict(operator_status.RECONSTRUCTED_2026_10_16)))
        backend = FilterBackend()
        report, lights, table = run_check(
            make_service(backend), threading.Event(), keyword="private-query", requests=400
        )
        self.assertEqual(set(lights), {"connection", "count", "pagination", "filters"})
        self.assertNotEqual(lights["filters"], GREY)
        rows = [r for r in report["filter_validation"]["rows"] if r["selected"]]
        self.assertEqual(
            {(r["field"], r["operator"]) for r in rows},
            set(operator_status.open_combinations()),
        )
        self.assertIn("or_group_validation", report)
        confirmed = [k for k, v in table.items() if v == operator_status.CONFIRMED]
        self.assertGreater(len(confirmed), 69)
        self.assertLess(report["nas_check"]["open_after"], report["nas_check"]["open_before"])

    def test_status_is_stored_per_nas_without_private_values_and_marked_stale(self):
        table = dict(operator_status.STATUS)
        table[("SYNOMDAperture", "exact")] = operator_status.CONFIRMED
        report = dict(dsm_version="7.3-90080", package_version="1.9.0-0900")
        entry = store_result(self.path, "https://nas.example.invalid:5001", report, table)
        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn("nas.example.invalid", raw)
        self.assertFalse(entry["stale"])
        self.assertEqual(entry["table"][("SYNOMDAperture", "exact")], operator_status.CONFIRMED)
        operator_status.activate(entry)
        self.assertEqual(operator_status.status("SYNOMDAperture", "exact"), operator_status.CONFIRMED)
        self.assertIn("Check status of this NAS", operator_status.active_note())
        key = operator_status.nas_key("https://NAS.example.invalid:5001/")
        stale = operator_status.load_local(self.path, key, "1.9.1-0100")
        self.assertTrue(stale["stale"])
        operator_status.activate(stale)
        self.assertIn("outdated", operator_status.active_note())
        # A stale result never overrides the published state.
        self.assertEqual(
            operator_status.status("SYNOMDAperture", "exact"),
            operator_status.STATUS[("SYNOMDAperture", "exact")],
        )
        self.assertIsNone(operator_status.load_local(self.path, "other", None))
        self.path.write_text("{broken", encoding="utf-8")
        self.assertIsNone(operator_status.load_local(self.path, key))

    def test_status_file_of_0_46_1_with_german_values_is_still_read(self):
        # An invented file as 0.46.1 and older wrote it: status values were German words.
        key = operator_status.nas_key("https://nas.example.invalid:5001")
        self.path.write_text(json.dumps({key: dict(
            date="2026-01-02", dsm_version="7.3-90080", package_version="1.9.0-0900",
            status={"SYNOMDAperture|exact": "bestätigt", "SYNOMDAlbum|contains": "verdächtig",
                    "SYNOMDTitle|contains": "widerlegt", "SYNOMDTitle|synology": "offen"},
        )}), encoding="utf-8")
        entry = operator_status.load_local(self.path, key, "1.9.0-0900")
        self.assertEqual(entry["table"][("SYNOMDAperture", "exact")], operator_status.CONFIRMED)
        self.assertEqual(entry["table"][("SYNOMDAlbum", "contains")], operator_status.SUSPICIOUS)
        self.assertEqual(entry["table"][("SYNOMDTitle", "contains")], operator_status.REFUTED)
        self.assertEqual(entry["table"][("SYNOMDTitle", "synology")], operator_status.OPEN)
        # Saving again writes the ids, never the German words.
        operator_status.save_local(self.path, key, entry["table"], date="2026-01-03",
                                   dsm_version="7.3-90080", package_version="1.9.0-0900")
        stored = json.loads(self.path.read_text(encoding="utf-8"))[key]["status"]
        self.assertEqual(stored["SYNOMDAperture|exact"], "confirmed")
        self.assertTrue(set(stored.values()) <= set(operator_status.STATUSES))

    def test_status_file_of_0_47_0_with_unknown_versions(self):
        # 0.47.0 stored English states, but "unbekannt" for a version the NAS did not report.
        key = operator_status.nas_key("https://nas.example.invalid:5001")
        self.path.write_text(json.dumps({key: dict(
            date="2026-01-02", dsm_version="unbekannt", package_version="unbekannt",
            status={"SYNOMDAperture|exact": "confirmed", "SYNOMDTitle|contains": "refuted"},
        )}, ensure_ascii=False, indent=1), encoding="utf-8")
        entry = operator_status.load_local(self.path, key, "unbekannt")
        self.assertEqual((entry["dsm_version"], entry["package_version"], entry["stale"]), ("unknown", "unknown", False))
        self.assertEqual(entry["table"][("SYNOMDTitle", "contains")], operator_status.REFUTED)
        operator_status.save_local(self.path, key, entry["table"], date=entry["date"],
                                   dsm_version=entry["dsm_version"], package_version=entry["package_version"])
        self.assertEqual(operator_status.load_local(self.path, key, "unknown"), entry | {
            "status": operator_status.load_local(self.path, key)["status"]})
        self.assertNotIn("unbekannt", self.path.read_text(encoding="utf-8"))

    def test_cancelled_check_reports_grey_areas(self):
        cancelled = threading.Event()
        cancelled.set()
        report, lights, table = run_check(
            make_service(FilterBackend()), cancelled, keyword="private-query"
        )
        self.assertEqual(set(lights.values()), {GREY})
        self.assertEqual(table, operator_status.STATUS)


class NasCheckDialogTests(unittest.TestCase):
    def test_active_session_measurement_blocks_competing_nas_check(self):
        from document_search.ui.nas_check_dialog import NasCheckDialog
        from PySide6.QtWidgets import QApplication
        from tests.test_filter_validation import make_service,CategoryBackend
        self.app=QApplication.instance() or QApplication([])
        service=make_service(CategoryBackend())
        service.sessions().trial_active=True
        with tempfile.TemporaryDirectory() as folder:
            dialog=NasCheckDialog(service,Path(folder)/"settings.json",service.config,keyword="synthetic")
            try:
                dialog.start()
                self.assertIsNone(dialog.job)
                self.assertIn("session measurement",dialog.note.text())
                self.assertEqual(service.client(service.vault().session()).transport.requests,[])
            finally:
                service.sessions().trial_active=False
                dialog.close();dialog.deleteLater();self.app.processEvents()

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_single_section_and_no_start_without_keyword(self):
        from document_search.ui.nas_check_dialog import NasCheckDialog

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = Path(folder.name) / "settings.json"
        service = make_service(FilterBackend())
        plain = NasCheckDialog(service, settings, Config(), keyword="Urlaub")
        from PySide6.QtWidgets import QTabWidget
        self.assertFalse(plain.findChildren(QTabWidget))
        self.assertTrue(plain.progress.isHidden())
        self.assertIsNot(plain.result_banner.parentWidget(),plain)
        plain.close()
        empty = NasCheckDialog(service, settings, Config())
        empty.start()
        self.assertIsNone(empty.job)
        self.assertIn("search word", empty.note.text())
        empty.close()


if __name__ == "__main__":
    unittest.main()
