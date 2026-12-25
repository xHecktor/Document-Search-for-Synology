"""Old test plans with German names: clear error in the test run, and conversion with ``scripts/convert_test_plan.py``."""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

from document_search.errors import ConfigurationError
from document_search.test_run import validate_plan

ROOT = Path(__file__).resolve().parents[1]
OLD = {
    'version': 1, 'on_error': 'weiter', 'schritte': [
        {'aktion': 'suchwort', 'wert': 'bild'},
        {'aktion': 'suchen'},
        {'aktion': 'warten_bis', 'zustand': 'fertig', 'timeout_s': 60},
        {'aktion': 'pdf_suche', 'wort': 'wort', 'weiter': 2, 'zurueck': 1},
        {'aktion': 'kennzeichnung', 'namen': ['neu'], 'verknuepfung': 'oder'},
        {'aktion': 'bildschirmfoto', 'name': 'ende'},
    ]}
NEW = [
    {'action': 'search_word', 'value': 'bild'},
    {'action': 'search'},
    {'action': 'wait_until', 'state': 'done', 'timeout_s': 60},
    {'action': 'pdf_search', 'word': 'wort', 'forward': 2, 'back': 1},
    {'action': 'label', 'names': ['neu'], 'link': 'or'},
]


def script():
    spec = importlib.util.spec_from_file_location('convert_test_plan', ROOT / 'scripts/convert_test_plan.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConvertTests(unittest.TestCase):
    def test_test_run_names_the_script(self):
        for plan in (OLD, OLD['schritte']):
            with self.assertRaisesRegex(ConfigurationError, 'scripts/convert_test_plan.py'):
                validate_plan(plan)

    def test_folder_is_converted_and_nothing_is_overwritten(self):
        convert = script()
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder, 'old'), Path(folder, 'new')
            source.mkdir()
            (source / 'plan.json').write_text(json.dumps(OLD), encoding='utf-8')
            (source / 'current.json').write_text(json.dumps(NEW), encoding='utf-8')
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(convert.main([str(source), str(target)]), 0)
                plan = json.loads((target / 'plan.json').read_text(encoding='utf-8'))
                self.assertEqual(convert.main([str(source), str(target)]), 1)
            self.assertEqual([path.name for path in target.iterdir()], ['plan.json'])
        self.assertEqual(plan['on_error'], 'continue')
        self.assertEqual(plan['steps'][:-1], NEW)
        self.assertEqual(plan['steps'][-1]['action'], 'desktop_screenshot')
        validate_plan(plan)
        self.assertNotIn('bild', output.getvalue())


if __name__ == '__main__':
    unittest.main()
