"""Acceptance coverage for search cancellation and result details on Windows."""
import unittest
from document_search.test_run import validate_plan
from document_search.errors import ConfigurationError
from tests.test_test_run import UiScenarioTests as Scenario
from tests.waiting import COMPLETION_TIMEOUT


class StabilityTests(unittest.TestCase):
    setUpClass=classmethod(Scenario.setUpClass.__func__)
    setUp=Scenario.setUp
    tearDown=Scenario.tearDown
    run_steps=Scenario.run_steps

    def test_button_cancellation_and_next_search_work_in_one_plan(self):
        steps=[dict(action='search_word',value='synthetic'),dict(action='cancel_search'),
            dict(action='search'),dict(action='wait_until',timeout_s=COMPLETION_TIMEOUT),
            dict(action='check',name_contains='Beispiel')]
        code,report=self.run_steps(steps)
        self.assertEqual(code,0,[(r['action'],r.get('error')) for r in report['steps']])
        values=report['steps'][1]['values']
        self.assertEqual(values['button_running'],'Cancel')
        self.assertNotEqual(values['button_afterwards'],'Cancel')
        self.assertTrue(values['canceled']);self.assertTrue(values['delayed_results_discarded'])

    def test_result_details_are_measured_and_closed_through_normal_button(self):
        code,report=self.run_steps([dict(action='search_word',value='Beispiel'),dict(action='search'),
            dict(action='wait_until',timeout_s=COMPLETION_TIMEOUT),dict(action='interface',area='result_status')])
        self.assertEqual(code,0,[(r['action'],r.get('error')) for r in report['steps']])
        values=report['steps'][-1]['values']
        self.assertIn('Loaded',values['status'])
        self.assertTrue(any('Universal' in text for text in values['details']))
        self.assertIn('picture',values);self.assertFalse(values['progress_visible'])
        self.assertIsNone(self.app.activeModalWidget())

    def test_cancel_step_rejects_unapproved_parameters(self):
        validate_plan([dict(action='cancel_search',timeout_s=30)])
        with self.assertRaises(ConfigurationError):validate_plan([dict(action='cancel_search',run=True)])

    def test_plan_can_enable_related_terms_before_search_without_installing_dictionary(self):
        from unittest.mock import patch
        with patch.object(self.window.search_flow_part.related,'download_dictionary') as download:
            code,report=self.run_steps([dict(action='setting',key='expand_default',value=True),
                dict(action='search_word',value='Rechnung'),dict(action='search'),dict(action='wait_until',timeout_s=COMPLETION_TIMEOUT),
                dict(action='interface',area='result_filters')])
        self.assertEqual(code,0,[(r['action'],r.get('error')) for r in report['steps']])
        self.assertTrue(self.window.expand_check.isChecked());download.assert_not_called()
        rows=report['steps'][-1]['values']['rows']
        # No section “Similar terms” in the sidebar any more.
        self.assertFalse(any(r['key']=='related_section' for r in rows))
        with self.assertRaises(ConfigurationError):validate_plan([dict(action='setting',key='expand_default',value='ja')])


del Scenario
