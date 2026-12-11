"""Abnahme S-d (Entwurf suchwoerter-0452f): Schreibweisen im Dateinamen.

Regeln für Wörter und Varianten (ohne Qt), Wiederholung mit ``query_serial`` + 1 und Suchschritte
aus Plan 0490 mit gestelltem Dienst, einschließlich ``echt_schreibweisen`` mit Vergleichslauf.
Ohne libhunspell überspringt das Modul die Schritte mit Wörterbuch.
"""
import json
from pathlib import Path
import unittest

from tests.test_nachtrag_42_r import window_runner
from tests.test_suchwoerter_sb import needs_hunspell

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / 'tests/fixtures/pruefplaene/0490-schreibweisen.json'


def plan_steps(action):
    return [step for step in json.loads(PLAN.read_text(encoding='utf-8'))['schritte'] if step['aktion'] == action]


class RuleTests(unittest.TestCase):
    """Punkte 2, 3, 4 und 9 ohne Fenster."""

    def test_words_need_plain_text(self):
        from document_search.search.name_spellings import spelling_words

        self.assertEqual(spelling_words('urlaub "kündigung" 2024 rechnung1 abc'), ['urlaub'])
        self.assertEqual(spelling_words('urlaub (kündigung)'), [])
        self.assertEqual(spelling_words('urlaub kündigung', exact_terms=('urlaub',)), ['kündigung'])
        self.assertEqual(spelling_words('urlaub yesterday'), ['urlaub'])  # Datumswort aus native_time
        self.assertEqual(spelling_words('aaaaaa bbbbbbb ccccccccc dddddddd'), ['ccccccccc', 'dddddddd', 'bbbbbbb'])

    def test_variants_keep_first_letter_and_rewrite_umlauts_alone(self):
        from document_search.search.name_spellings import spelling_variants

        variants = spelling_variants('Kündigung')
        self.assertTrue(all(value.startswith('k') for value in variants))
        self.assertIn('kuendigung', variants)
        self.assertNotIn('kündigun', variants)  # Anfang des Worts
        self.assertNotIn('kuendigng', variants)  # Umlaut nicht mit anderen Arten zusammen
        self.assertIn('kündigng', variants)
        self.assertEqual(spelling_variants('strasse'), sorted(set(spelling_variants('strasse'))))
        self.assertIn('straße', spelling_variants('strasse'))

    def test_variant_query(self):
        from document_search.search.name_spellings import FIELD, plan_for, variant_query
        from document_search.search.nas_query import NasQuery

        query = NasQuery(text='angebot zwirbelquast', word_terms=(('angebot', ('angebot', 'offerte')),))
        plan = plan_for(query.text)
        single = variant_query(query, 'zwirbelquast', plan['zwirbelquast'])
        self.assertEqual(single.search_text, '(angebot OR offerte)')
        self.assertEqual(single.criteria()[-1], {'field': FIELD, 'value': '(' + ' OR '.join(plan['zwirbelquast']) + ')'})
        alone = variant_query(NasQuery(text='zwirbelquast'), 'zwirbelquast', ['zwirbelqusat'])
        self.assertEqual(alone.search_text, '')

    def test_client_accepts_the_condition_with_empty_keyword(self):
        from document_search.api.client import DsmClient

        DsmClient.validate_query('', 'all', [{'field': 'SYNOMDSearchFileName', 'value': '(zwirbelqusat)'}])

    def test_matching_variant_ignores_case(self):
        from document_search.search.name_spellings import matching_variant

        self.assertEqual(matching_variant('SD0490 Zwirbelqusat.txt', ['zwirbelqusat', 'zwirbelqast']), 'zwirbelqusat')
        self.assertEqual(matching_variant('Zwirbelquast.txt', ['zwirbelqusat']), '')

    def test_retry_steps_of_the_plan(self):
        from document_search.testlauf_schreibweisen import repeat_step, variants_step

        for step in plan_steps('wiederholung_1600'):
            with self.subTest(fall=step['fall']):
                values = repeat_step(None, step)
                self.assertTrue(values['serials_steigen'] and values['query_id_gleich'])
        for step in plan_steps('schreibweisen_varianten'):
            with self.subTest(step=step.get('wort') or step.get('suche')):
                variants_step(None, step)

    def test_plan_is_valid(self):
        from document_search.testlauf import load_plan

        plan = load_plan(PLAN)
        self.assertEqual({step['aktion'] for step in plan['schritte']} - {'rechtschreibung_aufbau', 'begriffe_unveraendert'},
                         {'wiederholung_1600', 'schreibweisen_varianten', 'schreibweisen', 'echt_schreibweisen'})


