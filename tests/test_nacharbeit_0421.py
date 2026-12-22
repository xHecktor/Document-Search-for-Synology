"""Synthetic maintenance checks for the settings, OCR, startup and results."""

from dataclasses import replace
from pathlib import Path
from time import monotonic
import unittest
from unittest.mock import patch

from PySide6.QtTest import QTest

from document_search.drive.paths import PathMapping
from document_search.drive.share_probe import ShareProbe
from document_search.ui.kit import STATE_ROLE
from document_search.ui.settings_pages import PAGE_KEYS
from tests import test_baukasten_testlauf as scenario
from tests.waiting import wait_for


class MaintenanceTests(unittest.TestCase):
    setUpClass = classmethod(scenario.InspectionTests.setUpClass.__func__)
    setUp = scenario.InspectionTests.setUp
    _fixture_teardown = scenario.InspectionTests._fixture_teardown
    tearDown = scenario.InspectionTests.tearDown
    run_steps = scenario.InspectionTests.run_steps

    def test_settings_geometry_for_every_page(self):
        for page in PAGE_KEYS:
            with self.subTest(page=page):
                code, report = self.run_steps([dict(aktion='einstellungen_hoehe', seite=page)])
                self.assertEqual(code, 0, report['schritte'][0].get('fehler'))
                values = report['schritte'][0]['messwerte']
                self.assertTrue(values['abschnitte'])
                self.assertLessEqual(values['scrollbarer_leerraum_unten'], 40)
                if page == 'processing':
                    rows = [row for form in values['formulare'] for row in form['zeilen']]
                    schedule = next(row for row in rows if row['name'] == 'Schedule')
                    self.assertGreaterEqual(max(cell['breite'] for cell in schedule['elemente']), 160)
                    self.assertLess(schedule['hoehe'], 120)

    def test_storage_geometry_waits_for_deferred_layout(self):
        from document_search import testlauf_0421

        measure = testlauf_0421.settings_height
        samples = []

        def measure_layout(host):
            geometry = measure(host)
            if not samples:
                geometry['scrollbarer_leerraum_unten'] = 74
            samples.append(geometry)
            return geometry

        with patch.object(testlauf_0421, 'settings_height', side_effect=measure_layout):
            code, report = self.run_steps([dict(aktion='einstellungen_hoehe', seite='storage')])
        self.assertEqual(code, 0, report['schritte'][0].get('fehler'))
        self.assertGreaterEqual(len(samples), 3)
        self.assertEqual(samples[-2], samples[-1])

    def test_reopening_storage_reuses_inventory_and_same_target_probe(self):
        from threading import Event
        from traceback import extract_stack

        window = self.window
        storage = window.storage
        mappings = tuple(PathMapping('/' + name, r'C:\Synthetisch') for name in ('Alpha', 'Beta'))
        config = replace(window.config, local_mappings=mappings)
        window.service.config = window.config = config

        def loaded(dialog):
            wait_for(lambda: storage.pending is None and not storage.mapping_jobs
                     and storage.windows_pending is None and not dialog._page_pending
                     and dialog.inventory_snapshot is not None
                     and dialog.inventory_snapshot is storage.inventory.snapshot,
                     state=lambda: (f'inventory={storage.pending}, probes={len(storage.mapping_jobs)}, '
                                    f'windows={storage.windows_pending}, pages={dialog._page_pending}'))

        def open_storage():
            dialog = window.prepare_settings('storage')
            dialog.show()
            wait_for(lambda: not dialog._frame_pending and not dialog._storage_check_pending)
            return dialog

        def close(dialog):
            dialog.reject()
            window.finish_settings(dialog, dialog.result())

        entered, release = Event(), Event()

        def inventory(_):
            entered.set()
            release.wait(10)
            return [{'path': '/Alpha'}]

        with patch.object(window.service, 'locations', side_effect=inventory) as locations, \
                patch.object(window.service, 'indexed_folders', return_value=[]), \
                patch('document_search.ui.storage_controller.probe_share', return_value=ShareProbe('ready')) as probe:
            try:
                dialog = open_storage()
                wait_for(entered.is_set)
                pending = storage.pending
                self.assertIsNotNone(pending)
                close(dialog)
                dialog = open_storage()
                self.assertEqual(storage.pending, pending)
            finally:
                release.set()
            loaded(dialog)
            snapshot = dialog.inventory_snapshot
            self.assertEqual(locations.call_count, 1)
            self.assertEqual(probe.call_count, 1)
            close(dialog)
            dialog = open_storage()
            loaded(dialog)
            self.assertIs(dialog.inventory_snapshot, snapshot)
            self.assertEqual(locations.call_count, 1)
            self.assertEqual(probe.call_count, 1)
            for row in range(2):
                self.assertEqual(dialog.mapping_status(row), 'probe')
                self.assertEqual(dialog.mappings.item(row, 3).data(STATE_ROLE), 'ready')
            collect_values = dialog.collect_values
            calls = []

            def collect():
                calls.append([f'{Path(frame.filename).name}:{frame.lineno} {frame.name}'
                              for frame in extract_stack(limit=8)[:-1]])
                return collect_values()

            with patch.object(dialog, 'collect_values', side_effect=collect):
                self.assertNotIn('connection', dialog._built_pages)
                window.connection.presentation_changed.emit()
                self.assertNotIn('connection', dialog._built_pages)
                dialog.mapping_suggestions_requested.emit()
                loaded(dialog)
                self.assertEqual(locations.call_count, 2)
                self.assertEqual(probe.call_count, 2)
                self.assertEqual(calls, [])
            close(dialog)

    def test_storage_step_starts_once_even_with_inventory_from_an_earlier_step(self):
        from threading import Event

        window = self.window
        with patch.object(window.service, 'locations', return_value=[{'path': '/Alpha'}]) as locations, \
                patch.object(window.service, 'indexed_folders', return_value=[]):
            inventory = window.storage.inventory
            inventory.refresh(window.service, Event())
            self.assertFalse(inventory.due(window.config))
            code, report = self.run_steps([dict(aktion='oberflaeche', bereich='speicherpruefungen')])

        step = report['schritte'][0]
        self.assertEqual(code, 0, step.get('fehler'))
        self.assertEqual(step['messwerte']['speicherpruefungen'], [1, 1, 1])
        self.assertEqual(step['messwerte']['speicherinventuren'], [1, 1, 1])
        self.assertEqual(locations.call_count, 2)
        self.assertFalse(inventory.due(window.config))
        self.assertIsNone(window.settings_dialog)

    def test_grouped_filter_and_handbook_acceptance(self):
        from PySide6.QtGui import QDesktopServices
        from document_search import i18n

        code, report = self.run_steps([dict(aktion='trefferfilter_5000')])
        self.assertEqual(code, 0, report['schritte'][0].get('fehler'))
        self.assertEqual(report['schritte'][0]['messwerte']['treffer'], [2500, 5000])

        docs = 'https://github.com/xHecktor/Document-Search-for-Synology/blob/main/docs'
        for language, folder in (('de', 'handbuch'), ('en', 'manual')):
            with self.subTest(language=language), \
                    patch.object(i18n, 'interface_language', return_value=language), \
                    patch.object(QDesktopServices, 'openUrl') as browser:
                code, report = self.run_steps([dict(aktion='handbuch')])
                step = report['schritte'][0]
                self.assertEqual(code, 0, step.get('fehler'))
                self.assertEqual(step['messwerte']['ziel_url'], f'{docs}/{folder}/README.md')
                self.assertFalse(report['externe_aktionen'][0]['ausgefuehrt'])
                browser.assert_not_called()

    def test_startup_is_measured_to_first_paint(self):
        from document_search.testlauf_report import RunReport
        from document_search.testlauf_steps import ExtendedSteps

        self.app.processEvents()
        painted = self.window.first_paint_at
        self.assertIsNotNone(painted)
        runner = ExtendedSteps()
        runner.window = self.window
        runner.started_at = painted - 6.278
        runner.imports_elapsed = 3.2
        runner.window_started_at = painted - 2.5
        runner.extra = {}
        runner.report = RunReport()
        runner.assertion_cursor = 0
        runner.diagnostic_events = []
        # Classify by paint time even when a late sample looks like a constructor.
        startup = dict(event='ui_stall', elapsed_ms=1400, frames='feature.py:_mod_uses_pyside:150')
        late = dict(event='ui_stall', elapsed_ms=1000, frames='main_window.py:__init__:23')
        runner.startup_stalls = [(True, startup)]
        step = {'start_ohne_suchhilfe': True}
        runner.check_extended(step)
        self.assertEqual(runner.extra['fensteraufbau_ms'], 2500)
        self.assertEqual(runner.extra['startimporte_ms'], 3200)
        self.assertEqual(runner.extra['start_gesamt_ms'], 6278)
        runner.startup_stalls.append((False, late))
        with self.assertRaisesRegex(AssertionError, 'UI-Hänger'):
            runner.check_extended(step)
        runner.startup_stalls.pop()
        runner.window_started_at = painted - 3.1
        with self.assertRaisesRegex(AssertionError, '3000 ms'):
            runner.check_extended(step)

    def test_shared_preview_uses_standard_qt_api(self):
        from document_search.ui.preview_pane import DocumentPreview, PreviewPane

        self.assertIs(DocumentPreview, PreviewPane)
        self.assertIsInstance(self.window.preview, DocumentPreview)
        self.assertTrue(callable(self.window.preview.setVisible))

    def test_preview_splitter_restoration_on_current_scale(self):
        code, report = self.run_steps([
            dict(aktion='oberflaeche', bereich='pdf_pruefung', vorschau=False, hoechstens_ms=60000),
        ])
        self.assertEqual(code, 0, report['schritte'][0].get('fehler'))
        values = report['schritte'][0]['messwerte']
        self.assertTrue(values['wiederhergestellt']['vorschau_sichtbar'])
        self.assertTrue(all(abs(value) <= 1 for value in values['teilung_delta_bildschirmpixel'].values()))

    def test_ten_page_ocr_acceptance(self):
        from document_search.ocr.discovery import find_tool

        if find_tool('tesseract') is None:
            self.skipTest('Tesseract is unavailable')
        # The acceptance runner has a short deadline for normal GUI fixtures.
        # Reuse the real asynchronous runner with an OCR-specific deadline.
        from document_search.testlauf import Testlauf

        self.runner = Testlauf(self.window, [dict(aktion='ocr_reaktion')], self.root / 'ocr-report')
        codes = []
        self.runner.finished.connect(codes.append)
        self.runner.start()
        deadline = monotonic() + 75
        while not codes and monotonic() < deadline:
            QTest.qWait(20)
        records = self.runner.report.data['schritte']
        self.assertEqual(codes, [0], [record.get('fehler') for record in records])
        if records[0].get('uebersprungen'):
            self.skipTest(records[0]['messwerte']['grund'])
        self.assertEqual(records[0]['messwerte']['ocr_seiten'], list(range(1, 11)))
        self.assertIn('write', {step['phase'] for step in records[0]['messwerte']['ocr_flow_step']})
