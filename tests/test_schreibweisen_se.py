"""Abnahme S-e „Schreibweisen im Inhalt“ (Entwurf schreibweisen-inhalt-0520): Logik ohne Fenster."""
import json
import threading
import unittest

from tests.vocabulary_fixture import VocabularyDirectory
from dataclasses import replace

from document_search.api.client import DsmClient, Session, numeric_doc_id
from document_search.search.models import SearchHit
from tests.test_client import FakeTransport, hit, page


class FundstelleDocIdTests(unittest.TestCase):
    """Punkt 0: ``doc_id`` nur aus Ziffern geht als Zahl an die NAS."""

    def test_numeric_doc_id(self):
        self.assertEqual(numeric_doc_id('123456'), 123456)
        self.assertEqual(numeric_doc_id('sd-abc'), 'sd-abc')
        self.assertEqual(numeric_doc_id(''), '')
        self.assertEqual(numeric_doc_id('١٢'), '١٢')  # keine ASCII-Ziffern
        self.assertIsNone(numeric_doc_id(None))

    def test_highlight_sends_digits_as_number(self):
        api = 'SYNO.Finder.FileIndexing.Highlight'
        for doc_id, expected in (('123456', 123456), ('abc-1', 'abc-1')):
            with self.subTest(doc_id=doc_id):
                transport = FakeTransport(
                    {'success': True, 'data': {api: {'minVersion': 1, 'maxVersion': 1, 'requestFormat': 'JSON'}}},
                    {'success': True, 'data': {'highlight': {'text': 'x'}, 'total': 1}})
                client = DsmClient(transport, session=Session('test-session', 1000), clock=lambda: 100)
                client.highlight(replace(SearchHit.from_payload(hit()), doc_id=doc_id), 'wort')
                self.assertEqual(json.loads(transport.requests[1]['doc_id']), expected)


class SuchverlaufTests(unittest.TestCase):
    """Punkt 0b: nur die erste Seite der eigentlichen Suche sendet ``orig_keyword``."""

    def setUp(self):
        from pathlib import Path

        from document_search.config.settings import Config
        from document_search.downloads import DownloadStore
        from document_search.drive.paths import PathMapping, PathResolver
        from document_search.search.service import DocumentService
        from tests.fakes import MemoryStore

        directory = VocabularyDirectory()
        self.addCleanup(directory.cleanup)
        self.transport = FakeTransport()
        config = Config.from_settings({'dsm_url': 'https://nas.example.invalid', 'username': 'tester'})
        self.service = DocumentService(
            config, download_store=DownloadStore(Path(directory.name) / 'Ablage'), store=MemoryStore(),
            client_factory=lambda s: DsmClient(self.transport, session=s),
            resolver=PathResolver([PathMapping('/home/Drive', 'C:\\Drive')], exists=lambda p: True),
            startfile=lambda *_: None)
        self.service.vault().save_session(Session('sid', __import__('time').time() + 600))

    def orig(self, **options):
        from document_search.search.service import without_history

        self.transport.responses = [page([hit()])]
        offset = options.pop('offset', 0)
        if options.pop('related', False):
            with without_history():
                self.service.search('rechnung', 'all', offset, threading.Event(), size=100, **options)
        else:
            self.service.search('rechnung', 'all', offset, threading.Event(), size=100, **options)
        return json.loads(self.transport.requests[-1]['orig_keyword'])

    def test_only_first_page_keeps_orig_keyword(self):
        self.assertEqual(self.orig(), 'rechnung')
        self.assertEqual(self.orig(offset=100), '')
        self.assertEqual(self.orig(probe_only=True), '')
        self.assertEqual(self.orig(related=True), '')
        self.assertEqual(self.orig(), 'rechnung')


GERMAN = {'überweisung', 'steuer', 'ein', 'eine', 'ladung', 'leitung', 'anleitung', 'einladung', 'dung'}


def known(word):
    return word.lower() in GERMAN


