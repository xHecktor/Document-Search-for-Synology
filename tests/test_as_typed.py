"""“as typed”: steps of test plan 0481 and rules.

The steps run as in the test run with a generated dictionary and a staged search service that reports “yields” or
“yields nothing” per word (no NAS); without libhunspell there is no spelling check, then the module skips the steps
that need it.
"""
import json
from pathlib import Path
import unittest

from tests.test_user_way_steps import window_runner
from tests.test_search_words import needs_hunspell

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / 'tests/fixtures/test_plans/0481-as-typed.json'
SENTENCE = '“rechung” finds files, “Rechnung” finds none.'


def plan_steps(action, **match):
    return [step for step in json.loads(PLAN.read_text(encoding='utf-8'))['steps']
            if step['action'] == action and all(step.get(key) == value for key, value in match.items())]


class PlanStepTests(unittest.TestCase):
    """Every step of test plan 0481 (except the setup and echt_*) passes with the values of the plan."""

    def run_step(self, step):
        from document_search import test_run_search_words, test_run_as_typed
        from document_search.test_run_actions import SUCHWOERTER_STEPS, WIE_GETIPPT_STEPS

        needs_hunspell(self)
        runner = window_runner(self)
        runner.window.show()
        self.addCleanup(runner.window.close)
        action = step['action']
        if action in WIE_GETIPPT_STEPS:
            return getattr(test_run_as_typed, WIE_GETIPPT_STEPS[action])(runner, step)
        return getattr(test_run_search_words, SUCHWOERTER_STEPS[action])(runner, step)

    def offer(self, case):
        (step,) = plan_steps('as_typed_offer', case=case, without_probes=None)
        return self.run_step(step)

    def test_offer_with_hits(self):
        values = self.offer('offer')
        self.assertEqual((values['probes'], values['probes_size'], values['own_query_id']), (2, [1], True))
        self.assertGreaterEqual(values['start_after_first_page_ms'], 0)
        self.assertIn(('Rechnung', 'typo', '+1'), values['line'])
        self.assertEqual(values['line_tooltip'], SENTENCE)
        self.assertEqual(values['band'], [])
        self.assertEqual(values['did_you_mean'], [])
        self.assertEqual(values['menu_subheadings'][:2], [SENTENCE, 'Did you mean'])
        menu = values['menu']
        self.assertIn('Rechnung\tfinds nothing', menu)
        self.assertEqual(menu[menu.index('rechung\tfinds files') + 1], 'Use as typed')

    def test_click_takes_the_typed_word(self):
        values = self.offer('click')
        self.assertEqual(values['field'], 'angebot rechung')
        self.assertFalse(values['marking'])
        self.assertIn('rechung', values['own_words'])
        self.assertEqual(values['searched_again'], 'angebot rechung')
        self.assertFalse(values['offer_afterwards'])
        self.assertEqual((values['field_again'], values['wavy_again']), ('rechung ', []))

    def test_no_offer_when_both_or_only_the_correction_deliver(self):
        for case in ('both_deliver', 'typed_empty'):
            with self.subTest(case=case):
                values = self.offer(case)
                self.assertEqual((values['result'], values['offers'], values['probes']), ('no_offer', [], 2))

    def test_offer_without_hits_in_the_empty_area(self):
        values = self.offer('without_results')
        self.assertEqual(values['second_search'], 'angebot Rechnung')
        self.assertEqual((values['sentence'], values['button'], values['button_highlighted']),
                         (SENTENCE, 'Use as typed', True))
        self.assertEqual(values['field_after_click'], 'angebot rechung')
        self.assertIn('rechung', values['own_words'])

    def test_unchecking_also_search_is_isolated_between_steps(self):
        from unittest.mock import patch

        from document_search.test_run_as_typed import offer_step

        needs_hunspell(self)
        runner = window_runner(self)
        runner.window.show()
        self.addCleanup(runner.window.close)
        (step,) = plan_steps('as_typed_offer', case='result_filters_priority')
        # Suppress the late refresh that can make the menu commit an unchanged checkbox.
        with patch.object(runner.window.search_flow_part.related, 'refresh_open_menu'):
            for _ in range(2):
                values = offer_step(runner, step)
                self.assertEqual(values['second_search'], 'angebot Rechnung')
        self.assertFalse(hasattr(runner.window.search_bar, 'auto_rejected'))

    def test_probe_count_without_spelling_queries(self):
        # Test plan 0481: with spellings in filenames switched on (as in the test run, off elsewhere here) the spellings
        # request one page each with ``s…``; only the probes ``p…`` are counted.
        from document_search import test_run_as_typed

        original = test_run_as_typed.typed_session

        def with_name_spellings(runner, *args, **kwargs):
            runner.window.search_flow_part.related.__dict__.pop('name_spellings_enabled', None)
            return original(runner, *args, **kwargs)

        test_run_as_typed.typed_session = with_name_spellings
        self.addCleanup(setattr, test_run_as_typed, 'typed_session', original)
        for case, probes in (('offer', 2), ('self_chosen', 0), ('without_results', 2)):
            with self.subTest(case=case):
                values = self.offer(case)
                self.assertEqual(values['probes'], probes)
                self.assertTrue(all(query_id.startswith('p') for query_id in values['query_ids']))
                self.assertGreater(values['spellings_queries'], 0)

    def test_self_chosen_word_is_not_probed(self):
        values = self.offer('self_chosen')
        self.assertEqual(values['chosen'], 'angebot Reifen')
        self.assertEqual((values['probes'], values['result'], values['offers']), (0, None, []))

    def test_probe_error_and_changed_text(self):
        failed = self.offer('probe_error')
        self.assertEqual((failed['result'], failed['offers'], failed['message'], failed['modal']),
                         ('probe_error', [], '', False))
        changed = self.offer('text_changed')
        self.assertEqual((changed['result'], changed['discarded'], changed['offers']), ('text_changed', True, []))

    def test_result_filters_take_precedence(self):
        values = self.offer('result_filters_priority')
        self.assertEqual(values['notice'], dict(above_list='', empty=''))
        self.assertEqual(values['empty_reason'], 'filtered')

    def test_no_new_probes_when_paging_sorting_or_filtering(self):
        values = self.offer('no_new_probes')
        self.assertEqual(values['more_probes'], 0)
        self.assertTrue(values['offer_stays'])

    def test_paging_without_probes_for_comparison(self):
        """Step ``no_new_probes`` with ``without_probes`` from test plan 0481: same sequence and same pages as with
        probes, no probe, no offer, the switch afterwards as before."""
        (with_probes,) = plan_steps('as_typed_offer', case='no_new_probes', without_probes=None)
        (step,) = plan_steps('as_typed_offer', case='no_new_probes', without_probes=True)
        compared = self.run_step(with_probes)
        values = self.run_step(step)
        self.assertEqual((values['without_probes'], values['probes'], values['offers'], values['result']),
                         (True, 0, [], None))
        self.assertEqual(values['pages'], compared['pages'])
        self.assertEqual(values['afterwards'], compared['afterwards'])
        self.assertEqual(values['ui_stall_ms'], [])
        self.assertNotIn('without_probes', compared)
        self.assertGreater(compared['probes'], 0)

    def test_switch_restores_the_old_value(self):
        from types import SimpleNamespace

        from document_search.test_run_as_typed import probes_switched
        from document_search.ui.main.search_typed import TypedOffers

        class Flow(TypedOffers):
            pass

        flow = Flow()
        with probes_switched(flow, False):
            self.assertFalse(flow.typed_probes_enabled)
        self.assertNotIn('typed_probes_enabled', flow.__dict__)
        self.assertTrue(flow.typed_probes_enabled)
        other = SimpleNamespace(typed_probes_enabled='old')
        with self.assertRaises(RuntimeError), probes_switched(other, False):
            raise RuntimeError
        self.assertEqual(other.typed_probes_enabled, 'old')

    def test_protection_after_restart(self):
        for step in plan_steps('as_typed_protection'):
            with self.subTest(way=step['way']):
                values = self.run_step(step)
                self.assertEqual(values['replaced'], step['replaced'], values)
                if not step['replaced']:
                    self.assertEqual((values['field'], values['wavy'], values['search_request']), ('rechung ', [], 'rechung'))

    def test_did_you_mean_button_is_primary(self):
        (step,) = plan_steps('did_you_mean', after_as_typed=None, after_remembered=None)
        values = self.run_step(step)
        self.assertEqual((values['button'], values['button_highlighted']), ('Reifen', True))

    def test_did_you_mean_after_as_typed_in_this_search(self):
        """“as typed” chosen in the menu, 0 results → “Did you mean” with “Reifen”, line without a wavy line; a click
        chooses “Reifen” and searches again."""
        (step,) = plan_steps('did_you_mean', after_as_typed=True)
        values = self.run_step(step)
        self.assertEqual((values['button'], values['button_highlighted'], values['line_wavy']), ('Reifen', True, False))
        self.assertEqual(values['search_request'], 'reifn')
        self.assertEqual(values['wavy'], [])
        self.assertIn('Reifen', values['field'])
        self.assertIn('Reifen', values['searched_again'])

    def test_no_did_you_mean_for_a_remembered_word(self):
        (step,) = plan_steps('did_you_mean', after_remembered=True)
        values = self.run_step(step)
        self.assertEqual((values['button'], values['notice']['empty'], values['line_wavy']), ('', '', False))

    def test_operator_commands_undo_in_one_step(self):
        """Ctrl+Z takes back each command in one step, Ctrl+Y repeats it."""
        (step,) = plan_steps('operator_undo')
        values = self.run_step(step)
        after = {entry['command']: entry['afterwards'] for entry in values['commands']}
        # Function form, placeholder “term”.
        from document_search.ui.search_bar import SearchBarTexts
        term = SearchBarTexts.tr('term', 'placeholder for an alternative word')
        self.assertEqual(after, {'Ausschließen (NOT)': 'angebot NOT(rechnung)',
                                 'Alternative hinzufügen (OR)': f'angebot OR(rechnung; {term})',
                                 'Als Phrase': 'angebot "rechnung"', 'Wortanfang (*)': 'angebot rechnung*'})
        for entry in values['commands']:
            self.assertEqual((entry['ctrl_z'], entry['ctrl_y']), ('angebot rechnung', entry['afterwards']), entry)
        self.assertEqual(values['commands'][1]['selection'], term)

    def test_whole_plan_in_one_window(self):
        """As in the test run: all steps one after another in the same window (no state is left over)."""
        from document_search import test_run_search_words, test_run_as_typed
        from document_search.test_run_actions import SUCHWOERTER_STEPS, WIE_GETIPPT_STEPS

        needs_hunspell(self)
        runner = window_runner(self)
        runner.window.show()
        self.addCleanup(runner.window.close)
        store = runner.window._runtime.related
        own = dict(getattr(store, 'own_words', {}) or {})
        ran = []
        for step in json.loads(PLAN.read_text(encoding='utf-8'))['steps']:
            action = step['action']
            if action in WIE_GETIPPT_STEPS and not action.startswith('real_'):
                getattr(test_run_as_typed, WIE_GETIPPT_STEPS[action])(runner, step)
            elif action in SUCHWOERTER_STEPS:
                getattr(test_run_search_words, SUCHWOERTER_STEPS[action])(runner, step)
            else:
                continue
            ran.append(action)
        self.assertEqual(len(ran), 19)
        self.assertIs(runner.window._runtime.related, store, "the window's store of terms is back")
        self.assertEqual(dict(getattr(store, 'own_words', {}) or {}), own, "no traces in the user's own words")

    def test_plan_0481_is_valid_and_loads(self):
        from document_search.test_run import load_plan, validate_plan

        load_plan(PLAN)
        validate_plan(json.loads(PLAN.read_text(encoding='utf-8'))['steps'])

    def test_every_plan_step_is_covered(self):
        from document_search.test_run_actions import SUCHWOERTER_STEPS, WIE_GETIPPT_STEPS

        covered = {'spellcheck_build', 'terms_unchanged', 'real_as_typed'}
        for step in json.loads(PLAN.read_text(encoding='utf-8'))['steps']:
            self.assertTrue(step['action'] in covered or step['action'] in WIE_GETIPPT_STEPS
                            or step['action'] in SUCHWOERTER_STEPS, step)


