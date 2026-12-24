"""A new search with a selected result raises no interface exception.

Test plans 0490 (step 15) and 0520 (steps 31 and 35): while the result list is reset, a row that is still selected no
longer yields a result; ``SelectionKeeper.capture`` stopped with ``AttributeError``. Reproduced with the steps of test
plan 0520 in the same window, as in the test run.
"""
import json
from pathlib import Path
import sys
import unittest

from tests.test_nachtrag_42_r import window_runner

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / 'tests/fixtures/pruefplaene/0520-schreibweisen-inhalt.json'


def steps():
    return {step['fall']: step for step in json.loads(PLAN.read_text(encoding='utf-8'))['schritte']
            if step['aktion'] == 'schreibweisen_inhalt'}


class SelectionAcrossNewSearchTests(unittest.TestCase):
    def run_chain(self, *cases):
        from tests.test_suchwoerter_sb import needs_hunspell
        from document_search.testlauf_schreibweisen_inhalt import content_step

        needs_hunspell(self)
        errors = []
        previous = sys.excepthook
        sys.excepthook = lambda kind, error, trace: errors.append(error)
        self.addCleanup(setattr, sys, 'excepthook', previous)
        runner = window_runner(self)
        runner.window.show()
        self.addCleanup(runner.window.close)
        plan = steps()
        for case in cases:
            step = plan[case]
            if case == 'vorschau':
                step = dict(step, satz='Found as “Zwirbel-quast” (split at end of line).')
            content_step(runner, step)
            self.assertEqual([repr(error) for error in errors], [], case)
        return runner

    def test_new_search_after_a_kept_selection(self):
        self.run_chain('wird_gesucht', 'nur_schreibweise')

    def test_sorting_after_the_preview_step(self):
        self.run_chain('vorschau', 'andere_sortierung')

    def test_selected_rows_contain_only_hits(self):
        runner = self.run_chain('wird_gesucht')
        window = runner.window
        rows = window.selected_rows()
        self.assertTrue(rows)
        self.assertTrue(all(hit is not None for hit, path in rows))


if __name__ == '__main__':
    unittest.main()