class VariantTests(unittest.TestCase):
    """Punkte 1 und 2 ohne Fenster (Wörterbuch als Menge)."""

    def variants(self, word, dictionary=True):
        from document_search.search.content_spellings import content_variants

        return [item.text for item in content_variants(word, known if dictionary else None)]

    def test_base_forms(self):
        from document_search.search.content_spellings import base_forms

        self.assertEqual(base_forms('ueberweisung', known), ['ueberweisung', 'überweisung'])
        self.assertEqual(base_forms('Steuer', known), ['steuer'])
        self.assertEqual(base_forms('ueberweisung'), ['ueberweisung'])

    def test_kinds(self):
        variants = self.variants('zwirbelquast')
        for value in ('"zwirbel quast"', '"z wirbelquast"', 'zwlrbelquast', 'zwirbeiquast'):
            self.assertIn(value, variants)
        self.assertNotIn('zwirbelquast', variants)
        self.assertIn('"gru nzwirbel"', self.variants('grünzwirbel'))
        self.assertIn('gruenzwirbel', self.variants('grünzwirbel'))
        self.assertIn('grunzwirbel', self.variants('grünzwirbel'))
        self.assertIn('"u berweisung"', self.variants('ueberweisung'))
        self.assertIn('uberweisung', self.variants('ueberweisung'))
        self.assertNotIn('"an leitung"', self.variants('anleitung'))  # Stoppwort des Index
        self.assertNotIn('"ein ladung"', self.variants('einladung'))  # beide Teile deutsche Wörter
        self.assertIn('"einla dung"', self.variants('einladung'))
        self.assertIn('begriﬀe', self.variants('begriffe'))

    def test_without_dictionary(self):
        variants = self.variants('zwirbelquast', dictionary=False)
        self.assertIn('"zwirbel quast"', variants)
        self.assertNotIn('zwlrbelquast', variants)
        self.assertIn('"ein ladung"', self.variants('einladung', dictionary=False))

    def test_long_word_spreads_query_a(self):
        from document_search.search.content_spellings import base_forms, content_variants, queries_a

        word = 'kraftfahrzeughaftpflichtversicherung'
        parts = queries_a(content_variants(word, known), base_forms(word, known))
        self.assertGreaterEqual(len(parts), 2)
        self.assertTrue(all(len(text) <= 1000 and text.endswith(' NOT ' + word) for text, _ in parts))

    def test_query_b_keeps_other_words(self):
        from document_search.search.content_spellings import Variant, query_b, rest_text
        from document_search.search.nas_query import NasQuery

        query = NasQuery(text='angebot zwirbelquast', word_terms=(('angebot', ('angebot', 'offerte')),))
        rest = rest_text(query, 'zwirbelquast')
        self.assertEqual(rest, '(angebot OR offerte)')
        (text,) = query_b([Variant('"zwirbel quast"', 'getrennt', 'zwirbelquast', 'zwirbelquast')], rest, ['zwirbelquast'])
        self.assertEqual(text, '("zwirbel quast") (angebot OR offerte) NOT zwirbelquast')


class AcceptTests(unittest.TestCase):
    """Punkt 4: Annahme über die Ausschnitte."""

    def accept(self, word, fragment):
        from document_search.search.content_spellings import accept, base_forms, content_variants, snippet_marks

        return accept([snippet_marks(fragment)], base_forms(word, known), content_variants(word, known))

    def test_accepted(self):
        cases = [('zwirbelquast', 'der neue «Zwirbel»-\n«quast» für', 'getrennt', 'Zwirbel-quast', 'getrennt am Zeilenende'),
                 ('zwirbelquast', 'ein «Zwirbel» «quast» in', 'getrennt', 'Zwirbel quast', 'getrennt'),
                 ('zwirbelquast', 'ein «Zwirbel»\u00ad\n«quasts» in', 'getrennt', 'Zwirbel-quasts', 'getrennt am Zeilenende'),
                 ('grünzwirbel', 'Das «Gru»\u0308«nzwirbel»-Muster', 'Umlaut anders gespeichert', 'Grünzwirbel',
                  'Umlaut anders gespeichert'),
                 ('grünzwirbel', 'Die «Gruenzwirbel»-Lieferung', 'ue statt ü', 'Gruenzwirbel', 'ue statt ü'),
                 ('zwirbelquast', 'ein «Zwlrbelquast» in', 'l statt i', 'Zwlrbelquast', 'l statt i'),
                 ('zwirbelquast', 'ein <em>Zwirbel</em> &amp; x', None, None, None)]
        for word, fragment, art, found, detail in cases:
            with self.subTest(fragment=fragment):
                finding = self.accept(word, fragment)
                if art is None:
                    self.assertIsNone(finding)
                else:
                    self.assertEqual((finding.art, finding.found, finding.detail), (art, found, detail))

    def test_rejected(self):
        for word, fragment in (('einladung', 'für «eine» «Ladung» Brennholz'), ('angebot', 'des ersten «Gebots» bleibt'),
                               ('zwirbelquast', 'ohne Marken'), ('zwirbelquast', 'Ober«zwirbel» «quast» am'),
                               ('zwirbelquast', '«Zwirbel»-«quast»'), ('zwirbelquast', '«Zwirbel» «quast»\u0308e'),
                               ('zwirbelquast', '«Zwirbel» «quastige»')):
            with self.subTest(fragment=fragment):
                self.assertIsNone(self.accept(word, fragment))


