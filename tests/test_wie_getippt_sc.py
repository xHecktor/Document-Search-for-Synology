"""Teil S-c (Entwurf suchwoerter-0452e H, Legende 1 und 7): Plan-0481-Schritte und Regeln.

Die Schritte laufen wie im Testlauf mit erzeugtem Wörterbuch und gestelltem Suchdienst, der je Wort
„liefert“ oder „liefert nicht“ meldet (keine NAS); ohne libhunspell gibt es keine Prüfung, dann
überspringt das Modul die Schritte mit Prüfung.
"""
import json
from pathlib import Path
import unittest

from tests.test_nachtrag_42_r import window_runner
from tests.test_suchwoerter_sb import needs_hunspell

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / 'tests/fixtures/pruefplaene/0481-wie-getippt.json'
SENTENCE = '„rechung“ findet Dateien, „Rechnung“ keine.'


def plan_steps(action, **match):
    return [step for step in json.loads(PLAN.read_text(encoding='utf-8'))['schritte']
            if step['aktion'] == action and all(step.get(key) == value for key, value in match.items())]


class PlanStepTests(unittest.TestCase):
    """Jeder Schritt aus Plan 0481 (außer Aufbau und echt_*) grün mit den Werten des Plans."""

    def run_step(self, step):
        from document_search import testlauf_suchwoerter, testlauf_wie_getippt
        from document_search.testlauf_actions import SUCHWOERTER_STEPS, WIE_GETIPPT_STEPS

        needs_hunspell(self)
        runner = window_runner(self)
        runner.window.show()
        self.addCleanup(runner.window.close)
        action = step['aktion']
        if action in WIE_GETIPPT_STEPS:
            return getattr(testlauf_wie_getippt, WIE_GETIPPT_STEPS[action])(runner, step)
        return getattr(testlauf_suchwoerter, SUCHWOERTER_STEPS[action])(runner, step)

    def offer(self, case):
        (step,) = plan_steps('wie_getippt_angebot', fall=case, ohne_proben=None)
        return self.run_step(step)

    def test_offer_with_hits(self):
        values = self.offer('angebot')
        self.assertEqual((values['proben'], values['proben_size'], values['eigene_query_id']), (2, [1], True))
        self.assertGreaterEqual(values['start_nach_erster_seite_ms'], 0)
        self.assertIn(('Rechnung', 'typo', '+1'), values['zeile'])
        self.assertEqual(values['zeile_tooltip'], SENTENCE)
        self.assertEqual(values['band'], [])
        self.assertEqual(values['meinten_sie'], [])
        self.assertEqual(values['menue_unterueberschriften'][:2], [SENTENCE, 'Gemeint'])
        menu = values['menue']
        self.assertIn('Rechnung\tfindet nichts', menu)
        self.assertEqual(menu[menu.index('rechung\tfindet Dateien') + 1], 'Wie getippt nehmen')

    def test_click_takes_the_typed_word(self):
        values = self.offer('klick')
        self.assertEqual(values['feld'], 'angebot rechung')
        self.assertFalse(values['markierung'])
        self.assertIn('rechung', values['eigene_woerter'])
        self.assertEqual(values['neu_gesucht'], 'angebot rechung')
        self.assertFalse(values['angebot_danach'])
        self.assertEqual((values['erneut_feld'], values['erneut_wellig']), ('rechung ', []))

    def test_no_offer_when_both_or_only_the_correction_deliver(self):
        for case in ('beide_liefern', 'getippt_leer'):
            with self.subTest(case=case):
                values = self.offer(case)
                self.assertEqual((values['ergebnis'], values['angebote'], values['proben']), ('kein_angebot', [], 2))

    def test_offer_without_hits_in_the_empty_area(self):
        values = self.offer('ohne_treffer')
        self.assertEqual(values['zweite_suche'], 'angebot Rechnung')
        self.assertEqual((values['satz'], values['knopf'], values['knopf_hervorgehoben']),
                         (SENTENCE, 'Wie getippt nehmen', True))
        self.assertEqual(values['feld_nach_klick'], 'angebot rechung')
        self.assertIn('rechung', values['eigene_woerter'])

    def test_unchecking_also_search_is_isolated_between_steps(self):
        from unittest.mock import patch

        from document_search.testlauf_wie_getippt import offer_step

        needs_hunspell(self)
        runner = window_runner(self)
        runner.window.show()
        self.addCleanup(runner.window.close)
        (step,) = plan_steps('wie_getippt_angebot', fall='trefferfilter_vorrang')
        # Suppress the late refresh that can make the menu commit an unchanged checkbox.
        with patch.object(runner.window.search_flow_part.related, 'refresh_open_menu'):
            for _ in range(2):
                values = offer_step(runner, step)
                self.assertEqual(values['zweite_suche'], 'angebot Rechnung')
        self.assertFalse(hasattr(runner.window.search_bar, 'auto_rejected'))

    def test_probe_count_without_spelling_queries(self):
        # Runde A, Punkt 3 (Gesamttestlauf 06.12., 0481): mit S-d an (wie im Testlauf, hier sonst aus) fragen die
        # Schreibweisen mit ``s…`` je eine Seite ab; gezählt werden nur die Proben ``p…`` aus S-c.
        from document_search import testlauf_wie_getippt

        original = testlauf_wie_getippt.typed_session

        def with_name_spellings(runner, *args, **kwargs):
            runner.window.search_flow_part.related.__dict__.pop('name_spellings_enabled', None)
            return original(runner, *args, **kwargs)

        testlauf_wie_getippt.typed_session = with_name_spellings
        self.addCleanup(setattr, testlauf_wie_getippt, 'typed_session', original)
        for case, probes in (('angebot', 2), ('selbst_gewaehlt', 0), ('ohne_treffer', 2)):
            with self.subTest(case=case):
                values = self.offer(case)
                self.assertEqual(values['proben'], probes)
                self.assertTrue(all(query_id.startswith('p') for query_id in values['query_ids']))
                self.assertGreater(values['schreibweisen_abfragen'], 0)

    def test_self_chosen_word_is_not_probed(self):
        values = self.offer('selbst_gewaehlt')
        self.assertEqual(values['gewaehlt'], 'angebot Reifen')
        self.assertEqual((values['proben'], values['ergebnis'], values['angebote']), (0, None, []))

    def test_probe_error_and_changed_text(self):
        failed = self.offer('probe_fehler')
        self.assertEqual((failed['ergebnis'], failed['angebote'], failed['meldung'], failed['modal']),
                         ('probe_fehler', [], '', False))
        changed = self.offer('text_geaendert')
        self.assertEqual((changed['ergebnis'], changed['verworfen'], changed['angebote']), ('text_geaendert', True, []))

    def test_result_filters_take_precedence(self):
        values = self.offer('trefferfilter_vorrang')
        self.assertEqual(values['hinweis'], dict(ueber_liste='', leer=''))
        self.assertIn('Trefferfilter', values['leermeldung'])

    def test_no_new_probes_when_paging_sorting_or_filtering(self):
        values = self.offer('kein_neues_proben')
        self.assertEqual(values['weitere_proben'], 0)
        self.assertTrue(values['angebot_bleibt'])

    def test_paging_without_probes_for_comparison(self):
        """Runde S-c2: Schritt ``kein_neues_proben`` mit ``ohne_proben`` aus Plan 0481 – gleicher Ablauf
        und gleiche Seiten wie mit Proben, keine Probe, kein Angebot, Schalter danach wie vorher."""
        (with_probes,) = plan_steps('wie_getippt_angebot', fall='kein_neues_proben', ohne_proben=None)
        (step,) = plan_steps('wie_getippt_angebot', fall='kein_neues_proben', ohne_proben=True)
        compared = self.run_step(with_probes)
        values = self.run_step(step)
        self.assertEqual((values['ohne_proben'], values['proben'], values['angebote'], values['ergebnis']),
                         (True, 0, [], None))
        self.assertEqual(values['seiten'], compared['seiten'])
        self.assertEqual(values['danach'], compared['danach'])
        self.assertEqual(values['ui_stall_ms'], [])
        self.assertNotIn('ohne_proben', compared)
        self.assertGreater(compared['proben'], 0)

    def test_switch_restores_the_old_value(self):
        from types import SimpleNamespace

        from document_search.testlauf_wie_getippt import probes_switched
        from document_search.ui.main.search_typed import TypedOffers

        class Flow(TypedOffers):
            pass

        flow = Flow()
        with probes_switched(flow, False):
            self.assertFalse(flow.typed_probes_enabled)
        self.assertNotIn('typed_probes_enabled', flow.__dict__)
        self.assertTrue(flow.typed_probes_enabled)
        other = SimpleNamespace(typed_probes_enabled='alt')
        with self.assertRaises(RuntimeError), probes_switched(other, False):
            raise RuntimeError
        self.assertEqual(other.typed_probes_enabled, 'alt')

    def test_protection_after_restart(self):
        for step in plan_steps('wie_getippt_schutz'):
            with self.subTest(way=step['weg']):
                values = self.run_step(step)
                self.assertEqual(values['ersetzt'], step['ersetzt'], values)
                if not step['ersetzt']:
                    self.assertEqual((values['feld'], values['wellig'], values['suchanfrage']), ('rechung ', [], 'rechung'))

    def test_did_you_mean_button_is_primary(self):
        (step,) = plan_steps('meinten_sie', nach_wie_getippt=None, nach_gemerkt=None)
        values = self.run_step(step)
        self.assertEqual((values['knopf'], values['knopf_hervorgehoben']), ('Reifen', True))

    def test_did_you_mean_after_as_typed_in_this_search(self):
        """Runde S-c3 (1): „wie getippt“ unter „Gemeint“ gewählt, 0 Treffer → „Meinten Sie“ mit
        „Reifen“, Zeile ohne Wellenlinie; Klick wählt „Reifen“ und sucht neu."""
        (step,) = plan_steps('meinten_sie', nach_wie_getippt=True)
        values = self.run_step(step)
        self.assertEqual((values['knopf'], values['knopf_hervorgehoben'], values['zeile_wellig']), ('Reifen', True, False))
        self.assertEqual(values['suchanfrage'], 'reifn')
        self.assertEqual(values['wellig'], [])
        self.assertIn('Reifen', values['feld'])
        self.assertIn('Reifen', values['neu_gesucht'])

    def test_no_did_you_mean_for_a_remembered_word(self):
        (step,) = plan_steps('meinten_sie', nach_gemerkt=True)
        values = self.run_step(step)
        self.assertEqual((values['knopf'], values['hinweis']['leer'], values['zeile_wellig']), ('', '', False))

    def test_operator_commands_undo_in_one_step(self):
        """Runde S-c3 (2): Strg+Z nimmt jeden Befehl in einem Schritt zurück, Strg+Y wiederholt ihn."""
        (step,) = plan_steps('operator_rueckgaengig')
        values = self.run_step(step)
        after = {entry['befehl']: entry['danach'] for entry in values['befehle']}
        # Auftrag 44 Nacharbeit (5): Funktionsform, Platzhalter „Begriff“ (ohne Übersetzung „term“).
        from document_search.ui.search_bar import SearchBarTexts
        term = SearchBarTexts.tr('term', 'placeholder for an alternative word')
        self.assertEqual(after, {'Ausschließen (NOT)': 'angebot NICHT(rechnung)',
                                 'Alternative hinzufügen (OR)': f'angebot ODER(rechnung; {term})',
                                 'Als Phrase': 'angebot "rechnung"', 'Wortanfang (*)': 'angebot rechnung*'})
        for entry in values['befehle']:
            self.assertEqual((entry['strg_z'], entry['strg_y']), ('angebot rechnung', entry['danach']), entry)
        self.assertEqual(values['befehle'][1]['auswahl'], term)

    def test_whole_plan_in_one_window(self):
        """Wie im Testlauf: alle Schritte nacheinander im selben Fenster (Zustände bleiben nicht hängen)."""
        from document_search import testlauf_suchwoerter, testlauf_wie_getippt
        from document_search.testlauf_actions import SUCHWOERTER_STEPS, WIE_GETIPPT_STEPS

        needs_hunspell(self)
        runner = window_runner(self)
        runner.window.show()
        self.addCleanup(runner.window.close)
        store = runner.window._runtime.related
        own = dict(getattr(store, 'own_words', {}) or {})
        ran = []
        for step in json.loads(PLAN.read_text(encoding='utf-8'))['schritte']:
            action = step['aktion']
            if action in WIE_GETIPPT_STEPS and not action.startswith('echt_'):
                getattr(testlauf_wie_getippt, WIE_GETIPPT_STEPS[action])(runner, step)
            elif action in SUCHWOERTER_STEPS:
                getattr(testlauf_suchwoerter, SUCHWOERTER_STEPS[action])(runner, step)
            else:
                continue
            ran.append(action)
        self.assertEqual(len(ran), 19)
        self.assertIs(runner.window._runtime.related, store, 'Begriffsspeicher des Fensters zurück')
        self.assertEqual(dict(getattr(store, 'own_words', {}) or {}), own, 'keine Spuren in den eigenen Wörtern')

    def test_plan_0481_is_valid_and_loads(self):
        from document_search.testlauf import load_plan, validate_plan

        load_plan(PLAN)
        validate_plan(json.loads(PLAN.read_text(encoding='utf-8'))['schritte'])

    def test_every_plan_step_is_covered(self):
        from document_search.testlauf_actions import SUCHWOERTER_STEPS, WIE_GETIPPT_STEPS

        covered = {'rechtschreibung_aufbau', 'begriffe_unveraendert', 'echt_wie_getippt'}
        for step in json.loads(PLAN.read_text(encoding='utf-8'))['schritte']:
            self.assertTrue(step['aktion'] in covered or step['aktion'] in WIE_GETIPPT_STEPS
                            or step['aktion'] in SUCHWOERTER_STEPS, step)


