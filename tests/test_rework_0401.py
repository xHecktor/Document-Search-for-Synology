"""Acceptance paths and crash reconciliation."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from document_search.config.settings import Config
from document_search.ocr.engine import publish
from document_search.ocr.queue import OcrQueue
from document_search.test_run import load_plan
from tests import test_test_run as fixture


class QueueTests(unittest.TestCase):
    def test_published_output_survives_interruption_before_queue_update(self):
        from threading import Event
        from document_search.ui.pdf_audit_workers import OcrThread

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = str(root / 'Original.pdf')
            output = root / 'ocr.tmp'
            output.write_bytes(b'Synthetic result')
            queue = OcrQueue(root / 'audit.sqlite')
            queue.save({'mode': 'redo'}, [(source, {})])
            result = publish(output, root, 'Original', 100, Event(),
                             before_publish=lambda target, digest: queue.expect_output(source, target, digest))
            recovered = OcrQueue(root / 'audit.sqlite')
            self.assertEqual(recovered.published_output(source), str(result))
            worker = OcrThread(Config(), (source,), False, queue=recovered, mode='redo')
            with patch('document_search.ocr.discovery.probe') as probe:
                worker.run()
                probe.assert_not_called()
            self.assertEqual(recovered.load(), (None, ()))

    def test_legacy_mib_is_converted_only_once(self):
        old = Config.from_settings({'download_cache_mb': 2048, 'preview_smb_mb': 15,
                                    'preview_local_mb': 37, 'open_download_confirm_mb': 4,
                                    'drive_max_download_mb': 200, 'download_confirm_mb': 10,
                                    'download_keep_days': 0})
        self.assertEqual((old.download_cache_mb, old.download_keep_days), (2147, 1))
        self.assertEqual((old.preview_local_mb, old.preview_smb_mb, old.preview_online_mb), (37, 15, 4))
        self.assertEqual(old.open_download_confirm_mb, 4)
        self.assertNotIn('drive_max_download_mb', old.to_settings())
        self.assertNotIn('download_confirm_mb', old.to_settings())
        self.assertEqual(Config.from_settings(old.to_settings()), old)


class ReworkPlanTests(unittest.TestCase):
    setUpClass = classmethod(fixture.UiScenarioTests.setUpClass.__func__)
    setUp = fixture.UiScenarioTests.setUp
    tearDown = fixture.UiScenarioTests.tearDown
    run_steps = fixture.UiScenarioTests.run_steps

    def test_acceptance_cases_use_the_production_controls(self):
        plan = Path(__file__).resolve().parents[1] / 'tests/fixtures/test_plans/0400-manual-check.json'
        steps = load_plan(plan)['steps']
        first = {'action': 'check', 'start_without_search_help': True}
        code, report = self.run_steps([first, {'action': 'interface', 'area': 'search_header'},
                                       *[step for step in steps if step['action'] in ('rework_36', 'rework_37_38', 'rework_41')]], policy='continue')
        self.assertEqual(code, 0, [(entry['number'], entry.get('error'), entry.get('values')) for entry in report['steps']
                                   if entry.get('error')])
        measurements = [entry['values'] for entry in report['steps']]
        self.assertFalse(measurements[0]['search_help_built'])
        self.assertLessEqual(abs(measurements[1]['distance_top'] - measurements[1]['distance_bottom']), 2)
        self.assertIn({'action': 'check', 'preview_loading_or_text_start': True}, steps)