if __name__ == '__main__':
    unittest.main()


def plan_0520(action=None):
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0520-schreibweisen-inhalt.json'
    steps = json.loads(path.read_text(encoding='utf-8'))['schritte']
    return [step for step in steps if action is None or step['aktion'] == action]


class PlanTests(unittest.TestCase):
    """Punkt 14: Plan 0520 ist gültig; jeder Schritt außer Aufbau und echt_* läuft grün mit seinen Werten."""

    def test_plan_is_valid(self):
        from pathlib import Path

        from document_search.testlauf import load_plan

        plan = load_plan(Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0520-schreibweisen-inhalt.json')
        self.assertEqual({step['aktion'] for step in plan['schritte']} - {'rechtschreibung_aufbau', 'begriffe_unveraendert'},
                         {'schreibweisen_inhalt_varianten', 'schreibweisen_inhalt_annahme', 'schreibweisen_inhalt',
                          'echt_schreibweisen_inhalt'})

    def runner(self, window=False):
        from tests.test_nachtrag_42_r import window_runner
        from tests.test_suchwoerter_sb import needs_hunspell

        needs_hunspell(self)
        runner = window_runner(self)
        if window:
            runner.window.show()
            self.addCleanup(runner.window.close)
        return runner

    def test_variant_and_accept_steps(self):
        from document_search.testlauf_schreibweisen_inhalt import accept_step, variants_step

        runner = self.runner()
        for step in plan_0520('schreibweisen_inhalt_varianten'):
            with self.subTest(wort=step.get('wort', step.get('suche'))):
                variants_step(runner, step)
        for step in plan_0520('schreibweisen_inhalt_annahme'):
            with self.subTest(fundstelle=step['fundstelle']):
                values = accept_step(runner, step)
                self.assertEqual(values['angenommen'], step['angenommen'])

    def test_every_content_step_of_the_plan(self):
        from unittest.mock import patch
        from document_search import diagnostics
        from document_search import testlauf_schreibweisen_inhalt as content

        runner = self.runner(window=True)
        steps = plan_0520('schreibweisen_inhalt')
        self.assertEqual(len(steps), 28)
        content_values = content.content_values

        def with_stall(session, step):
            if step['fall'] == 'zwei_woerter_b_voll':
                diagnostics.event('ui_stall', elapsed_ms=80)
            return content_values(session, step)

        with patch.object(content, 'content_values', with_stall):
            for step in steps:
                with self.subTest(fall=step['fall']):
                    if step['fall'] == 'vorschau':
                        step = dict(step, satz='Found as “Zwirbel-quast” (split at end of line).')
                    values = content.content_step(runner, step)
                    self.assertEqual(values['fall'], step['fall'])
            step = next(step for step in steps if step['fall'] == 'zwei_woerter_b_voll')
            with self.assertRaisesRegex(AssertionError, r'ui_stall über 50 ms: \[80\]'):
                content.content_step(runner, dict(step, kein_haenger_ueber_ms=50))


class SuchlastTests(unittest.TestCase):
    """Punkt 15: ein Eintrag ``suchlast`` je Suchstart, nur Zahlen."""

    def setUp(self):
        from document_search.search import search_load

        self.load = search_load
        self.records = []
        self.addCleanup(lambda: setattr(search_load, '_CURRENT', None))

    def emit(self, name, **values):
        self.records.append(dict(values, event=name))

    def test_counts_per_kind_after_quiet_time(self):
        from document_search import diagnostics

        load = self.load.begin(self.emit, quiet_s=.05)
        with self.load.request('Seite'):
            with self.load.request('S-e A'):
                diagnostics.event('nas_slot_wait', elapsed_ms=12.5)
        self.load.waited(7.5)
        with self.load.request('S-e B'):
            pass
        self.assertEqual(self.records, [])
        deadline = threading.Event()
        deadline.wait(.3)
        (record,) = self.records
        self.assertEqual((record['seite_anzahl'], record['se_a_anzahl'], record['se_b_anzahl'], record['sd_anzahl']),
                         (1, 1, 1, 0))
        self.assertEqual(record['gleichzeitig_hoechstens'], 2)
        self.assertEqual(record['wartezeit_ms'], 20.0)
        self.assertEqual(record['se_a_wartezeit_ms'], 12.5)
        self.assertEqual(record['seite_wartezeit_ms'], 0)
        self.assertFalse(record['abgebrochen'])
        self.assertFalse(record['nachtrag'])
        self.assertTrue(all(type(value) in (int, float, bool) for key, value in record.items() if key != 'event'))
        self.assertTrue(set(record) - {'event'} <= self.load.FIELDS <= diagnostics.FIELDS)
        self.assertIs(self.load.current(), load)

    def test_new_search_reports_old_one_when_its_last_request_ends(self):
        from document_search.errors import UserCancelled

        first = self.load.begin(self.emit, quiet_s=5)
        with self.assertRaises(UserCancelled), first.request('S-d'):
            self.load.begin(self.emit, quiet_s=5)
            self.assertEqual(self.records, [])
            raise UserCancelled()
        (record,) = self.records
        self.assertEqual(record['sd_anzahl'], 1)
        self.assertTrue(record['abgebrochen'])

    def test_bound_keeps_the_search_start_of_its_task(self):
        first = self.load.begin(self.emit, quiet_s=0)
        task = self.load.bound('Zählung', lambda value: value * 2)
        self.load.begin(self.emit, quiet_s=0)
        self.assertEqual(task(21), 42)
        (record,) = self.records
        self.assertEqual(record['zaehlung_anzahl'], 1)
        self.assertIsNot(self.load.current(), first)

    def test_later_pages_give_an_additional_entry(self):
        self.load.begin(self.emit, quiet_s=0)
        with self.load.request('Seite'):
            pass
        with self.load.request('Seite'):
            pass
        self.assertEqual([record['nachtrag'] for record in self.records], [False, True])

    def test_waits_for_deferred_count_and_records_its_start(self):
        from unittest.mock import patch

        load = self.load.begin(self.emit, quiet_s=0)
        load.expect_count(10.0)
        with load.request('Seite'):
            pass
        with load.request('S-d'):
            self.load.waited(5)
        self.assertEqual(self.records, [])
        with patch.object(self.load, 'perf_counter', return_value=11.25):
            with load.request('Zählung'):
                pass
        (record,) = self.records
        self.assertEqual(record['sd_wartezeit_ms'], 5.0)
        self.assertEqual(record['zaehlung_start_nach_erster_seite_ms'], 1250.0)


class RealStepTests(unittest.TestCase):
    """``echt_schreibweisen_inhalt`` mit gestelltem Dienst statt NAS (Ablauf und Bericht)."""

    def test_real_step_with_staged_service(self):
        from document_search.testlauf_runde_0460g import _stage_search
        from document_search.testlauf_schreibweisen_inhalt import ContentSearch, content_session, real_step
        from tests.test_nachtrag_42_r import window_runner
        from tests.test_suchwoerter_sb import needs_hunspell

        needs_hunspell(self)
        runner = window_runner(self)
        runner.window.show()
        self.addCleanup(runner.window.close)
        (step,) = [step for step in plan_0520('echt_schreibweisen_inhalt') if step['tippen'] == 'überweisung']
        plan = dict(fall='abschnitt', tippen='zwirbelquast', normal=3)
        with content_session(runner, plan) as session:
            staged = ContentSearch(session['staged'].real, normal=3, variants={}, content={'getrennt': 2},
                                   target='zwirbelquast', name='Konto 1')
            _stage_search(session['flow'].runtime, staged)
            values = real_step(runner, dict(step, tippen='zwirbelquast', dateien=['SE zwirbelquast getrennt 1.txt'],
                                            hinweis=False, fehler_1600=False))
        self.assertTrue(values['hauptsuche_gleich'])
        self.assertEqual(values['normal'], 3)
        self.assertEqual(values['ergebnis'], 'treffer')
        self.assertEqual(len(values['inhalt']), 2)
        self.assertTrue(values['woerterbuch'])
        self.assertIsNotNone(values['abschnitt_nach_ms'])
