"""Test plan 0500c through the production steps (own processes, temporary folders)."""
from pathlib import Path
import unittest
from unittest.mock import patch

from document_search import test_run_splash
from document_search.errors import ConfigurationError
from document_search.test_run import load_plan, validate_plan
from tests import test_test_run as setup

PLAN = Path(__file__).resolve().parents[1] / 'tests/fixtures/test_plans/0500c-splash.json'


class SplashPlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    setUp = setup.UiScenarioTests.setUp
    tearDown = setup.UiScenarioTests.tearDown
    run_steps = setup.UiScenarioTests.run_steps

    def listing(self):
        folder = Path(self.window.settings_store.path).parent
        return sorted(path.name for path in folder.iterdir() if path.name != 'report')

    def test_steps_from_0500c_except_real_ones(self):
        steps = [step for step in load_plan(PLAN)['steps'] if not step['action'].startswith('real_')]
        self.assertEqual([step['case'] for step in steps],
                         ['sequence', 'main_process_ends', 'stall', 'dialog_before', 'update_lang'])
        before = len(self.backend.calls)
        settings = self.listing()
        make = test_run_splash._Folder.__init__

        def german(folder, *args, **options):
            # The start screen reads its language from the settings of its folder.
            make(folder, *args, **options)
            (folder.path / 'settings.json').write_text('{"ui_language": "de"}', encoding='utf-8')

        self.enterContext(patch.object(test_run_splash._Folder, '__init__', german))
        with patch.object(self.window.settings_store, 'save') as save:
            code, report = self.run_steps(steps, policy='continue', timeout_s=240)
        results = report['steps']
        self.assertEqual(code, 0, [(row.get('error'), row.get('values')) for row in results])
        save.assert_not_called()
        self.assertEqual(len(self.backend.calls), before)
        # No trace of the started processes (after 11 s the window itself creates pdf-audit.sqlite).
        self.assertFalse({'start-times.json', 'migration-0360.json', 'logs'} & (set(self.listing()) - set(settings)))
        flow, ends, stall, dialog, update = [row['values'] for row in results]
        self.assertEqual(flow['steps'], steps[0]['steps'])
        self.assertLessEqual(flow['closes_after_done_ms'], 500)
        self.assertTrue((self.root / 'report' / flow['picture_a']).is_file())
        self.assertLessEqual(ends['closes_after_ms'], 2000)
        self.assertTrue(stall['meanwhile']['no_response'])
        self.assertIn('Keine Rückmeldung seit', stall['meanwhile']['stall_text'])
        self.assertFalse(stall['afterwards_no_response'])
        self.assertTrue((self.root / 'report' / stall['picture_d']).is_file())
        self.assertTrue(dialog['closed_before_dialog'])
        self.assertEqual(dialog['dialog'], 'take over old data')
        # Process number of the real process; signs of life during the update.
        self.assertTrue(ends['pid_real'])
        self.assertFalse(update['no_response'])
        self.assertGreater(update['states_update'], 60)
        self.assertEqual(update['steps'][:2], ['Update laden …', 'Programmteile laden …'])
        self.assertIn('Schritt 1 von 4', update['update_counter_last'])
        self.assertTrue(update['bootstrap_ms'] >= 20000, update['bootstrap_ms'])
        # Exit code and end of stderr in the report.
        self.assertEqual(update['exitcode'], 0, update['stderr_end'])
        self.assertIsInstance(update['stderr_end'], list)
        # Text lines of the bootstrap and exit code of main.py.
        self.assertIn('Document Search for Synology wird gestartet …', update['stdout_end'])
        self.assertEqual(update['exitcode_main'], 0)

    def test_real_start_measures_with_and_without_start_screen(self):
        step = dict(next(step for step in load_plan(PLAN)['steps'] if step['action'] == 'real_start'),
                    repetitions=1, extra_cost_splash_max_ms=5000)
        before = self.listing()
        code, report = self.run_steps([step], timeout_s=120)
        result = report['steps'][0]
        self.assertEqual(code, 0, result.get('error'))
        values = result['values']
        self.assertEqual(set(values['visible_ms']), {'with_name', 'without'})
        self.assertIs(values['app_ready']['with_name']['splash'], True)
        self.assertIs(values['app_ready']['without']['splash'], False)
        self.assertEqual(values['app_ready_missing'], {'with_name': [], 'without': []})
        self.assertFalse({'start-times.json', 'migration-0360.json', 'logs'} & (set(self.listing()) - set(before)))

    def test_plan_rejects_unknown_cases_and_parameters(self):
        flow, ends, stall, dialog, update, real = load_plan(PLAN)['steps']
        for invalid in (dict(flow, case='anders'), dict(flow, standstill_s=16), dict(stall, standstill_s=10),
                        dict(stall, state='haengt'), dict(dialog, closed_before_dialog=1),
                        dict(ends, closes_after_ms='2000'), dict(real, repetitions=0),
                        dict(real, app_ready='ja'), dict(flow, steps=[]), dict(update, update_duration_s=5),
                        dict(update, no_response='no'), dict(update, steps_begin_with='Update'),
                        dict(flow, update_duration_s=20)):
            with self.subTest(step=invalid), self.assertRaises(ConfigurationError):
                validate_plan([invalid])


if __name__ == '__main__':
    unittest.main()
