"""Acceptance coverage for search cancellation and result details on Windows."""
import unittest
from document_search.testlauf import validate_plan
from document_search.errors import ConfigurationError
from tests.test_testlauf import UiScenarioTests as Scenario
from tests.waiting import COMPLETION_TIMEOUT


class StabilityTests(unittest.TestCase):
    setUpClass=classmethod(Scenario.setUpClass.__func__)
    setUp=Scenario.setUp
    tearDown=Scenario.tearDown
    run_steps=Scenario.run_steps

    def test_button_cancellation_and_next_search_work_in_one_plan(self):
        steps=[dict(aktion='suchwort',wert='synthetisch'),dict(aktion='suche_abbrechen'),
            dict(aktion='suchen'),dict(aktion='warten_bis',timeout_s=COMPLETION_TIMEOUT),
            dict(aktion='pruefe',name_enthaelt='Beispiel')]
        code,report=self.run_steps(steps)
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler')) for r in report['schritte']])
        values=report['schritte'][1]['messwerte']
        self.assertEqual(values['knopf_laufend'],'Abbrechen')
        self.assertNotEqual(values['knopf_danach'],'Abbrechen')
        self.assertTrue(values['abgebrochen']);self.assertTrue(values['verspaetete_treffer_verworfen'])

    def test_result_details_are_measured_and_closed_through_normal_button(self):
        code,report=self.run_steps([dict(aktion='suchwort',wert='Beispiel'),dict(aktion='suchen'),
            dict(aktion='warten_bis',timeout_s=COMPLETION_TIMEOUT),dict(aktion='oberflaeche',bereich='trefferstatus')])
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler')) for r in report['schritte']])
        values=report['schritte'][-1]['messwerte']
        self.assertIn('Geladen',values['status'])
        self.assertTrue(any('Universal' in text for text in values['details']))
        self.assertIn('bild',values);self.assertFalse(values['fortschritt_sichtbar'])
        self.assertIsNone(self.app.activeModalWidget())

    def test_cancel_step_rejects_unapproved_parameters(self):
        validate_plan([dict(aktion='suche_abbrechen',timeout_s=30)])
        with self.assertRaises(ConfigurationError):validate_plan([dict(aktion='suche_abbrechen',ausfuehren=True)])

    def test_plan_can_enable_related_terms_before_search_without_installing_dictionary(self):
        from unittest.mock import patch
        with patch.object(self.window.search_flow_part.related,'download_dictionary') as download:
            code,report=self.run_steps([dict(aktion='einstellung',schluessel='expand_default',wert=True),
                dict(aktion='suchwort',wert='Rechnung'),dict(aktion='suchen'),dict(aktion='warten_bis',timeout_s=COMPLETION_TIMEOUT),
                dict(aktion='oberflaeche',bereich='trefferfilter')])
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler')) for r in report['schritte']])
        self.assertTrue(self.window.expand_check.isChecked());download.assert_not_called()
        rows=report['schritte'][-1]['messwerte']['zeilen']
        # Teil M2: kein Abschnitt „Ähnliche Begriffe“ mehr in der Seitenleiste.
        self.assertFalse(any(r['abschnitt']=='Ähnliche Begriffe' for r in rows))
        with self.assertRaises(ConfigurationError):validate_plan([dict(aktion='einstellung',schluessel='expand_default',wert='ja')])


del Scenario
