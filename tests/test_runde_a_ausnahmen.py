"""Runde A, Punkt 4: zwei App-Ausnahmen aus dem Gesamttestlauf 06.12. (0440 Schritte 32 und 61)."""
import unittest
from collections import Counter
from unittest.mock import Mock, patch

from tests.test_nachtrag_42_r import window_runner


class StorageRefreshStandInTests(unittest.TestCase):
    """``AttributeError`` in ``storage_refresh.py:refresh:23`` (``tippliste_korrektur``): der Platzhalter
    ``EmptySearch`` hatte kein ``resolver``; ``StorageRefresh`` fragt ihn unter Windows alle 2 s ab."""

    def run_step(self, step):
        from document_search import diagnostics, testlauf_runde_0460g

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
        original = testlauf_runde_0460g._stage_search

        def stage_and_refresh(runtime, service):
            original(runtime, service)
            staged.append(service)
            runner.window.storage_refresh.refresh()  # wie der Windows-Takt während des Schritts

        with patch.object(testlauf_runde_0460g, '_stage_search', stage_and_refresh):
            step(runner)
        self.assertEqual(len(staged), 1)
        self.assertIs(staged[0].resolver, runner.window._runtime.service.resolver)

    def test_typing_list_step(self):
        from document_search.testlauf_nachtrag_p import typing_list_correction_step

        self.run_step(typing_list_correction_step)

    def test_spelling_step(self):
        from document_search.testlauf_0430 import spelling_step

        self.run_step(spelling_step)


class PdfAuditPrebuildTests(unittest.TestCase):
    """``TypeError`` in ``tools.py:prepare_pdf_audit:82`` (``konto_hinzufuegen``): ``Mock(wraps=store)``
    lieferte für ``settings_store.path`` einen Mock; der Vorbau 11 s nach dem ersten Bild rechnete damit."""

    def test_prebuild_while_the_account_step_holds_the_store(self):
        from document_search.testlauf_0441 import UnsavedStore

        runner = window_runner(self)
        window = runner.window
        runtime = window._runtime
        store = runtime.settings_store
        self.addCleanup(setattr, runtime, 'settings_store', store)
        runtime.settings_store = Mock(wraps=store)
        with self.assertRaises(TypeError):  # Befund nachgestellt
            window.prepare_pdf_audit(layout_settings=window.layout_settings)
        runtime.settings_store = UnsavedStore(store)
        dialog = window.prepare_pdf_audit(layout_settings=window.layout_settings)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.cache_path, store.path.parent / 'pdf-audit.sqlite')

    def test_unsaved_store_does_not_write(self):
        from document_search.testlauf_0441 import UnsavedStore

        store = Mock()
        unsaved = UnsavedStore(store)
        unsaved.save('wert')
        store.save.assert_not_called()
        self.assertEqual(unsaved.saved, [('wert',)])
        self.assertIs(unsaved.path, store.path)
