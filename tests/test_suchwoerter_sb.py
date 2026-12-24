"""Teil S-b (Entwurf suchwoerter-0452e, suchknopf-0453b): Plan-0480-Schritte und Regeln.

Die Schritte laufen wie im Testlauf mit erzeugtem Wörterbuch und gestelltem Suchdienst; ohne
libhunspell gibt es keine Prüfung, dann überspringt das Modul die Schritte mit Prüfung.
"""
import json
from pathlib import Path
import unittest

from tests.vocabulary_fixture import VocabularyDirectory

from tests.test_nachtrag_42_r import window_runner
from document_search.i18n import using_region

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / 'tests/fixtures/pruefplaene/0480-suchwoerter-bedienung.json'


def needs_hunspell(case):
    from document_search.search import hunspell
    if hunspell.library() is None:
        case.skipTest('libhunspell fehlt')


class PlanStepTests(unittest.TestCase):
    """Jeder Schritt aus Plan 0480 (außer Aufbau und echt_*) grün mit den Werten des Plans."""

    def run_steps(self, action):
        from document_search import testlauf_suchwoerter as steps
        from document_search.testlauf_actions import SUCHWOERTER_STEPS

        needs_hunspell(self)
        results = []
        for step in json.loads(PLAN.read_text(encoding='utf-8'))['schritte']:
            if step['aktion'] != action:
                continue
            runner = window_runner(self)
            runner.window.show()
            self.addCleanup(runner.window.close)
            results.append(getattr(steps, SUCHWOERTER_STEPS[action])(runner, step))
        self.assertTrue(results, action)
        return results

    def test_replace_in_field(self):
        typed, cursor, enter = self.run_steps('suchwoerter_ersetzen')
        self.assertEqual(typed['feld'], 'qy zor reifn Rechnung ')
        self.assertEqual(typed['gepunktet'], [('Rechnung', 'rechung')])
        self.assertEqual(set(typed['zurueck'].values()), {'qy zor reifn rechung '})
        # Runde S-b3 (2): zurückgeholt bleibt wellig mit Menü, „wie getippt“ vorgewählt, nicht neu ersetzt.
        for way, after in typed['nach_zurueck'].items():
            with self.subTest(way=way):
                self.assertEqual((after['wellig'], after['art'], after['gewaehlt'], after['nicht_erneut_ersetzt']),
                                 (True, 'typo', 'rechung', True), after)
        self.assertEqual((cursor['feld_mit_cursor'], cursor['feld_fokus_weg']), ('rechung', 'Rechnung'))
        self.assertLessEqual(enter['gewartet_ms'], 400)

    def test_meant_choice(self):
        reifn, typed = self.run_steps('suchwoerter_gemeint')
        self.assertEqual(reifn['feld'], 'qy zor Reifen Rechnung ')
        self.assertTrue(reifn['menue_offen'])
        self.assertEqual(typed['feld_danach'], 'rechung ')

    def test_menu_first_meaning_and_timing(self):
        (values,) = self.run_steps('suchwoerter_menue')
        self.assertLessEqual(len(values['woerterbuch']), 4)
        self.assertLessEqual(len(values['uebersetzungen']), 2)
        self.assertEqual(values['plus'], '+2')
        self.assertTrue(values['fenster']['offen'])

    def test_did_you_mean(self):
        with_hits, without, filtered = self.run_steps('meinten_sie')
        # Entwurf 0452g: mit Treffern kein Hinweis; ohne Treffer Frage, Knopf, Anmerkung (EmptyState).
        self.assertEqual(with_hits['hinweis'], dict(ueber_liste='', leer=''))
        self.assertIn('reifn', with_hits['wellig'])
        self.assertEqual(without['hinweis']['leer'], 'Did you mean Reifen Or choose the words individually in the line.')
        self.assertEqual((without['knopf'], without['knopf_baustein']), ('Reifen', 'Button'))
        self.assertIn('Reifen', without['neu_gesucht'])
        self.assertEqual(filtered['hinweis'], dict(ueber_liste='', leer=''))

    def test_terms_window_keeps_the_word(self):
        (values,) = self.run_steps('begriffe_fenster')
        for name in ('geoeffnet', 'nach_dictionary_changed', 'nach_speicher'):
            with self.subTest(name=name):
                state = values[name]
                self.assertEqual((state['rechts'].casefold(), str(state['links']).casefold()), ('rechnung', 'rechnung'), state)
        self.assertEqual(values['geoeffnet']['filter'], 1 if values['wort_bearbeitet'] else 0)

    def test_setup_hint(self):
        (values,) = self.run_steps('rechtschreibung_einrichtung')
        self.assertEqual(values['weg'], 'vorlaeufig')
        self.assertFalse(values['von_selbst'])

    def test_chips(self):
        for values in self.run_steps('suchfilter_chips'):
            self.assertEqual(len(values['chips']), 2)
            self.assertEqual(values['abgeschnitten'], [])

    def test_paging(self):
        (values,) = self.run_steps('suchknopf_nachladen')
        self.assertEqual(values['waehrend']['knopf'], 'Cancel')
        self.assertEqual(values['waehrend']['zeile_unter_suchleiste'], '')
        self.assertIn('Loading stopped', values['angehalten']['fusszeile'])
        self.assertTrue(values['angehalten']['fortsetzen'])
        self.assertFalse(values['fertig']['fortschritt'])
        # Auftrag 44 Runde 2 (1): „Details“ bleibt beim Laden trotz anderem Zustandstext; rechts Leistenabstand.
        self.assertNotEqual(values['zaehlung']['fusszeile'], values['zaehlung']['danach'])
        self.assertEqual(len(set(values['details_x_laden'])), 1)
        from document_search.ui.kit import tokens
        for state in ('waehrend', 'angehalten', 'fertig'):
            self.assertIn(values[state]['details_abstand_rechts'], (None, tokens.SPACE_S))
        self.assertIn('Search canceled', values['vor_erster_seite'])
        # Runde S-b3 (4): während der Zählung „counting …“, danach die Zahl.
        self.assertEqual(values['zaehlung']['zustand'], 'pending')
        self.assertIn('Universal Search: counting …', values['zaehlung']['fusszeile'])
        self.assertIn('Universal Search: 150 file(s)', values['zaehlung']['danach'])
        # Runde S-b1 (2): 20 Seiten ohne Pause, Zeichenzeit unabhängig von der Zeilenzahl.
        fast = values['schnell']
        self.assertEqual(fast['treffer'], 20 * 50)
        self.assertLessEqual(fast['groesste_luecke_ms'], 100, fast)
        self.assertLessEqual(fast['neuzeichnungen'], fast['dauer_ms'] / 100 + 2, fast)
        paint = values['zeichnen_ms']
        self.assertEqual((paint['zeilen_200'], paint['zeilen_2000']), (200, 2000))
        self.assertLessEqual(paint['2000'], paint['200'] + 10, paint)
        self.assertEqual(values['ui_stall_ms'], [])

    def test_remembered_text(self):
        (values,) = self.run_steps('gemerkte_suche_text')
        self.assertEqual(values['verlauf_text'], 'qy zor reifn Rechnung')
        self.assertEqual(values['zusaetze'], [['Rechnung', ['Rechnung', 'rechung']]])

    def test_plan_0480_is_valid(self):
        from document_search.testlauf import validate_plan
        validate_plan(json.loads(PLAN.read_text(encoding='utf-8'))['schritte'])