class RealStepTests(unittest.TestCase):
    """Runde S-c1: ``echt_wie_getippt`` mit gestelltem Dienst statt NAS (Schritt 17 aus Plan 0481).

    Der Dienst meldet Fehler 1600 (``search_retry``) und Wartezeiten auf einen Platz (``nas_slot_wait``)
    so, wie es ``service.py`` und ``transport.py`` im Auftrag der Suche täten."""

    def run_real(self, *, retry_in=(), slot_wait_ms=0):
        """``retry_in``: wo ein Fehler 1600 gemeldet wird (``vergleich``: erste Seite des Laufs ohne
        Proben; ``probe``: jede Probe; ``nachladen``: Seiten ab der zweiten im Lauf mit Proben).
        ``slot_wait_ms``: Wartezeit auf einen Platz je Seite des Nachladens."""
        from document_search.diagnostics import event
        from document_search.testlauf_runde_0460g import _stage_search
        from document_search.testlauf_suchwoerter import PAGE
        from document_search.testlauf_wie_getippt import ProbeSearch, real_step, typed_session

        needs_hunspell(self)
        runner = window_runner(self)
        runner.window.show()
        self.addCleanup(runner.window.close)
        related = runner.window.search_flow_part.related

        class Staged(ProbeSearch):
            def search(self, keyword, mode, offset, cancelled, **options):
                probes = related.__dict__.get('typed_probes_enabled')
                if options.get('probe_only'):
                    if 'probe' in retry_in:
                        event('search_retry', offset=offset, code=1600, attempt=1, delay_seconds=0)
                elif not probes and offset == 0 and 'vergleich' in retry_in:
                    for attempt in (1, 2):
                        event('search_retry', offset=offset, code=1600, attempt=attempt, delay_seconds=0)
                elif probes and offset:
                    if slot_wait_ms:
                        event('nas_slot_wait', elapsed_ms=float(slot_wait_ms))
                    if 'nachladen' in retry_in:
                        event('search_retry', offset=offset, code=1600, attempt=1, delay_seconds=0)
                return super().search(keyword, mode, offset, cancelled, **options)

        (step,) = plan_steps('echt_wie_getippt', angebot=True)
        with typed_session(runner, 'echt', liefert=('urlaub',), hits=3 * PAGE) as session:
            staged = Staged(session['staged'].real, liefert=('urlaub',), dauer_ms=400, hits=3 * PAGE)
            _stage_search(runner.window.search_flow_part.runtime, staged)
            try:
                return real_step(runner, step), staged
            except AssertionError as exc:
                return str(exc), staged

    def test_1600_of_the_comparison_run_is_reported_but_not_counted(self):
        values, _ = self.run_real(retry_in=('vergleich',))
        self.assertIsInstance(values, dict, values)
        self.assertEqual((values['fehler_1600'], values['fehler_1600_vergleich']), (0, 2))
        self.assertTrue(values['hauptsuche_gleich'])

    def test_1600_of_the_run_with_probes_counts(self):
        for place in ('probe', 'nachladen'):
            with self.subTest(place=place):
                values, _ = self.run_real(retry_in=('vergleich', place))
                self.assertIsInstance(values, str)
                self.assertIn('Fehler 1600 im Lauf mit Proben', values)
                self.assertIn("'fehler_1600_vergleich': 2", values)

    def test_slot_wait_of_a_page_while_probes_run(self):
        values, staged = self.run_real(slot_wait_ms=300)
        self.assertIsInstance(values, dict, values)
        probes = [(probe['beginn'], probe['ende']) for probe in staged.probes]
        during = [page for page in staged.pages if page['offset']
                  and any(begin <= page['beginn'] <= end for begin, end in probes)]
        self.assertTrue(during, 'Nachladen während der Proben')
        self.assertTrue(values['platz_wartezeit_seiten_ms'])
        self.assertEqual({page['wartezeit_ms'] for page in values['platz_wartezeit_seiten_ms']}, {300.0})
        self.assertEqual((values['platz_wartezeit_seite_hoechstens_ms'], values['platz_wartezeit_grenze_ms']),
                         (300.0, 500))
        too_long, _ = self.run_real(slot_wait_ms=700)
        self.assertIsInstance(too_long, str)
        self.assertIn('Seite des Nachladens wartet während der Proben 700.0 ms auf einen Platz', too_long)

    def test_slot_waits_are_assigned_to_pages_and_probe_time(self):
        """Nur Aufträge ``fetch`` des Laufs, nur Wartezeiten, die in die Zeit der Proben fallen, Summe je
        Seite; Proben und Zählung (``native_counts``) zählen nicht als Seite."""
        from document_search.testlauf_wie_getippt import page_slot_waits, split_1600

        def start(request, kind):
            return dict(event='task_start', request=request, kind=kind)

        def wait(request, ms, at):
            return dict(event='nas_slot_wait', request=request, elapsed_ms=ms, zeit=at)

        records = [start(5, 'fetch'), start(6, 'fetch'), start(7, 'native_counts'), start(-3, 'typed_probe'),
                   wait(5, 200, 10.3), wait(5, 150, 10.6), wait(6, 900, 9.0), wait(6, 400, 11.2),
                   wait(7, 2100, 10.5), wait(-3, 800, 10.4), wait(9, 900, 10.5)]
        self.assertEqual(page_slot_waits(records, 10.0, 11.0),
                         [dict(request=5, wartezeit_ms=350.0), dict(request=6, wartezeit_ms=400.0)])

        retry = dict(event='search_retry', code=1600)
        records = [start(1, 'fetch'), dict(retry, request=1), start(2, 'fetch'), dict(retry, request=1),
                   dict(retry, request=2), dict(event='failure', code=1600, request=-4),
                   dict(event='failure', code=401, request=2)]
        own, comparison = split_1600(records, 2)
        self.assertEqual([record.get('request') for record in own], [2, -4])
        self.assertEqual([record.get('request') for record in comparison], [1, 1])


