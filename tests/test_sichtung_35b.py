"""Regressions from the Windows acceptance run for Auftrag 35."""
from dataclasses import replace
import gc
from pathlib import Path
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint
from PySide6.QtTest import QTest

from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.ui.result_filter_panel import ResultFilterPanel
from tests import test_testlauf as fixture


PLAN = Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0400-handpruefung.json'


class SichtungFollowupTests(unittest.TestCase):
    setUpClass = classmethod(fixture.UiScenarioTests.setUpClass.__func__)
    setUp = fixture.UiScenarioTests.setUp
    tearDown = fixture.UiScenarioTests.tearDown
    run_steps = fixture.UiScenarioTests.run_steps

    def test_view_actions_survive_plan_windows_filter_preview_and_close(self):
        from document_search.testlauf import load_plan
        from document_search.testlauf_sichtung import check_view_menu
        from document_search.testlauf_widgets import menu_data
        from document_search.ui.exceptions import report

        steps = load_plan(PLAN)['schritte']
        windows = []
        for step in steps[99:110]:
            windows.append({key: value for key, value in step.items() if key != 'hoechstens_ms'})
        windows.extend((
            dict(aktion='suchwort', wert='Beispiel'),
            dict(aktion='suchen'),
            dict(aktion='warten_bis', zustand='fertig'),
            dict(aktion='trefferfilter', abschnitt='dateityp', werte=['pdf']),
            dict(aktion='sortieren', spalte='name', absteigend=True),
            dict(aktion='markiere_treffer', name='Beispiel.pdf'),
            dict(aktion='vorschau_laden'),
            dict(aktion='beenden'),
        ))
        w = self.window
        post = self.backend.post

        def with_extension(parameters):
            result = post(parameters)
            for hit in result.get('data', {}).get('hits', ()):
                hit['SYNOMDExtension'] = 'pdf'
            return result

        self.backend.post = with_extension
        exceptions = []

        def capture(_kind, error, _traceback):
            exceptions.append(str(error))
            report(error)

        with patch('sys.excepthook', side_effect=capture):
            # The report enumerates the shared submenu before the window sequence.
            check_view_menu(w.application_menus[2])
            menu_data(w.application_menus[2])
            gc.collect()
            code, result = self.run_steps(windows, policy='weiter')
            self.assertEqual(code, 0, [step.get('fehler') for step in result['schritte'] if not step['ok']])
        self.assertEqual(exceptions, [])

    def test_setup_plan_handles_a_missing_program_selection(self):
        from document_search.testlauf import load_plan

        self.window.layout_settings.setValue('setup/programs', None)
        steps = load_plan(PLAN)['schritte'][79:85]
        code, result = self.run_steps(steps, policy='weiter')
        self.assertEqual(code, 0, [step.get('fehler') for step in result['schritte']])
        self.assertTrue(all(step['messwerte']['schritt_zustaende']['Programme'] == 'offen'
                            for step in result['schritte']))

    def test_startup_and_normal_completion_ignore_stored_extensions(self):
        from document_search.ui.main_window import MainWindow
        from document_search.testlauf import make_service
        from document_search.testlauf_report import RunReport
        from tests.fakes import MemoryStore

        original = self.window
        config = replace(self.config, history_enabled=True)
        query, filters = NasQuery(text='synthetic'), ResultFilters(extensions='d, oc')
        original.search_history.enabled = True
        history_query = NasQuery(text='history example')
        original.search_history.add_query(history_query, filters)
        original.saved_store.save_query('Gespeicherte Suche', query, filters)
        service = make_service(config, RunReport(), transport_factory=lambda: self.backend, store=MemoryStore())
        restarted = MainWindow(config, original.settings_store, service=service, demo=True)
        try:
            self.assertEqual(restarted.filters.extensions.text(), '')
            self.assertEqual(restarted.filters.values(), ResultFilters())
            for suggestion in (history_query, query):
                with self.subTest(suggestion=suggestion.text):
                    restarted.search_input.setText(suggestion.text)
                    restarted.refresh_suggestions()
                    index = restarted.completer.completionModel().index(0, 0)
                    self.assertTrue(index.isValid())
                    restarted.accept_suggestion(index)
                    self.assertEqual(restarted.filters.extensions.text(), '')
                    self.assertEqual(restarted.filters.values(), ResultFilters())
            restarted.load_saved_search(restarted.saved_store.load()['Gespeicherte Suche'])
            self.assertEqual(restarted.filters.values().extensions, 'd, oc')
        finally:
            restarted.close()
            QTest.qWait(150)

    def test_document_controls_fit_at_small_main_window_sizes(self):
        from document_search.preview.reader import Preview
        from document_search.search.models import SearchHit
        from document_search.self_test import portable_pdf

        w = self.window
        w.preview_button.setChecked(True)
        pane = w.preview
        pane.show_details(SearchHit('synthetic.pdf', '/synthetic.pdf', '', False, extension='pdf'), None, '')
        pane.show_preview(Preview('pdf', portable_pdf()), 'synthetic.pdf')
        for width in (760, 640):
            for height in (800, 560):
                with self.subTest(width=width, height=height):
                    w.resize(width, height)
                    # Teil M11: Ursache der Ausfälle war der Messzeitpunkt. Nach dem
                    # Verkleinern laufen Splitter, Vorschaukopf und Werkzeugleiste in
                    # mehreren Layout-Durchläufen nach; unter Last reichten feste 100 ms
                    # nicht (Knopf noch an der Stelle der breiteren Leiste). Gemessen wird,
                    # sobald sich die Geometrie zweimal nacheinander nicht mehr ändert.
                    previous = None
                    for _ in range(40):
                        QTest.qWait(50)
                        snapshot = (pane.toolbar.geometry(), tuple(
                            control.geometry() for control in (pane.tools.folder_button.arrow, pane.zoom, pane.match_next)))
                        if snapshot == previous:
                            break
                        previous = snapshot
                    self.assertEqual(pane.toolbar.x(), pane.pane_header.layout().contentsMargins().left())
                    for control in (pane.tools.folder_button.arrow, pane.zoom, pane.match_next):
                        self.assertTrue(control.isVisibleTo(pane))
                        rect = control.rect().translated(control.mapTo(pane.toolbar, QPoint()))
                        self.assertTrue(pane.toolbar.rect().contains(rect), (pane.toolbar.rect(), rect))


class ExtensionEditingTests(unittest.TestCase):
    setUpClass = classmethod(fixture.UiScenarioTests.setUpClass.__func__)

    def test_facet_update_during_fast_typing_does_not_restore_a_partial_ending(self):
        panel = ResultFilterPanel(None)
        self.addCleanup(panel.close)
        facets = dict(categories={'documents': 3}, extensions={'doc': 3}, shares={})
        QTest.keyClicks(panel.extensions, 'doc')
        QTest.qWait(450)
        self.assertEqual(panel.current.extensions, 'doc')

        panel.restore(ResultFilters())
        QTest.keyClicks(panel.extensions, 'd')
        QTest.qWait(450)
        panel.set_facets(facets)
        QTest.keyClicks(panel.extensions, 'o')
        panel.set_facets(facets)
        QTest.keyClicks(panel.extensions, 'c')
        QTest.qWait(450)
        self.assertEqual(panel.extensions.text(), 'doc')
        self.assertEqual(panel.current.extensions, 'doc')