class RuleTests(unittest.TestCase):
    def setUp(self):
        needs_hunspell(self)
        from dataclasses import replace
        from document_search.testlauf_vocabulary import MEANT_WORDS, fixture

        self.runner = window_runner(self)
        window = self.runner.window
        runtime = window._runtime
        runtime.dictionary = fixture(self.runner.directory / 'wb', extra=MEANT_WORDS)
        runtime.dictionary.sources_ready = True
        runtime.config = replace(runtime.config, spelling_enabled=True, suggest_few=False)
        self.window, self.flow, self.field = window, window.search_flow_part.related, window.search_input

    def type(self, text):
        from document_search.testlauf_suchwoerter import type_slowly
        self.field.setFocus()
        type_slowly(self.field, text)

    def wait(self, predicate):
        from tests.test_ui import UiTests
        UiTests.wait(self, predicate)

    def test_own_words_and_term_store_are_never_replaced(self):
        store = self.window._runtime.related
        store.add_word('rechung')
        self.type('rechung ')
        self.wait(lambda: self.flow.word_result('rechung') is not None or self.flow.word_results() == {})
        self.flow.offer_replacements(final=True)
        self.assertEqual(self.field.text(), 'rechung ')
        store.remove_word('rechung')

    def test_remembered_as_typed_is_protected(self):
        store = self.window._runtime.related
        store.choose('rechung', 'rechung', True)
        self.type('rechung ')
        self.wait(lambda: self.flow.word_result('rechung') is not None)
        self.flow.offer_replacements(final=True)
        self.assertEqual(self.field.text(), 'rechung ')

    def test_late_result_after_search_is_only_offered(self):
        from types import SimpleNamespace
        from document_search.search.nas_query import NasQuery

        self.field.setText('rechung')
        self.flow.controls.search_state.active = SimpleNamespace(query=NasQuery(text='rechung'))
        self.flow.check_words('rechung', ['rechung'], trigger='suchstart')
        self.wait(lambda: self.flow.word_result('rechung') is not None)
        self.flow.offer_replacements(final=True)
        self.assertEqual(self.field.text(), 'rechung')
        self.assertEqual(self.field.marks(), [(0, 7)])

    def test_s8_orders_terms_by_frequency_with_choices_first(self):
        from unittest import mock
        from document_search.search.expansion import SearchVariant
        from document_search.search.nas_query import NasQuery

        dictionary = self.window._runtime.dictionary
        dictionary._frequencies = {('selten', 'de'): 1, ('haeufig', 'de'): 900, ('mittel', 'de'): 50,
                                   ('pur', 'de'): 0, ('sauber', 'de'): 2}
        # Auftrag 44 O3 (4): das Menü liest die Gruppen aus ``term_groups`` (Wörterbuch), nicht aus den Varianten.
        senses = mock.patch.object(dictionary, 'synonym_senses', lambda word, data=None:
                                   [['selten', 'pur', 'sauber'], ['mittel', 'haeufig']] if word == 'Wort' else [])
        senses.start()
        self.addCleanup(senses.stop)
        planned = NasQuery(text='Wort', expand=True)
        self.flow.word_variants = ('Wort', (SearchVariant(planned, ('Wort',)),))
        groups = self.flow.related_groups('Wort')
        self.assertEqual(groups[0][1], ['haeufig', 'mittel'], 'häufigere Bedeutung zuerst, darin nach Häufigkeit')
        self.assertEqual(groups[1][1], ['sauber', 'selten', 'pur'])
        self.window._runtime.related.choose('Wort', 'pur', True)
        self.assertEqual(self.flow.related_groups('Wort')[1][1][0], 'pur', 'gemerkte Wahl geht vor')


