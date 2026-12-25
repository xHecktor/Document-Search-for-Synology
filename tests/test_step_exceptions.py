"""Three exceptions found by test plan 0440."""
import sys
import unittest
from collections import Counter

from tests.test_user_way_steps import window_runner


class CaughtSlotErrors:
    """Errors in Qt slots reach only ``sys.excepthook``; without catching them the test would stay green."""

    def __enter__(self):
        self.errors = []
        self.previous = sys.excepthook
        sys.excepthook = lambda kind, value, tb: self.errors.append(f'{kind.__name__}: {value}')
        return self.errors

    def __exit__(self, *_):
        sys.excepthook = self.previous


class PhotosStandInTests(unittest.TestCase):
    """``photos_account_error`` (``photos/search.py:420``): steps with a placeholder search service without
    ``photos_search`` ran while the photo search of the active account was on."""

    def run_step(self, step):
        from document_search import diagnostics

        runner = window_runner(self, dictionary=True)
        runner.diagnostic_durations = {}  # like ``testlauf_steps.Runner``: durations per event
        runner.extra = {}
        runtime = runner.window._runtime
        self.assertTrue(runtime.photos_accounts())  # account with Photos: the photo search would run too
        events = []

        def listener(event):
            if event['event'] == 'photos_account_error':
                events.append(event)
            if type(event.get('elapsed_ms')) in (int, float):
                runner.diagnostic_durations.setdefault(event['event'], Counter())[event['elapsed_ms']] += 1

        diagnostics.add_listener(listener)
        self.addCleanup(diagnostics.remove_listener, listener)
        step(runner)
        runner.window._tasks.photos_pool.waitForDone(5000)
        self.assertEqual(events, [])
        self.assertNotIn('photos_accounts', runtime.__dict__)  # the step has released the photo search again

    def test_spelling_step_searches_without_photos(self):
        from document_search.testlauf_0430 import spelling_step

        self.run_step(spelling_step)

    def test_typing_list_step_searches_without_photos(self):
        from document_search.testlauf_nachtrag_p import typing_list_correction_step

        self.run_step(typing_list_correction_step)


class VocabularyTests(unittest.TestCase):
    def test_measure_uses_the_spelling_check_of_the_step(self):
        # ``begriffe_echt`` (``spelling_correction.py:288``): the local set ``spelling`` in ``measure`` hid the check
        # (``Spelling``) from ``await_sources``; ``word_check`` got the language codes.
        from document_search.testlauf_vocabulary import installed_vocabulary_step

        measure = next(code for code in installed_vocabulary_step.__code__.co_consts
                       if getattr(code, 'co_name', '') == 'measure')
        self.assertIn('spelling', measure.co_freevars)
        self.assertNotIn('spelling', measure.co_varnames)


class StandInFlowTests(unittest.TestCase):
    """``ui_exception`` (``spelling_warmup.py:59``): own ``RelatedFlow`` with ``tasks=None``; when a choice in the
    menu replaces the word in the field, ``pause_warm_up`` asks for ``tasks.closing``."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_search_words_step_without_slot_errors(self):
        from document_search.testlauf_nachtrag_l import search_words_step

        with CaughtSlotErrors() as errors:
            search_words_step()
        self.assertEqual(errors, [])

    def test_spelling_notice_step_without_slot_errors(self):
        from document_search.testlauf_0441 import spelling_notice_step

        with CaughtSlotErrors() as errors:
            spelling_notice_step()
        self.assertEqual(errors, [])