class RuleTests(unittest.TestCase):
    """Regeln ohne Oberfläche: Probe-Anfragen und Text des Angebots."""

    def test_probe_queries_replace_only_the_word(self):
        from document_search.search.nas_query import NasQuery
        from document_search.ui.main.search_typed import probe_queries

        query = NasQuery(text='angebot Rechnung Lager', word_terms=(('Rechnung', ('Rechnung', 'rechung')),
                                                                    ('Lager', ('Lager', 'Depot'))))
        typed, fix = probe_queries(query, 8, 16, 'rechung', 'Rechnung')
        self.assertEqual(typed.search_text, 'angebot rechung (Lager OR Depot)')
        self.assertEqual(fix.search_text, 'angebot Rechnung (Lager OR Depot)')
        self.assertEqual((typed.mode, typed.where, fix.mode), (query.mode, query.where, query.mode))

    def test_probe_runs_per_account_with_own_query_id(self):
        import threading
        from types import SimpleNamespace

        from document_search.errors import SearchError
        from document_search.search.account_search import AccountSearch
        from document_search.search.models import SearchHit, SearchPage
        from document_search.search.nas_query import NasQuery
        from document_search.search.service import SearchResults
        from document_search.ui.main.search_typed import run_probe

        calls = []

        class Service:
            def __init__(self, hits, fail=False):
                self.hits, self.fail = hits, fail

            def search(self, keyword, mode, offset, cancelled, **options):
                calls.append((keyword, offset, options['size'], options['query_id'], options.get('probe_only')))
                if self.fail:
                    raise SearchError('aus')
                hits = tuple(SearchHit(name='a.pdf', share_path='/a.pdf', nas_path='/a.pdf', is_dir=False,
                                       extension='pdf', doc_id='a') for _ in range(self.hits))
                return SearchResults(SearchPage(hits, 99, 0, 1), (None,) * len(hits), keyword, mode)

        def accounts(*services):
            return AccountSearch((SimpleNamespace(id=f'k{index}', name=f'K{index}', username='', color='',
                                                  dsm_url='https://nas.invalid'), service)
                                 for index, service in enumerate(services))

        event = threading.Event()
        query = NasQuery(text='rechung')
        found = run_probe(accounts(Service(0), Service(1)), query, event)
        self.assertTrue(found['liefert'])
        self.assertEqual({(call[2], call[4]) for call in calls}, {(1, True)}, 'size=1, ohne Weg je Treffer')
        self.assertEqual(len({call[3] for call in calls}), 1, 'eine query_id je Probe, für alle Konten')
        self.assertTrue(found['query_id'].startswith('p'))
        self.assertFalse(run_probe(accounts(Service(0), Service(0)), query, event)['liefert'])
        self.assertTrue(run_probe(accounts(Service(1), Service(0, fail=True)), query, event)['liefert'])
        with self.assertRaises(SearchError):
            run_probe(accounts(Service(0), Service(0, fail=True)), query, event)
        self.assertNotEqual(run_probe(Service(1), query, event)['query_id'], found['query_id'])

    def test_probe_at_the_service_neither_resets_shares_nor_routes(self):
        """Probe am echten Dienst: kein ``forget_unreachable`` und kein Weg je Treffer (Nachladen der
        normalen Suche bleibt unberührt)."""
        import threading
        from unittest.mock import Mock, patch

        from tests.test_client import hit, page
        from tests.test_nachtrag_42_r import window_runner

        service = window_runner(self).window.service
        backend = service.client_factory(service.vault().session()).transport
        backend.responses = [page([hit()])] * 4
        forget = Mock()
        service.resolver.forget_unreachable = forget
        route = Mock(return_value=None)
        with patch.object(type(service), 'route', route):
            result = service.search('rechung', 'all', 0, threading.Event(), size=1, query_id='p1', query_serial=1,
                                    probe_only=True)
            self.assertEqual((len(result.page.hits), result.paths), (1, (None,)))
            forget.assert_not_called()
            route.assert_not_called()
            service.search('rechung', 'all', 0, threading.Event(), size=1, query_id='n1', query_serial=1)
            forget.assert_called_once()
            route.assert_called_once()

    def test_sentence(self):
        from document_search.ui.main.search_typed import offer_sentence

        self.assertEqual(offer_sentence('rechung', 'Rechnung'), SENTENCE)


if __name__ == '__main__':
    unittest.main()