class CountTextTests(unittest.TestCase):
    """Runde S-b3 (4): „file count unknown“ nur nach Fehler oder Zeitüberschreitung."""

    def test_footer_text_follows_the_count_state(self):
        self.enterContext(using_region("de_DE"))
        from document_search.search.count_presentation import CountPresentation

        def text(state, loading=True, native=None):
            summary = CountPresentation(files=3, folders=0, visible=3, count_state=state, loading=loading,
                                        native_file=native).summary()
            return summary.split(' · ')[2]

        self.assertEqual(text('pending'), 'Universal Search: counting …')
        self.assertEqual(text('not_requested'), 'Universal Search: counting …')
        self.assertEqual(text('unavailable'), 'Universal Search: file count unknown')
        self.assertEqual(text('unavailable', loading=False), 'Universal Search: file count unknown')
        self.assertEqual(text('not_requested', loading=False), 'Universal Search: file count unknown')
        self.assertEqual(text('confirmed', native=1234), 'Universal Search: 1.234 file(s)')


class TermsWindowTests(unittest.TestCase):
    """Runde S-b3 (3): Wortliste mit kleinen Schlüsseln, Menü übergibt „Rechnung“, „Impfung“ bearbeitet."""

    def test_word_is_selected_case_insensitively_and_kept_on_refresh(self):
        from pathlib import Path
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from document_search.search.related_terms import TermsStore
        from document_search.ui.terms_dialog import TermsDialog

        self.app = QApplication.instance() or QApplication([])
        folder = VocabularyDirectory()
        self.addCleanup(folder.cleanup)
        store = TermsStore(Path(folder.name) / 'begriffe.json')
        store.entries['impfung'] = dict(word='Impfung', added=['Spritze'], excluded=[])
        from document_search.testlauf_vocabulary import MEANT_WORDS, fixture

        dictionary = fixture(Path(folder.name) / 'wb', extra=MEANT_WORDS)
        dictionary.background = False
        dictionary.ensure_loaded()
        # Schlüssel klein wie im echten Thesaurus (related_terms.py, Liste links).
        dictionary.lookup = {'impfung': ['Spritze'], 'rechnung': ['Beleg'], 'urlaub': ['Ferien']}
        dialog = TermsDialog(store, dictionary)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.filter.currentIndex(), 1, 'Ausgang: Filter „Bearbeitet“, erste Zeile „Impfung“')
        dialog.show_word('Rechnung')

        def chosen():
            return dialog.current_word, dialog.list.currentIndex().data(Qt.ItemDataRole.UserRole), dialog.filter.currentIndex()

        self.assertEqual(chosen(), ('Rechnung', 'rechnung', 0))
        dialog.refresh()  # wie dictionary_changed
        self.assertEqual(chosen(), ('Rechnung', 'rechnung', 0))
        store.changed.emit()
        self.assertEqual(chosen(), ('Rechnung', 'rechnung', 0))
        self.assertEqual(dialog.word_key('RECHNUNG'), 'rechnung')
        self.assertEqual(dialog.word_key('Unbekannt'), '')


