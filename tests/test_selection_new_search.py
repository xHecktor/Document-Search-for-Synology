"""A new search with a selected result raises no interface exception.

Test plans 0490 (step 15) and 0520 (steps 31 and 35): while the result list is reset, a row that is still selected no
longer yields a result; ``SelectionKeeper.capture`` stopped with ``AttributeError``. Reproduced with the steps of test
plan 0520 in the same window, as in the test run.
"""
import json
from pathlib import Path
import sys
import unittest

from tests.test_user_way_steps import window_runner

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / 'tests/fixtures/test_plans/0520-content-spellings.json'


def steps():
    return {step['case']: step for step in json.loads(PLAN.read_text(encoding='utf-8'))['steps']
            if step['action'] == 'spellings_content'}


class SelectionAcrossNewSearchTests(unittest.TestCase):
    def run_chain(self, *cases):
        from tests.test_search_words import needs_hunspell
        from document_search.test_run_content_spellings import content_step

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
            if case == 'preview':
                step = dict(step, sentence='Found as “Zwirbel-quast” (split at end of line).')
            content_step(runner, step)
            self.assertEqual([repr(error) for error in errors], [], case)
        return runner

    def test_new_search_after_a_kept_selection(self):
        self.run_chain('is_searched', 'only_spelling')

    def test_sorting_after_the_preview_step(self):
        self.run_chain('preview', 'other_sorting')

    def test_selected_rows_contain_only_hits(self):
        runner = self.run_chain('is_searched')
        window = runner.window
        rows = window.selected_rows()
        self.assertTrue(rows)
        self.assertTrue(all(hit is not None for hit, path in rows))


if __name__ == '__main__':
    unittest.main()