class PlanStepTests(unittest.TestCase):
    """Jeder Schritt ``schreibweisen`` aus Plan 0490 grün mit den Werten des Plans."""

    def run_step(self, step):
        from document_search.testlauf_schreibweisen import spellings_step

        needs_hunspell(self)
        runner = window_runner(self)
        runner.window.show()
        self.addCleanup(runner.window.close)
        return spellings_step(runner, step)

    def test_every_spelling_step_of_the_plan(self):
        steps = plan_steps('schreibweisen')
        self.assertEqual(len(steps), 17)
        for step in steps:
            with self.subTest(fall=step['fall']):
                values = self.run_step(step)
                self.assertEqual(values['fall'], step['fall'])
                if step['fall'] == 'leer_ohne_schreibweise':
                    self.assertTrue(values['meinten_sie'])
                if step['fall'] == 'leer_waehrend_variantensuche':
                    self.assertIn('schreibweisen', values['abschnitte'])

    def test_section_case_values(self):
        (step,) = [step for step in plan_steps('schreibweisen') if step['fall'] == 'abschnitt']
        values = self.run_step(step)
        self.assertEqual(values['abschnitte'][0], 'schreibweisen')
        self.assertEqual(values['trefferfilter'], {'wie gesucht': 3, 'zwirbelqusat': 2, 'zwirbelquuast': 1})
        self.assertIn('Schreibweisen im Dateinamen', values['zeile'])
        self.assertEqual(values['zaehlung'], 6)


class KeepViewTests(unittest.TestCase):
    """Legende 5: Kommt der Abschnitt oben dazu, bleibt die gewählte Zeile an ihrer Stelle im Bild."""

    def test_selected_row_stays_in_place(self):
        import os
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtGui import QStandardItem, QStandardItemModel
        from PySide6.QtWidgets import QApplication, QTableView
        from document_search.ui.main.search_name_spellings import keep_view

        QApplication.instance() or QApplication([])
        model = QStandardItemModel()
        for row in range(200):
            model.appendRow(QStandardItem(f'Zeile {row}'))
        table = QTableView()
        self.addCleanup(table.close)
        table.setModel(model)
        table.resize(300, 300)
        table.show()
        table.scrollTo(model.index(80, 0))
        table.setCurrentIndex(model.index(85, 0))
        top = table.visualRect(table.currentIndex()).top()
        restore = keep_view(table)
        model.insertRows(0, 6)
        restore()
        self.assertEqual(table.currentIndex().data(), 'Zeile 85')
        self.assertEqual(table.visualRect(table.currentIndex()).top(), top)


class _StagedTasks:
    """Gestellter Dienst für Runde S-d1: Aufträge wie ``ui/workers.py`` (``task_start``,
    ``task_finish``, ``REQUEST``), die Plätze eines ``HttpsTransport`` belegen; keine Anfrage an eine NAS."""

    def __init__(self, test, host):
        import threading
        from document_search.api.transport import HttpsTransport

        self.transport = HttpsTransport(f'https://{host}.invalid')
        self.threads = []
        self.threading = threading
        test.addCleanup(self.join)

    def start(self, number, kind, hold_s=0.0, cancelled=None):
        def run():
            import time
            from document_search.diagnostics import REQUEST, event
            from document_search.search.search_load import request

            token = REQUEST.set(number)
            try:
                event('task_start', kind=kind, request=number)
                with request('Seite' if kind == 'fetch' else kind), self.transport.request_slot(cancelled):
                    time.sleep(hold_s)
                event('task_finish', kind=kind, request=number, cancelled=False)
            finally:
                REQUEST.reset(token)

        thread = self.threading.Thread(target=run, daemon=True)
        self.threads.append(thread)
        thread.start()
        return thread

    def join(self):
        for thread in self.threads:
            thread.join(5)