class PaintCostTests(unittest.TestCase):
    """Runde S-b1 (2): Zeichnen der Trefferliste ohne langsame Attributsuche am QObject."""

    def test_paint_path_reads_no_missing_attribute(self):
        from PySide6.QtWidgets import QApplication
        from document_search.ui.results_model import ResultsModel, ResultsProxy

        QApplication.instance() or QApplication([])
        proxy, model = ResultsProxy(), ResultsModel()
        # Fehlt ein Attribut, läuft getattr(..., None) am QObject durch PySides langsame Suche
        # (je Zelle und Rolle beim Zeichnen); deshalb von Anfang an gesetzt bzw. über vars gelesen.
        self.assertIn('_splitter_data_cache', vars(proxy))
        source = (ROOT / 'document_search/ui/results_model.py').read_text(encoding='utf-8')
        self.assertNotIn("getattr(self,'_splitter_data_cache'", source)
        self.assertNotIn("getattr(self, 'accounts'", source)
        self.assertNotIn('getattr(self, "labels"', source)
        painting = (ROOT / 'document_search/ui/exceptions.py').read_text(encoding='utf-8')
        self.assertNotIn("getattr(QApplication.instance(),'_splitter_frame'", painting)
        self.assertEqual(model.row_data(0, 0, 0), None)

    def test_pages_in_quick_succession_are_presented_together(self):
        from types import SimpleNamespace
        from PySide6.QtWidgets import QApplication, QTableView, QWidget
        from document_search.ui.main import search_paging

        self.app = QApplication.instance() or QApplication([])
        parent, table = QWidget(), QTableView()
        calls = []
        paging = search_paging.SearchPaging.__new__(search_paging.SearchPaging)
        paging.controls = SimpleNamespace(table=table, dialog_parent=parent)
        paging.refresh_facets = lambda *, coalesce: calls.append('facets' if coalesce else 'sofort')
        paging.update_load_controls = lambda: calls.append('load')
        paging.present_page()
        self.assertEqual(calls, ['facets', 'load'], 'erste Seite sofort')
        for _ in range(5):
            paging.present_page()
        self.assertEqual(calls, ['facets', 'load'], 'weitere Seiten innerhalb von 100 ms warten')
        self.assertFalse(table.viewport().updatesEnabled())
        from tests.test_ui import UiTests
        UiTests.wait(self, lambda: len(calls) == 4)
        self.assertTrue(table.viewport().updatesEnabled())
        self.assertEqual(calls, ['facets', 'load'] * 2, 'einmal nachgeholt')
        paging._presented_at = 0
        paging.present_page(update_controls=False)
        self.assertEqual(calls, ['facets', 'load'] * 2 + ['facets'],
                         'Fußzeile wartet auf die Entscheidung über die nächste Seite')


if __name__ == '__main__':
    unittest.main()
