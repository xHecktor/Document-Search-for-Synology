"""Functions of the application stay simple enough to check; ``scripts/complexity.py`` measures them."""
import ast
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('complexity', ROOT / 'scripts/complexity.py')
measure = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(measure)


class ComplexityTests(unittest.TestCase):
    def test_functions_stay_within_the_limit(self):
        baseline = json.loads(measure.BASELINE.read_text(encoding='utf-8'))
        found = measure.measured()
        grown = [f'{key}: {value} (allowed {baseline.get(key, {}).get("max", measure.LIMIT)})'
                 for key, value in found.items() if value > baseline.get(key, {}).get('max', measure.LIMIT)]
        self.assertFalse(grown, 'Too complex. Split the function, or ask the lead for an entry with a reason:\n'
                         + '\n'.join(grown))
        outdated = [key for key, entry in baseline.items() if found.get(key, 0) < entry['max']]
        self.assertFalse(outdated, 'Simpler now. Run python scripts/complexity.py --write:\n' + '\n'.join(outdated))

    def test_branches_are_counted_and_connections_are_not(self):
        def value(source):
            return measure.complexity(ast.parse(source).body[0])

        self.assertEqual(value('def f():\n return 1'), 1)
        self.assertEqual(value('def f(a, b):\n if a and b:\n  return [x for x in a if x]\n for x in b: pass'), 6)
        self.assertEqual(value('def f(w):\n w.connect(lambda: 1)\n def g(): return 2\n return g'), 1)


if __name__ == '__main__':
    unittest.main()
