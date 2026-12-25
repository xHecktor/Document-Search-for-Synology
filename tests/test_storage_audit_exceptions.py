"""Two exceptions of the app found by test plan 0440 (steps 32 and 61)."""
import unittest
from collections import Counter
from unittest.mock import Mock, patch

from tests.test_user_way_steps import window_runner


class StorageRefreshStandInTests(unittest.TestCase):
    """``AttributeError`` in ``storage_refresh.py:refresh:23`` (``suggestion_list_correction``): the placeholder
    ``EmptySearch`` had no ``resolver``; on Windows ``StorageRefresh`` asks for it every 2 s."""

    def run_step(self, step):
        from document_search import diagnostics, test_run_round_0460g

        runner = window_runner(self, dictionary=True)
        runner.diagnostic_durations = {}
        runner.extra = {}
        runner.window.show()
        self.addCleanup(runner.window.close)

        def listener(event):
            if type(event.get('elapsed_ms')) in (int, float):
                runner.diagnostic_durations.setdefault(event['event'], Counter())[event['elapsed_ms']] += 1

        diagnostics.add_listener(listener)
        self.addCleanup(diagnostics.remove_listener, listener)
        staged = []
        original = test_run_round_0460g._stage_search

        def stage_and_refresh(runtime, service):
            original(runtime, service)
            staged.append(service)
            runner.window.storage_refresh.refresh()  # like the Windows timer during the step

        with patch.object(test_run_round_0460g, '_stage_search', stage_and_refresh):
            step(runner)
        self.assertEqual(len(staged), 1)
        self.assertIs(staged[0].resolver, runner.window._runtime.service.resolver)

    def test_typing_list_step(self):
        from document_search.test_run_addendum_p import typing_list_correction_step

        self.run_step(typing_list_correction_step)

    def test_spelling_step(self):
        from document_search.test_run_0430 import spelling_step

        self.run_step(spelling_step)


class PdfAuditPrebuildTests(unittest.TestCase):
    """``TypeError`` in ``tools.py:prepare_pdf_audit:82`` (``add_account``): ``Mock(wraps=store)`` returned a
    mock for ``settings_store.path``; the preparation 11 s after the first frame computed with it."""

    def test_prebuild_while_the_account_step_holds_the_store(self):
        from document_search.test_run_0441 import UnsavedStore

        runner = window_runner(self)
        window = runner.window
        runtime = window._runtime
        store = runtime.settings_store
        self.addCleanup(setattr, runtime, 'settings_store', store)
        runtime.settings_store = Mock(wraps=store)
        with self.assertRaises(TypeError):  # failure reproduced
            window.prepare_pdf_audit(layout_settings=window.layout_settings)
        runtime.settings_store = UnsavedStore(store)
        dialog = window.prepare_pdf_audit(layout_settings=window.layout_settings)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.cache_path, store.path.parent / 'pdf-audit.sqlite')

    def test_unsaved_store_does_not_write(self):
        from document_search.test_run_0441 import UnsavedStore

        store = Mock()
        unsaved = UnsavedStore(store)
        unsaved.save('value')
        store.save.assert_not_called()
        self.assertEqual(unsaved.saved, [('value',)])
        self.assertIs(unsaved.path, store.path)
