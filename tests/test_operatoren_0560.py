"""Plan 0560 on the production Testlauf and generated dictionaries."""
from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import patch

from document_search.testlauf import load_plan
from tests import test_baukasten_testlauf as setup


PLAN = Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0560-operatoren.json'


class OperatorPlanTests(unittest.TestCase):
    setUpClass = classmethod(setup.InspectionTests.setUpClass.__func__)
    setUp = setup.InspectionTests.setUp
    _fixture_teardown = setup.InspectionTests._fixture_teardown
    tearDown = setup.InspectionTests.tearDown
    run_steps = setup.InspectionTests.run_steps

    def test_synthetic_steps_from_unmodified_plan(self):
        from PySide6.QtCore import QTimer
        from document_search.search import hunspell, wordlists
        from document_search.testlauf_vocabulary import MEANT_WORDS, fixture

        if hunspell.library() is None:
            self.skipTest('libhunspell fehlt')
        plan = load_plan(PLAN)
        steps = plan['schritte']
        self.assertEqual(len(steps), 24)
        window = self.window
        runtime = window._runtime
        related = window.search_flow_part.related
        related.schedule_sources()
        related._source_start_timer.start(0)
        related.cancel_source_reads()
        self.assertFalse(related._source_start_timer.isActive())
        dictionary = fixture(self.root / '0560', extra=MEANT_WORDS)
        dictionary.sources_ready = True
        runtime.dictionary = dictionary
        window.config = replace(window.config, spelling_enabled=True)
        setup_state = wordlists.Setup(self.root, self.root, related.wordlist_jobs())
        for code, path in dictionary.spelling_engines.items():
            setup_state.ready(code, path, 0)
        related._wordlist_setup = setup_state
        related._wordlist_timer = QTimer(related)

        before = len(self.backend.calls)
        with patch.object(related, 'schedule_sources'):
            code, report = self.run_steps(steps, policy='weiter', timeout_s=120)
        failures = [(step['nummer'], step['fehler']['meldung']) for step in report['schritte'] if not step['ok']]
        self.assertEqual(code, 0, failures)
        self.assertEqual(len(report['schritte']), len(steps))
        for row in report['schritte'][1:8]:
            measured = row['messwerte']
            self.assertEqual(measured['gepunktet'], [['Rechnung', 'rechung']])
            self.assertEqual(measured['wellig'], [])
        for step, row in zip(steps[8:], report['schritte'][8:], strict=True):
            self.assertEqual(row['messwerte']['woerter'], step['woerter'])
        self.assertEqual(len(self.backend.calls), before)

    def test_operator_words_and_symbols_share_the_spelling_exclusion(self):
        from document_search.search.content_spellings import content_words
        from document_search.search.interpretation import has_operators, word_operator
        from document_search.search.name_spellings import spelling_words
        from document_search.search.spelling_correction import eligible
        from document_search.ui.main.search_words import eligible as menu_word

        for word in ('OR', 'ODER', 'AND', 'UND', 'NOT', 'NICHT'):
            with self.subTest(word=word):
                self.assertFalse(eligible(word))
                self.assertFalse(menu_word(word))
                self.assertTrue(has_operators(word))
                self.assertEqual(spelling_words(f'zwirbelquast {word} grünzwirbel'), [])
                self.assertEqual(content_words(f'zwirbelquast {word} grünzwirbel'), [])
        for word in ('or', 'oder', 'and', 'und', 'not', 'nicht', 'Oder'):
            with self.subTest(word=word):
                self.assertIsNone(word_operator(word))
                self.assertFalse(has_operators(word))
                self.assertEqual(eligible(word), len(word) >= 4)
                self.assertEqual(menu_word(word), len(word) >= 4)
                expected = ['zwirbelquast', 'grünzwirbel']
                if len(word) >= 5:
                    expected.append(word)
                text = f'zwirbelquast {word} grünzwirbel'
                self.assertEqual(spelling_words(text), expected)
                self.assertEqual(content_words(text), expected)
        for query in ('(zwirbelquast)', 'zwirbelquast*', 'zwirbelquast?',
                      '+zwirbelquast', '-zwirbelquast', '!zwirbelquast',
                      'zwirbelquast|grünzwirbel', 'zwirbelquast&grünzwirbel'):
            with self.subTest(query=query):
                self.assertEqual(spelling_words(query), [])
                self.assertEqual(content_words(query), [])
        self.assertEqual(spelling_words('"ODER" zwirbelquast'), ['zwirbelquast'])


    def test_lowercase_words_stay_literal_in_search_and_word_line(self):
        from document_search.search.expansion import expansion_words
        from document_search.search.interpretation import OPERATOR, TERM, interpret
        from document_search.search.nas_query import NasQuery
        from document_search.search.query import compile_query

        for syntax in ('simple', 'boolean'):
            with self.subTest(syntax=syntax):
                segments = interpret('Oder rechnung nicht angebot and versand', syntax=syntax)
                self.assertEqual([s.text for s in segments if s.kind == TERM],
                                 ['Oder', 'rechnung', 'nicht', 'angebot', 'and', 'versand'])
                self.assertFalse(any(s.kind == OPERATOR for s in segments))
        self.assertEqual(compile_query('rechnung or angebot'), '(rechnung && or && angebot)')
        self.assertEqual(compile_query('rechnung ODER angebot'), '(rechnung || angebot)')
        self.assertEqual(expansion_words(NasQuery(text='rechnung nicht angebot')), ('rechnung', 'nicht', 'angebot'))
        # Auftrag 44 O3 (1): Wörter neben NICHT bekommen Begriffe, Wörter unter NICHT nie.
        self.assertEqual(expansion_words(NasQuery(text='rechnung NICHT angebot')), ('rechnung',))
        related = self.window.search_flow_part.related
        items = related.line_items('rechnung nicht angebot')
        self.assertEqual([item['text'] for item in items], ['rechnung', '·', 'nicht', '·', 'angebot'])
        self.assertTrue(items[2]['key'].startswith('w:'))
        self.assertEqual(related.line_items('Oder rechnung')[0]['text'], 'Oder')
