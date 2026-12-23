"""O1 examples from Entwurf 0500d and the production parser routes."""

from datetime import datetime
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtWidgets import QApplication

from document_search.i18n import using_language
from document_search.search.content_spellings import content_words
from document_search.search.expansion import expansion_words
from document_search.search.expression import ExpressionError, Function, Span, parse_expression
from document_search.search.match_source import classify_source
from document_search.search.name_spellings import spelling_words
from document_search.search.nas_query import NasQuery
from document_search.search.native_time import native_request, native_rewrite
from document_search.search.query import compile_query, positive_terms
from document_search.testlauf_44_o1 import LIVE, SYNTHETIC, action
from document_search.testlauf_validation import validate_extended
from document_search.errors import ConfigurationError


EXAMPLES = (
    ('Strom ODER(Rechnung; Abrechnung)', '(Strom && (Rechnung || Abrechnung))',
     ['Strom', 'Rechnung', 'Abrechnung']),
    ('ODER(hallo esel; test)', '((hallo && esel) || test)', ['hallo', 'esel', 'test']),
    ('ODER(„Vertrag Miete“; Kündigung)', '("Vertrag Miete" || Kündigung)', ['Vertrag Miete', 'Kündigung']),
    ('Rechnung OR Angebot Strom NOT Entwurf', '(Rechnung || (Angebot && Strom && !Entwurf))',
     ['Rechnung', 'Angebot', 'Strom']),
    ('Tom or Jerry', '(Tom && or && Jerry)', ['Tom', 'or', 'Jerry']),
    ('ODER(Rechnung; Angebot', '(Rechnung || Angebot)', ['Rechnung', 'Angebot']),
    ('ODER(2024; Rechnung) Strom', '((2024 || Rechnung) && Strom)', ['2024', 'Rechnung', 'Strom']),
    ('ODER(Rechnung Strom NICHT(Entwurf); Abrechnung Nebenkosten; Angebot ODER(Stadtwerke; Beispielwerk) NICHT(Kopie))',
     '((Rechnung && Strom && !Entwurf) || (Abrechnung && Nebenkosten) || (Angebot && (Stadtwerke || Beispielwerk) && !Kopie))',
     ['Rechnung', 'Strom', 'Abrechnung', 'Nebenkosten', 'Angebot', 'Stadtwerke', 'Beispielwerk']),
)


class OperatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(using_language(self.app, 'de'))

    def test_examples_from_the_design(self):
        runner = SimpleNamespace(extra={})
        for text, query, words in EXAMPLES:
            with self.subTest(text=text):
                step = dict(aktion=SYNTHETIC, suchtext=text, anfrage=query, woerter=words)
                if text == 'ODER(Rechnung; Angebot':
                    step['hinweis'] = 'Klammer ergänzt'
                validate_extended(step)
                action(runner, step)
        for text, span, message in (
            ('NICHT(Entwurf; Kopie)', [13, 14], 'NICHT erwartet ein Argument. Für „weder noch“: NICHT(ODER(…; …))'),
            ('ODER(Rechnung, Angebot)', [13, 14], 'Argumente mit ; trennen'),
        ):
            with self.subTest(text=text):
                step = dict(aktion=SYNTHETIC, suchtext=text, fehler=message, woerter=[])
                validate_extended(step)
                action(runner, step)
                self.assertEqual(runner.extra['meldungsbereiche'], [span])
                with self.assertRaises(ConfigurationError):
                    NasQuery().keyword(text)

    def test_previous_forms_and_english_function_names_compile_the_same(self):
        for word, german, symbol in [('OR', 'ODER', '||'), ('AND', 'UND', '&&'), ('NOT', 'NICHT', '!')]:
            with self.subTest(word=word):
                if word == 'NOT':
                    alternatives = [f'Rechnung {name} Angebot' for name in (word, german, symbol, '-')]
                    alternatives.extend(f'Rechnung {name}(Angebot)' for name in (word, german))
                else:
                    alternatives = [f'Rechnung {name} Angebot' for name in (word, german, symbol)]
                    alternatives.extend(f'{name}(Rechnung; Angebot)' for name in (word, german))
                self.assertEqual(len({compile_query(text) for text in alternatives}), 1)
        self.assertEqual(compile_query('Strom +(Rechnung OR Abrechnung)'), compile_query(EXAMPLES[0][0]))
        self.assertEqual(compile_query('ODER(“Vertrag Miete”; Kündigung)'), compile_query(EXAMPLES[2][0]))
        self.assertEqual(compile_query(r'ODER(a\,b; c\;d)'), r'(a\,b || c\;d)')
        self.assertEqual(positive_terms('Notiz oder Rechnung'), ['Notiz', 'oder', 'Rechnung'])
        self.assertEqual(positive_terms('oder (Notiz Rechnung)'), ['oder', 'Notiz', 'Rechnung'])

    def test_design_examples_with_a_space_before_the_bracket(self):
        runner = SimpleNamespace(extra={})
        for text, name, example in (
            ('Strom ODER (Rechnung; Abrechnung)', 'ODER', 'ODER(…; …)'),  # Bild 1
            ('ODER („Vertrag Miete“; Kündigung)', 'ODER', 'ODER(…; …)'),  # Bild 3
            ('NICHT (Entwurf ; Kopie)', 'NICHT', 'NICHT(…)'),  # Bild 7
            ('Urlaub ODER (Beispielland; Musterland) NICHT (Camping)', 'ODER', 'ODER(…; …)'),  # Bild 13
            ('UND (Rechnung; Abrechnung)', 'UND', 'UND(…; …)'),
            ('ODER(a; OR (b; c))', 'OR', 'ODER(…; …)'),
        ):
            with self.subTest(text=text):
                message = f'Für die Funktion die Klammer direkt nach {name} schreiben: {example}'
                position = text.rindex(';')
                step = dict(aktion=SYNTHETIC, suchtext=text, fehler=message, woerter=[])
                validate_extended(step)
                action(runner, step)
                self.assertEqual(runner.extra['meldungsbereiche'], [[position, position + 1]])
                with self.assertRaises(ExpressionError) as error:
                    native_request(text, NasQuery().keyword)
                self.assertEqual(error.exception.diagnostic.span, Span(position, position + 1))

    def test_only_function_arguments_split_on_unescaped_semicolons(self):
        for text in ('( Beispielland; Musterland )', 'A (B; C)',
                     '  SYNOMDSearchFileName:(B; C)', 'ODER((b; c); d)'):
            with self.subTest(text=text):
                with self.assertRaises(ExpressionError) as error:
                    native_request(text, str)
                position = text.index(';')
                self.assertEqual(error.exception.diagnostic.code, 'separator_outside_call')
                self.assertEqual(error.exception.diagnostic.span, Span(position, position + 1))

        for text, expected in (
            ('A ODER (B C)', '(A || (B && C))'),
            ('A UND (B C)', '(A && (B && C))'),
            ('NICHT (Entwurf Kopie)', '!(Entwurf && Kopie)'),
            (r'Rechnung\;Abrechnung', r'Rechnung\;Abrechnung'),
            ('„Rechnung; Abrechnung“', '"Rechnung; Abrechnung"'),
            ('"Rechnung; Abrechnung"', '"Rechnung; Abrechnung"'),
            (r'ODER(Rechnung\;Abrechnung; Vertrag)', r'(Rechnung\;Abrechnung || Vertrag)'),
        ):
            with self.subTest(text=text):
                self.assertEqual(compile_query(text), expected)
                self.assertEqual(native_request(text, NasQuery().keyword)[0], expected)

    def test_unparenthesized_semicolons_keep_the_previous_search_behavior(self):
        now = datetime(2026, 12, 9)
        _, year_criteria = native_rewrite('2024', now=now)
        for text, words, simple, boolean, criteria in (
            ('Rechnung;2024', ['Rechnung;2024'], 'Rechnung;', 'Rechnung;', year_criteria),
            ('Müller;Schmidt Vertrag', ['Müller;Schmidt', 'Vertrag'],
             'Müller;Schmidt Vertrag', '(Müller;Schmidt && Vertrag)', []),
            ('Rechnung 2024;', ['Rechnung', '2024;'], 'Rechnung ;', '(Rechnung && ;)', year_criteria),
            ('(Rechnung) ; Vertrag', ['Rechnung', ';', 'Vertrag'],
             '(Rechnung) ; Vertrag', '((Rechnung) && ; && Vertrag)', []),
        ):
            with self.subTest(text=text):
                expression = parse_expression(text)
                self.assertEqual(expression.diagnostics, ())
                self.assertEqual([node.value for node, _ in expression.terms()], words)
                for syntax, keyword in (('simple', simple), ('boolean', boolean)):
                    query = NasQuery(text=text, syntax=syntax)
                    self.assertEqual(native_request(text, query.keyword, now=now), (keyword, criteria))

    def test_literal_semicolon_survives_finder_match_source_detection(self):
        keyword = compile_query('Müller;Schmidt ODER Vertrag')
        self.assertEqual(classify_source('Müller;Schmidt.pdf', keyword), 'name')
        self.assertEqual(classify_source('Vertrag.pdf', keyword, content=True), 'both')

    def test_ranges_recovery_and_dates_in_the_production_request(self):
        text = 'ODER(„Text'
        expression = parse_expression(text)
        self.assertIsInstance(expression.root, Function)
        self.assertEqual(expression.root.opening, Span(4, 5))
        self.assertEqual(expression.root.arguments[0].span, Span(5, 10))
        self.assertEqual([item.code for item in expression.diagnostics], ['quote_completed', 'paren_completed'])
        self.assertIsNone(expression.root.closing)
        self.assertEqual(compile_query(text), '"Text"')

        text = 'ODER(2024; Rechnung) Strom 2025'
        query = NasQuery(text=text)
        now = datetime(2026, 12, 9)
        keyword, criteria = native_request(text, query.keyword, now=now)
        self.assertEqual(keyword, '((2024 || Rechnung) && Strom)')
        self.assertEqual([row['compound'][3]['value'] for row in criteria], ['2025'])
        self.assertEqual([d.span for d in parse_expression(text, dates=True, now=now).dates], [Span(27, 31)])

    def test_limits_and_incomplete_arguments(self):
        self.assertEqual(len(compile_query('a' * 1024)), 1024)
        for text in ('a' * 1025, 'ODER()', 'ODER(a;)', 'ODER(;a)', 'ODER(a;;b)', 'ODER(a) )'):
            with self.subTest(text=text), self.assertRaises(ConfigurationError):
                compile_query(text)

    def test_function_words_do_not_start_spelling_searches(self):
        text = 'ODER(zwirbelquast; grünzwirbel)'
        self.assertEqual(positive_terms(text), ['zwirbelquast', 'grünzwirbel'])
        self.assertEqual(spelling_words(text), [])
        self.assertEqual(content_words(text), [])
        # Auftrag 44 O3 (1): ähnliche Begriffe gibt es seither auch für Wörter in Funktionen.
        self.assertEqual(expansion_words(NasQuery(text=text)), ('zwirbelquast', 'grünzwirbel'))

    def test_live_step_compares_two_native_counts(self):
        runner = Mock(extra={})
        service = runner.window._runtime.service
        service.indicate.side_effect = [SimpleNamespace(file=42), SimpleNamespace(file=42)]
        current, previous = 'ODER(Rechnung; Angebot)', 'Rechnung OR Angebot'
        step = dict(aktion=LIVE, suchtext=current, alte_form=previous)
        validate_extended(step)
        action(runner, step)
        self.assertEqual(runner.extra, {'treffer_funktionsform': 42, 'treffer_alte_form': 42})
        self.assertEqual([call.args[0].text for call in service.indicate.call_args_list], [current, previous])