class RealStepTests(unittest.TestCase):
    """``real_as_typed`` with a staged service instead of the NAS (step 17 of test plan 0481).

    The service reports error 1600 (``search_retry``) and waits for a slot (``nas_slot_wait``) as ``service.py`` and
    ``transport.py`` would do in the job of the search."""

    def run_real(self, *, retry_in=(), slot_wait_ms=0):
        """``retry_in``: where an error 1600 is reported (``vergleich``: first page of the run without probes;
        ``probe``: every probe; ``nachladen``: pages from the second on in the run with probes). ``slot_wait_ms``:
        wait for a slot per page while loading more."""
        from document_search.diagnostics import event
        from document_search.test_run_round_0460g import _stage_search
        from document_search.test_run_search_words import PAGE
        from document_search.test_run_as_typed import ProbeSearch, real_step, typed_session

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
                elif not probes and offset == 0 and 'comparison' in retry_in:
                    for attempt in (1, 2):
                        event('search_retry', offset=offset, code=1600, attempt=attempt, delay_seconds=0)
                elif probes and offset:
                    if slot_wait_ms:
                        event('nas_slot_wait', elapsed_ms=float(slot_wait_ms))
                    if 'nachladen' in retry_in:
                        event('search_retry', offset=offset, code=1600, attempt=1, delay_seconds=0)
                return super().search(keyword, mode, offset, cancelled, **options)

        (step,) = plan_steps('real_as_typed', offer=True)
        with typed_session(runner, 'real', delivers=('urlaub',), hits=3 * PAGE) as session:
            staged = Staged(session['staged'].real, delivers=('urlaub',), duration_ms=400, hits=3 * PAGE)
            _stage_search(runner.window.search_flow_part.runtime, staged)
            try:
                return real_step(runner, step), staged
            except AssertionError as exc:
                return str(exc), staged

    def test_1600_of_the_comparison_run_is_reported_but_not_counted(self):
        values, _ = self.run_real(retry_in=('comparison',))
        self.assertIsInstance(values, dict, values)
        self.assertEqual((values['error_1600'], values['error_1600_comparison']), (0, 2))
        self.assertTrue(values['main_search_equal'])

    def test_1600_of_the_run_with_probes_counts(self):
        for place in ('probe', 'nachladen'):
            with self.subTest(place=place):
                values, _ = self.run_real(retry_in=('comparison', place))
                self.assertIsInstance(values, str)
                self.assertIn('Error 1600 in the run with probes', values)
                self.assertIn("'error_1600_comparison': 2", values)

    def test_slot_wait_of_a_page_while_probes_run(self):
        values, staged = self.run_real(slot_wait_ms=300)
        self.assertIsInstance(values, dict, values)
        probes = [(probe['started'], probe['end']) for probe in staged.probes]
        during = [page for page in staged.pages if page['offset']
                  and any(begin <= page['started'] <= end for begin, end in probes)]
        self.assertTrue(during, 'loading more pages during the probes')
        self.assertTrue(values['room_wait_pages_ms'])
        self.assertEqual({page['wait_ms'] for page in values['room_wait_pages_ms']}, {300.0})
        self.assertEqual((values['room_wait_page_max_ms'], values['room_wait_limit_ms']),
                         (300.0, 500))
        too_long, _ = self.run_real(slot_wait_ms=700)
        self.assertIsInstance(too_long, str)
        self.assertIn('A page loaded later waits 700.0 ms for a slot during the probes', too_long)

    def test_slot_waits_are_assigned_to_pages_and_probe_time(self):
        """Only jobs ``fetch`` of the run, only waits that fall into the time of the probes, sum per page; probes and
        counting (``native_counts``) do not count as a page."""
        from document_search.test_run_as_typed import page_slot_waits, split_1600

        def start(request, kind):
            return dict(event='task_start', request=request, kind=kind)

        def wait(request, ms, at):
            return dict(event='nas_slot_wait', request=request, elapsed_ms=ms, time=at)

        records = [start(5, 'fetch'), start(6, 'fetch'), start(7, 'native_counts'), start(-3, 'typed_probe'),
                   wait(5, 200, 10.3), wait(5, 150, 10.6), wait(6, 900, 9.0), wait(6, 400, 11.2),
                   wait(7, 2100, 10.5), wait(-3, 800, 10.4), wait(9, 900, 10.5)]
        self.assertEqual(page_slot_waits(records, 10.0, 11.0),
                         [dict(request=5, wait_ms=350.0), dict(request=6, wait_ms=400.0)])

        retry = dict(event='search_retry', code=1600)
        records = [start(1, 'fetch'), dict(retry, request=1), start(2, 'fetch'), dict(retry, request=1),
                   dict(retry, request=2), dict(event='failure', code=1600, request=-4),
                   dict(event='failure', code=401, request=2)]
        own, comparison = split_1600(records, 2)
        self.assertEqual([record.get('request') for record in own], [2, -4])
        self.assertEqual([record.get('request') for record in comparison], [1, 1])


class RuleTests(unittest.TestCase):
    """Rules without an interface: probe requests and text of the offer."""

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
                    raise SearchError('off')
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
        self.assertTrue(found['delivers'])
        self.assertEqual({(call[2], call[4]) for call in calls}, {(1, True)}, 'size=1, without a route per result')
        self.assertEqual(len({call[3] for call in calls}), 1, 'one query_id per probe, for all accounts')
        self.assertTrue(found['query_id'].startswith('p'))
        self.assertFalse(run_probe(accounts(Service(0), Service(0)), query, event)['delivers'])
        self.assertTrue(run_probe(accounts(Service(1), Service(0, fail=True)), query, event)['delivers'])
        with self.assertRaises(SearchError):
            run_probe(accounts(Service(0), Service(0, fail=True)), query, event)
        self.assertNotEqual(run_probe(Service(1), query, event)['query_id'], found['query_id'])

    def test_probe_at_the_service_neither_resets_shares_nor_routes(self):
        """Probe on the real service: no ``forget_unreachable`` and no path per result (loading more of the normal
        search is not affected)."""
        import threading
        from unittest.mock import Mock, patch

        from tests.test_client import hit, page
        from tests.test_user_way_steps import window_runner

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
