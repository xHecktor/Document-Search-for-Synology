"""The production test run dispatches all three steps without creating a NAS service."""
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


PLAN = Path(__file__).resolve().parents[1] / 'tests/fixtures/test_plans/0540-painting.json'


class DrawingTests(unittest.TestCase):
    def test_planned_steps_in_a_test_run_application(self):
        # The main test runner already owns a native QApplication.
        result = subprocess.run(
            [sys.executable, '-m', 'unittest', f'{__name__}.InstrumentedPlan'],
            cwd=PLAN.parents[3], capture_output=True, text=True, encoding='utf-8', timeout=100,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_rejects_bad_drawing_parameters(self):
        from document_search.errors import ConfigurationError
        from document_search.test_run import load_plan, validate_plan

        first, _, probe = load_plan(PLAN)['steps']
        for invalid in (dict(first, results=True), dict(first, window=[1600]),
                        dict(first, view='tiles'), dict(first, pictures=0),
                        dict(first, median_max_ms=float('nan')), dict(first, scroll=1),
                        dict(probe, measuring_wrapper_outside_test_run='false'), dict(probe, pictures=40)):
            with self.subTest(step=invalid), self.assertRaises(ConfigurationError):
                validate_plan([invalid])


def load_tests(loader, _suite, _pattern):
    return loader.loadTestsFromTestCase(DrawingTests)


class InstrumentedPlan(unittest.TestCase):
    def test_run_plan(self):
        from PySide6.QtCore import qInstallMessageHandler
        from document_search.ui.result_paint_metrics import enable_measurement

        enable_measurement()
        from document_search.config.settings import Config, SettingsStore
        from document_search.test_run import load_plan, run_cli
        from document_search.test_run_painting import measurement_installed
        from document_search.ui.splitter_metrics import TestRunApplication
        from document_search.ui.theme import apply_application_style

        app = TestRunApplication([])
        self.addCleanup(app.ui_watchdog.stop)
        apply_application_style(app)
        paint_messages = []
        def message_handler(_kind, _context, message):
            if 'QBackingStore::endPaint' in message and 'active painter' in message:
                paint_messages.append(message)
        previous = qInstallMessageHandler(message_handler)
        self.addCleanup(qInstallMessageHandler, previous)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            plan = load_plan(PLAN)
            first, compact, probe = plan['steps']
            self.assertEqual([first['results'], compact['results']], [2000, 2000])
            self.assertEqual([first['pictures'], compact['pictures']], [40, 40])
            if os.environ.get('SDS_Z1_MESSUNG') != '1':
                # Check that the plan draws actual frames while leaving acceptance
                # limits to a dedicated run without concurrent suite modules.
                plan['steps'] = [dict(step, median_max_ms=10_000, max_ms=10_000)
                                     for step in (first, compact)] + [probe]
            path = root / PLAN.name
            path.write_text(json.dumps(plan), encoding='utf-8')
            with patch('document_search.ui.test_run_consent.require_permission') as consent, \
                    patch('document_search.test_run.make_service') as make_service:
                code = run_cli(app, replace(Config(), test_run_enabled=True),
                               SettingsStore(root / 'settings.json'), path, root / 'report')
            consent.assert_called_once()
            make_service.assert_not_called()
            self.assertTrue(measurement_installed())
            report = json.loads((root / 'report/report.json').read_text(encoding='utf-8'))
            rows = report['steps']
            if folder := os.environ.get('SDS_Z1_MESSPROTOKOLL'):
                Path(folder).write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
            self.assertEqual(code, 0, [(row.get('error'), row.get('values')) for row in rows])
            for row in rows[:2]:
                values = row['values']
                self.assertEqual(values['results'], 2000)
                self.assertEqual(values['window'], [1600, 1000])
                self.assertEqual(values['page_sizes'][0], 100)
                self.assertGreater(values['first_picture']['cell_ms'], 0)
                self.assertGreater(values['first_pictures']['pictures'], 0)
                self.assertEqual(values['quiet']['pictures'], 40)
                self.assertEqual(values['scroll']['pictures'], 40)
            self.assertFalse(rows[-1]['values']['measuring_wrapper_outside_test_run'])
            self.assertEqual(paint_messages, [])
