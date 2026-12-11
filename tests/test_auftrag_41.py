"""Acceptance integration for the bundled 0.43.0 changes."""
import unittest

from tests import test_nacharbeit_0421 as setup


class RoadmapAcceptanceTests(unittest.TestCase):
    setUpClass = classmethod(setup.MaintenanceTests.setUpClass.__func__)
    setUp = setup.MaintenanceTests.setUp
    tearDown = setup.MaintenanceTests.tearDown
    _fixture_teardown = setup.MaintenanceTests._fixture_teardown
    run_steps = setup.MaintenanceTests.run_steps

    def test_character_map_repair_uses_production_ocr_flow(self):
        code, report = self.run_steps([dict(aktion='ocr_zeichenzuordnung')], timeout_s=85)
        step = report['schritte'][0]
        self.assertEqual(code, 0, step.get('fehler'))
        if step.get('uebersprungen'):
            self.skipTest(step['messwerte']['grund'])
        cases = step['messwerte']['faelle']
        self.assertEqual(len(cases), 7)
        self.assertEqual(cases['gemischt']['textebene'], [2])
        for name, measurements in cases.items():
            with self.subTest(name=name):
                self.assertEqual(measurements['repariert'], [1])
                self.assertEqual(measurements['zeichenabweichung'], {'1': 0.0})


    def test_224_then_225_restores_split_after_unreadable_pdf(self):
        code, report = self.run_steps([
            dict(aktion='oberflaeche', bereich='pdf_pruefung', vorschau=True, unlesbarer_text=True,
                 ablageformular=True, markierungskopf=True),
            *[dict(aktion='oberflaeche', bereich='pdf_pruefung', vorschau=False, markierungskopf=True)] * 3,
        ], timeout_s=85)
        self.assertEqual(code, 0, [step.get('fehler') for step in report['schritte']])
        values = report['schritte'][1]['messwerte']
        self.assertIn('audit-preview/pdf-display', values['vorgaenger_layout'])
        self.assertIn('audit/result-height', values['vorgaenger_layout'])
        for step in report['schritte'][1:]:
            self.assertTrue(all(value == 0 for value in step['messwerte']['teilung_delta_bildschirmpixel'].values()))

    def test_vocabulary_plan_uses_production_planner_and_panel(self):
        code, report = self.run_steps([dict(aktion='woerterbuch_vorschlaege')])
        self.assertEqual(code, 0, report['schritte'][0].get('fehler'))
        values = report['schritte'][0]['messwerte']
        self.assertEqual(values['sprache_team'], 'de')
        self.assertTrue(values['gruppen_eingeklappt'])


    def test_open_thesaurus_leaves_german_synonyms_unchecked_with_spelling_sources(self):
        code, report = self.run_steps([dict(aktion='openthesaurus_synonyme')])
        self.assertEqual(code, 0, report['schritte'][0].get('fehler'))

    def test_original_page_is_visible_while_vocabulary_is_pending(self):
        from time import monotonic
        from unittest.mock import patch

        from PySide6.QtTest import QTest
        from document_search.api.client import SEARCH_API

        window = self.window
        flow = window.search_flow_part
        with patch.object(flow.related, 'request_vocabulary', return_value=True):
            window.expand_check.setChecked(True)
            window.search_input.setText('Rechnung')
            flow.start_search()
            until = monotonic() + 3
            while window.proxy.visible_hits == 0 and monotonic() < until:
                QTest.qWait(10)
            self.assertGreaterEqual(window.proxy.visible_hits, 1)
            # Teil M2: keine zusätzlichen Suchen je ähnlichem Begriff mehr.
            self.assertEqual([variant.query.text for variant in flow.search_progress.search_variants],
                             ['Rechnung'])
            calls = [call for call in self.backend.calls if call['api'] == SEARCH_API]
            self.assertEqual(calls[0]['keyword'], '"Rechnung"')

    def test_spelling_actions_run_the_intended_search(self):
        code, report = self.run_steps([dict(aktion='rechtschreibkorrektur')])
        self.assertEqual(code, 0, report['schritte'][0].get('fehler'))

    def test_typing_and_meaning_groups(self):
        code, report = self.run_steps([dict(aktion='suchfeld_tippen'), dict(aktion='bedeutungsgruppen')])
        self.assertEqual(code, 0, [step.get('fehler') for step in report['schritte']])
        self.assertEqual(len(report['schritte'][0]['messwerte']['tasten_ms']), 8)
        groups = report['schritte'][1]['messwerte']['bedeutungsgruppen']
        self.assertTrue(any('Beleg' in group for group in groups))
        self.assertTrue(report['schritte'][1]['messwerte']['gespeicherte_wahl'])

    def test_three_thousand_hits_append_without_reprojection(self):
        code, report = self.run_steps(
            [dict(aktion='treffer_nachladen_3000', suchleiste_neu_gemessen_hoechstens=3)], timeout_s=35)
        self.assertEqual(code, 0, report['schritte'][0].get('fehler'))
        measured = report['schritte'][0]['messwerte']
        self.assertEqual(measured['projektionen'], 0)
        self.assertEqual(measured['treffer'], 3000)
        self.assertLessEqual(measured['suchleiste_neu_gemessen'], 3)


    def test_cancel_during_result_paint_clears_cells_and_tolerates_invalid_indexes(self):
        from PySide6.QtCore import QEvent, QModelIndex, QObject, Qt
        from PySide6.QtTest import QTest
        from document_search.search.models import SearchHit

        window = self.window
        table = window.table
        model = window.model
        proxy = window.proxy
        window.set_result_view('compact', save=False)
        window.show()
        QTest.qWait(50)
        model.append_rows([(SearchHit('synthetic.pdf', '/synthetic.pdf', '', False), None)])
        self.assertTrue(model._cell_values)
        proxy.begin_splitter_cache()
        self.assertEqual(proxy.index(0, 0).data(), 'synthetic.pdf')
        window.search_flow_part.search_progress.loading = True
        responses = []

        class CancelOnPaint(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.Paint and not responses:
                    window.cancel_search()
                    responses.append((not model._cell_values, not proxy._splitter_data_cache,
                                      proxy.data(QModelIndex()), model.row_data(0, -1, Qt.ItemDataRole.DisplayRole),
                                      model.row_data(0, model.columnCount(), Qt.ItemDataRole.DisplayRole)))
                return False

        observer = CancelOnPaint(table)
        table.viewport().installEventFilter(observer)
        table.viewport().repaint()
        table.viewport().removeEventFilter(observer)
        proxy.end_splitter_cache()
        self.assertEqual(responses, [(True, True, None, None, None)])
        self.assertTrue(window.search_aborted)
        self.assertEqual(proxy.index(0, 0).data(), 'synthetic.pdf')

    def test_dictionary_programs_checks_synthetic_pairs_and_update_states(self):
        code, report = self.run_steps([dict(aktion='woerterbuch_programme')], timeout_s=35)
        self.assertEqual(code, 0, report['schritte'][0].get('fehler'))


    def test_sorted_group_insert_preserves_prior_rows_and_matches_projection(self):
        from unittest.mock import patch

        from PySide6.QtCore import Qt
        from document_search.search.models import SearchHit
        from document_search.ui.results_model import ResultsModel, ResultsProxy, SORT_ROLE

        model = ResultsModel()
        proxy = ResultsProxy()
        proxy.setSourceModel(model)
        proxy.set_sections(True)
        proxy.setSortRole(SORT_ROLE)
        proxy.sort(0, Qt.SortOrder.DescendingOrder)

        def rows(values):
            return [(SearchHit(name, f'/Synthetisch/{name}', '', False, source=source), None)
                    for name, source in values]

        model.append_rows(rows([('B', 'universal'), ('D', 'drive'), ('D', 'universal')]))
        with patch.object(proxy, 'projection', wraps=proxy.projection) as project:
            model.append_rows(rows([('E', 'universal'), ('A', 'drive'), ('C', 'universal'), ('C', 'drive')]))
            project.assert_not_called()
        expected, counts = proxy.projection()
        self.assertEqual(proxy.entries, expected)
        self.assertEqual(proxy.filtered_counts, counts)
        for position, row in enumerate(expected):
            if isinstance(row, int):
                self.assertEqual(proxy.mapFromSource(model.index(row, 0)).row(), position)