class SlotReportTests(unittest.TestCase):
    """Runde S-d1: ``echt_schreibweisen`` wartet auf das Ende des Vergleichslaufs (höchstens 60 s,
    sonst Grund) und nennt die Halter der Plätze, wenn eine Seite länger als 100 ms wartet."""

    def setUp(self):
        import os
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])

    def events(self):
        from document_search.testlauf_schreibweisen import SlotHolders
        from document_search.testlauf_wie_getippt import _TimedEvents

        events = _TimedEvents({'task_start', 'task_finish', 'nas_slot_wait'})
        slots = SlotHolders()
        events.__enter__()
        slots.__enter__()
        self.addCleanup(events.__exit__, None, None, None)
        self.addCleanup(slots.__exit__, None, None, None)
        return events, slots

    def wait_for(self, predicate):
        import time

        until = time.monotonic() + 5
        while not predicate() and time.monotonic() < until:
            time.sleep(.01)
        self.assertTrue(predicate())

    def test_slot_patch_is_removed_after_the_step(self):
        from document_search.api.transport import HttpsTransport
        from document_search.testlauf_schreibweisen import SlotHolders

        original = HttpsTransport.request_slot
        with SlotHolders():
            self.assertIsNot(HttpsTransport.request_slot, original)
        self.assertIs(HttpsTransport.request_slot, original)

    def test_waits_until_comparison_requests_ended(self):
        from time import perf_counter
        from document_search.testlauf_schreibweisen import wait_for_comparison

        events, slots = self.events()
        tasks = _StagedTasks(self, 'sd1-warten')
        tasks.start(76, 'fetch', hold_s=.3)  # abgebrochene Seite, noch „auf der NAS“
        self.wait_for(lambda: slots.holds)
        mark, ended = len(events.records), perf_counter()
        elapsed, running, reason = wait_for_comparison(events.records, mark, slots.holds, ended, seconds=5)
        self.assertEqual((running, reason), ([], ''))
        self.assertGreaterEqual(elapsed, 150)
        self.assertTrue(all(hold['ende'] is not None for hold in slots.holds))

    def test_reason_when_comparison_does_not_end(self):
        from time import perf_counter
        from document_search.testlauf_schreibweisen import wait_for_comparison

        events, slots = self.events()
        tasks = _StagedTasks(self, 'sd1-grund')
        tasks.start(77, 'count', hold_s=1.0)
        self.wait_for(lambda: slots.holds)
        mark, ended = len(events.records), perf_counter()
        elapsed, running, reason = wait_for_comparison(events.records, mark, slots.holds, ended, seconds=.2)
        self.assertEqual(running, [{'nummer': 77, 'art': 'count'}])
        self.assertIn('77 (count)', reason)
        self.assertLess(elapsed, 900)

    def test_report_names_the_holders_of_the_slots(self):
        import threading
        from time import perf_counter
        from document_search.testlauf_schreibweisen import slot_holders
        from document_search.testlauf_wie_getippt import page_slot_waits

        events, slots = self.events()
        tasks = _StagedTasks(self, 'sd1-halter')
        begin = perf_counter()
        for number, kind in ((74, 'fetch'), (79, 'count'), (80, 'count'), (90, 'name_spellings')):
            tasks.start(number, kind, hold_s=.4)
        self.wait_for(lambda: len(slots.holds) == 4)
        tasks.start(81, 'fetch', cancelled=threading.Event()).join(5)
        pages = page_slot_waits(events.records, begin, perf_counter())
        self.assertEqual([page['request'] for page in pages], [81])
        self.assertGreater(pages[0]['wartezeit_ms'], 100)
        (report,) = slot_holders(events.records, slots.holds, pages, comparison=[74, 79])
        self.assertEqual(report['seite'], 81)
        self.assertEqual(sorted((item['nummer'], item['art'], item['vergleichslauf']) for item in report['halter']),
                         [(74, 'fetch', True), (79, 'count', True), (80, 'count', False), (90, 'name_spellings', False)])
        self.assertEqual(slot_holders(events.records, slots.holds, [dict(request=81, wartezeit_ms=60.0)]), [])


