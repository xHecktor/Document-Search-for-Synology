"""Auftrag 42 Q-c: Plan 0500c über die Produktionsschritte (eigene Prozesse, Temp-Ordner)."""
from pathlib import Path
import unittest
from unittest.mock import patch

from document_search import testlauf_startbild
from document_search.errors import ConfigurationError
from document_search.testlauf import load_plan, validate_plan
from tests import test_testlauf as setup

PLAN = Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0500c-startbild.json'


class StartbildPlanTests(unittest.TestCase):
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
        steps = [step for step in load_plan(PLAN)['schritte'] if not step['aktion'].startswith('echt_')]
        self.assertEqual([step['fall'] for step in steps],
                         ['ablauf', 'hauptprozess_endet', 'haenger', 'dialog_vorher', 'update_lang'])
        before = len(self.backend.calls)
        settings = self.listing()
        make = testlauf_startbild._Folder.__init__

        def german(folder, *args, **options):
            # The start screen reads its language from the settings of its folder.
            make(folder, *args, **options)
            (folder.path / 'settings.json').write_text('{"ui_language": "de"}', encoding='utf-8')

        self.enterContext(patch.object(testlauf_startbild._Folder, '__init__', german))
        with patch.object(self.window.settings_store, 'save') as save:
            code, report = self.run_steps(steps, policy='weiter', timeout_s=240)
        results = report['schritte']
        self.assertEqual(code, 0, [(row.get('fehler'), row.get('messwerte')) for row in results])
        save.assert_not_called()
        self.assertEqual(len(self.backend.calls), before)
        # Keine Spur der gestarteten Prozesse (das Fenster selbst legt nach 11 s pdf-audit.sqlite an).
        self.assertFalse({'startzeiten.json', 'migration-0360.json', 'logs'} & (set(self.listing()) - set(settings)))
        flow, ends, stall, dialog, update = [row['messwerte'] for row in results]
        self.assertEqual(flow['schritte'], steps[0]['schritte'])
        self.assertLessEqual(flow['schliesst_nach_fertig_ms'], 500)
        self.assertTrue((self.root / 'report' / flow['bild_a']).is_file())
        self.assertLessEqual(ends['schliesst_nach_ms'], 2000)
        self.assertTrue(stall['waehrenddessen']['keine_rueckmeldung'])
        self.assertIn('Keine Rückmeldung seit', stall['waehrenddessen']['haenger_text'])
        self.assertFalse(stall['danach_keine_rueckmeldung'])
        self.assertTrue((self.root / 'report' / stall['bild_d']).is_file())
        self.assertTrue(dialog['geschlossen_vor_dialog'])
        self.assertEqual(dialog['dialog'], 'Altdaten übernehmen')
        # Runde Q-c1: Prozessnummer des echten Prozesses; Lebenszeichen während des Updates.
        self.assertTrue(ends['pid_echt'])
        self.assertFalse(update['keine_rueckmeldung'])
        self.assertGreater(update['zustaende_update'], 60)
        self.assertEqual(update['schritte'][:2], ['Update laden …', 'Programmteile laden …'])
        self.assertIn('Schritt 1 von 4', update['update_zaehler_zuletzt'])
        self.assertTrue(update['bootstrap_ms'] >= 20000, update['bootstrap_ms'])
        # Runde Q-c2: Exitcode und Ende von stderr im Bericht.
        self.assertEqual(update['exitcode'], 0, update['stderr_ende'])
        self.assertIsInstance(update['stderr_ende'], list)
        # Runde Q-c3: Textzeilen des Bootstraps und Exitcode von main.py.
        self.assertIn('Document Search for Synology wird gestartet …', update['stdout_ende'])
        self.assertEqual(update['exitcode_main'], 0)

    def test_real_start_measures_with_and_without_start_screen(self):
        step = dict(next(step for step in load_plan(PLAN)['schritte'] if step['aktion'] == 'echt_start'),
                    wiederholungen=1, mehrkosten_startbild_hoechstens_ms=5000)
        before = self.listing()
        code, report = self.run_steps([step], timeout_s=120)
        result = report['schritte'][0]
        self.assertEqual(code, 0, result.get('fehler'))
        values = result['messwerte']
        self.assertEqual(set(values['sichtbar_ms']), {'mit', 'ohne'})
        self.assertIs(values['app_ready']['mit']['startbild'], True)
        self.assertIs(values['app_ready']['ohne']['startbild'], False)
        self.assertEqual(values['app_ready_fehlt'], {'mit': [], 'ohne': []})
        self.assertFalse({'startzeiten.json', 'migration-0360.json', 'logs'} & (set(self.listing()) - set(before)))

    def test_plan_rejects_unknown_cases_and_parameters(self):
        flow, ends, stall, dialog, update, real = load_plan(PLAN)['schritte']
        for invalid in (dict(flow, fall='anders'), dict(flow, stillstand_s=16), dict(stall, stillstand_s=10),
                        dict(stall, zustand='haengt'), dict(dialog, geschlossen_vor_dialog=1),
                        dict(ends, schliesst_nach_ms='2000'), dict(real, wiederholungen=0),
                        dict(real, app_ready='ja'), dict(flow, schritte=[]), dict(update, update_dauer_s=5),
                        dict(update, keine_rueckmeldung='nein'), dict(update, schritte_beginnen_mit='Update'),
                        dict(flow, update_dauer_s=20)):
            with self.subTest(step=invalid), self.assertRaises(ConfigurationError):
                validate_plan([invalid])


if __name__ == '__main__':
    unittest.main()