class RealStepTests(unittest.TestCase):
    def test_count_below_loaded_main_search_files_fails(self):
        """Abnahme S-e, Punkt 9: Indicate ohne Feldangabe plus neue Dateien; zu klein heißt Fehler."""
        from unittest.mock import patch

        from document_search.search.counts import NativeCounts
        from document_search.testlauf_schreibweisen import real_step, spelling_session

        needs_hunspell(self)
        runner = window_runner(self)
        self.addCleanup(runner.window.close)
        with spelling_session(runner, {'normal': 3, 'varianten': {'urlaubb': 1}}) as session:
            with patch.object(session['staged'], 'indicate', return_value=NativeCounts(0, 0, 0, 0, 0)) as indicate:
                with self.assertRaisesRegex(AssertionError, r'Zählung kleiner als geladen \(1 < 3\)'):
                    real_step(runner, {'tippen': 'urlaub', 'zaehlung_mit_feld': True})
        query = indicate.call_args.args[0]
        self.assertNotIn('SYNOMDSearchFileName', query.search_text)

    def test_comparison_retry_and_slow_page_are_reported(self):
        from threading import Event

        from document_search.api.transport import HttpsTransport
        from document_search.diagnostics import event
        from document_search.testlauf_runde_0460g import _stage_search
        from document_search.testlauf_schreibweisen import SpellingSearch, real_step, spelling_session

        needs_hunspell(self)
        runner = window_runner(self)
        runner.window.show()
        self.addCleanup(runner.window.close)
        related = runner.window.search_flow_part.related
        transport = HttpsTransport('https://sd2.testlauf.invalid')
        slot_held, page_wait_recorded = Event(), Event()

        class Staged(SpellingSearch):
            def search(self, keyword, mode, offset, cancelled, **options):
                if self.clause(options) is not None:
                    with transport.request_slot(cancelled):
                        slot_held.set()
                        page_wait_recorded.wait(5)
                        return super().search(keyword, mode, offset, cancelled, **options)
                if not options.get('probe_only'):
                    with_spellings = related.name_spellings_enabled
                    if not with_spellings and offset == 0:
                        event('search_retry', offset=offset, code=1600, attempt=1, delay_seconds=0)
                    elif with_spellings and offset and not page_wait_recorded.is_set() and slot_held.wait(5):
                        event('nas_slot_wait', elapsed_ms=250.0)
                        page_wait_recorded.set()
                return super().search(keyword, mode, offset, cancelled, **options)

        (step,) = [step for step in plan_steps('echt_schreibweisen') if step.get('hauptsuche_unveraendert')]
        with spelling_session(runner, {'normal': 3}) as session:
            staged = Staged(session['staged'].real, normal=3, variants={'urlaubb': 1})
            _stage_search(session['flow'].runtime, staged)
            values = real_step(runner, dict(step, datei='Urlaubb Beispiel 1.txt', fehler_1600=False))

        self.assertTrue(values['hauptsuche_gleich'])
        self.assertGreaterEqual(values['vergleich_beendet_nach_ms'], 0)
        self.assertEqual(values['vergleich_offen'], [])
        self.assertEqual((values['fehler_1600'], values['fehler_1600_vergleich']), (0, 1))
        (page,) = values['platz_wartezeit_seiten_ms']
        (report,) = values['platz_halter']
        self.assertEqual((report['seite'], report['wartezeit_ms']), (page['request'], 250.0))
        self.assertEqual([(holder['art'], holder['vergleichslauf']) for holder in report['halter']],
                         [('name_spellings', False)])


class SettingTests(unittest.TestCase):
    """Punkt 11: Kästchen unter „Rechtschreibung“, Standard an, gespeichert."""

    def test_default_and_round_trip(self):
        from document_search.config.settings import Config

        self.assertTrue(Config.from_settings({}).name_spellings)
        self.assertFalse(Config.from_settings(dict(Config.from_settings({}).to_settings(), name_spellings=False)).name_spellings)

    def test_settings_page_row(self):
        from document_search.ui.settings_pages import ATTRIBUTE_PAGES

        self.assertEqual(ATTRIBUTE_PAGES['name_spellings'], 'search')
        source = (ROOT / 'document_search/ui/settings_search.py').read_text(encoding='utf-8')
        self.assertLess(source.index("form.add_row('Rechtschreibung'"), source.index("form.add_row('Schreibweisen'"))
        self.assertIn('Schreibweisen im Dateinamen mitsuchen', source)


if __name__ == '__main__':
    unittest.main()
