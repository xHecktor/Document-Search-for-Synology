"""Both operator vocabularies work independently of the interface language."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from document_search import language_session
from document_search.i18n import using_language
from document_search.search.expansion import expanded_text
from document_search.search.expression import (
    ExpressionError, Function, Group, interface_operators, operator_names, parse_expression, word_operator,
)
from document_search.search.interpretation import interpret
from document_search.search.nas_query import NasQuery
from document_search.search.query import compile_query
from document_search.search.result_filters import ResultFilters
from document_search.search.native_time import native_request
from document_search.ui.search_bar import SearchInput
from document_search.ui.search_bar_marks import SubmittedMarks
from document_search.ui.search_formula import typed_items
from document_search.ui.search_help import operator_languages_note, operator_note, rows
from document_search.ui.search_operator_hint import completion_at, operator_hint_at
from tests import test_ui


def tree_shape(node):
    if isinstance(node, Function):
        return node.operator, node.form, tuple(map(tree_shape, node.arguments))
    if isinstance(node, Group):
        return tree_shape(node.child)
    return node.value


class OperatorLanguageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_operator_tree_and_nas_request_are_language_independent(self):
        for alternatives, keyword in (
            (('ODER(a; b)', 'OR(a; b)'), '(a || b)'),
            (('UND(a; NICHT(ODER(b; c)))', 'AND(a; NOT(OR(b; c)))',
              'UND(a; NOT(ODER(b; c)))'), '(a && !(b || c))'),
            (('a UND NICHT b ODER c', 'a AND NOT b OR c',
              'a AND NICHT b ODER c'), '((a && !b) || c)'),
        ):
            baseline = {text: parse_expression(text) for text in alternatives}
            expected_shape = tree_shape(baseline[alternatives[0]].root)
            for language in ('de', 'en', 'pseudo'):
                with using_language(self.app, language):
                    for text in alternatives:
                        with self.subTest(language=language, text=text):
                            expression = parse_expression(text, language=language)
                            self.assertEqual(expression, baseline[text])
                            self.assertEqual(tree_shape(expression.root), expected_shape)
                            self.assertEqual(native_request(text, NasQuery(syntax='boolean').keyword), (keyword, []))
                            native = (text if text == 'a AND NOT b OR c' else keyword)
                            self.assertEqual(native_request(text, NasQuery().keyword), (native, []))

    def test_display_uses_operator_names_from_the_current_interface(self):
        for language, names, word, help_pattern, alternative in (
            ('de', ('ODER', 'UND', 'NICHT'), 'Wort', 'ODER(Rechnung; Quittung)', 'ODER(a; Begriff)'),
            ('en', ('OR', 'AND', 'NOT'), 'Word', 'OR(invoice; receipt)', 'OR(a; term)'),
        ):
            with self.subTest(language=language), using_language(self.app, language):
                either, both, negated = names
                self.assertEqual(typed_items('ODER(a; AND(b; NOT(c)))')[1],
                                 f'{either}(a; {both}(b; {negated}(c)))')
                self.assertEqual(rows()[1][0], help_pattern)
                text = 'ODER(a; '
                tokens = parse_expression(text).tokens
                self.assertEqual(operator_hint_at(tokens, len(text)),
                                 (f'ODER({word}1; <b>[{word}2]</b>; …)', 0))
                self.assertEqual(completion_at('O', 1, ()), ((either,), 0, 1))
                self.assertEqual(completion_at('OD', 2, ())[0], (either,) if language == 'de' else ())

                field = SearchInput()
                field.setText('a')
                field.setCursorPosition(0)
                actions = {action.data(): action for action in field.operator_actions()}
                actions['alternative'].trigger()
                self.assertEqual(field.text(), alternative)

    def test_insertions_keep_existing_functions_in_either_language(self):
        for language, text, either, negated in (
            ('de', 'OR(a; b)', 'ODER', 'NICHT'),
            ('en', 'ODER(a; b)', 'OR', 'NOT'),
        ):
            with self.subTest(language=language), using_language(self.app, language):
                field = SearchInput()
                field.setText(text)
                field.setCursorPosition(text.index('a'))
                action = next(action for action in field.operator_actions() if action.data() == 'exclude')
                action.trigger()
                original_name = text.split('(', 1)[0]
                self.assertEqual(field.text(), f'{original_name}({negated}(a); b)')
                variants = (None, SimpleNamespace(source_word='a', related_word='c', excluded=False))
                self.assertEqual(expanded_text(text, variants), f'{original_name}({either}(a; c); b)')

    def test_placeholders_in_both_languages_are_left_out_of_the_request(self):
        for language in ('de', 'en'):
            with self.subTest(language=language), using_language(self.app, language):
                for text in ('a Wort1 [Wort2] …', 'OR(a; Word1; [Word2]; …)'):
                    self.assertEqual(native_request(text, NasQuery().keyword), ('a', []))

                field = SearchInput()
                bar = SubmittedMarks()
                bar.search_input = field
                term = 'Begriff' if language == 'de' else 'term'
                field.setText(term)
                action = next(action for action in field.operator_actions() if action.data() == 'alternative')
                action.trigger()
                self.assertEqual(field.selectionStart(), field.text().rindex(term))
                self.assertEqual(native_request(bar.search_text(), NasQuery().keyword), (term, []))

                for pattern, _, _, insertion, placeholder, _ in rows():
                    with self.subTest(pattern=pattern):
                        field.setText('a')
                        field.setCursorPosition(1)
                        field.insert_pattern(insertion, placeholder)
                        request = native_request(bar.search_text(), NasQuery().keyword)[0]
                        self.assertNotIn(placeholder, request)
                        self.assertNotIn('*', request)
                        self.assertIn('a', request)

    def test_search_help_explains_both_function_vocabularies_and_previous_forms(self):
        for language, legacy in (('de', ('!Wort', '-Wort')), ('en', ('!word', '-word'))):
            with self.subTest(language=language), using_language(self.app, language):
                for name in ('OR', 'AND', 'NOT', *legacy):
                    self.assertIn(name, operator_note())
                self.assertIn('ODER, UND, NICHT / OR, AND, NOT', operator_languages_note())

    def test_operator_display_falls_back_to_english(self):
        for language in (None, 'pseudo', 'unknown'):
            with self.subTest(language=language), using_language(self.app, language):
                self.assertEqual(tuple(interface_operators().names.values()), ('OR', 'AND', 'NOT'))
                self.assertEqual(interface_operators().separator, ';')

    def test_parser_diagnostics_render_after_worker_parsing(self):
        cases = (
            ('""', 'empty_phrase', 'Eine Suchphrase ist leer', 'A search phrase is empty'),
            ('"a', 'quote_completed', 'Anführungszeichen ergänzt', 'Closing quotation mark added'),
            ('(a; b)', 'separator_outside_call', '„;“ ist nur als Argumenttrenner in einer Funktion erlaubt',
             '“;” can only separate arguments in a function'),
            ('OR (a; b)', 'separator_outside_call',
             'Für die Funktion die Klammer direkt nach OR schreiben: ODER(…; …)',
             'Put the opening parenthesis immediately after OR to call the function: OR(…; …)'),
            ('a\\', 'escape', 'Ein Escape-Zeichen benötigt ein folgendes Zeichen',
             'An escape character must be followed by another character'),
            ('(' * 25 + 'a', 'depth', 'Die Suchbedingung ist zu tief verschachtelt',
             'The search condition is nested too deeply'),
            ('ODER()', 'empty_argument', 'ODER erwartet ein Suchwort als Argument',
             'ODER expects a search term as an argument'),
            ('OR(a;)', 'empty_argument', 'OR erwartet ein Suchwort als Argument',
             'OR expects a search term as an argument'),
            ('NICHT(a; b)', 'not_arity', 'NICHT erwartet ein Argument. Für „weder noch“: NICHT(ODER(…; …))',
             'NICHT expects one argument. For “neither nor”: NOT(OR(…; …))'),
            ('OR(a; b', 'paren_completed', 'Klammer ergänzt', 'Closing parenthesis added'),
            ('OR(a, b)', 'separator', 'Argumente mit ; trennen', 'Separate arguments with ;'),
            ('a)', 'unexpected_close', 'Schließende Klammer ohne öffnende Suchbedingung',
             'Closing parenthesis without an opening search condition'),
            ('a UND', 'missing_operand', '„UND“ ohne passenden Suchbegriff', '“UND” without a matching search term'),
            ('(', 'missing_operand', 'Suchoperator ohne passenden Suchbegriff',
             'Search operator without a matching search term'),
            ('a' * 1025, 'text_limit', 'Suchtext darf höchstens 1024 Zeichen enthalten',
             'Search text may contain at most 1024 characters'),
            ('[Word2]', 'placeholder', 'Platzhalter durch Suchwörter ersetzen', 'Replace placeholders with search terms'),
        )
        with using_language(self.app, None), ThreadPoolExecutor() as worker:
            parsed = list(worker.map(parse_expression, (text for text, *_ in cases)))
            segments = list(worker.map(interpret, ('a OR', '?a', 'a not b', 'a 2024')))

        for result, (text, code, de, en) in zip(parsed, cases, strict=True):
            with self.subTest(text=text):
                diagnostic, = result.diagnostics
                self.assertEqual(diagnostic.code, code)
                for language, message in (('de', de), ('en', en)):
                    with using_language(self.app, language):
                        self.assertEqual(diagnostic.message, message)
                        if diagnostic.blocking:
                            with self.assertRaises(ExpressionError) as raised:
                                result.require_valid()
                            self.assertEqual(str(raised.exception), message)
        for language, messages in (
            ('de', ('„OR“ ohne passenden Suchbegriff', 'Langsame Suche', 'Als Verknüpfung NOT schreiben',
                    'Datumsfilter (Änderung, Erstellung, Nutzung oder Dateiname)')),
            ('en', ('“OR” without a matching search term', 'Slow search', 'Write NOT as an operator',
                    'Date filter (modification, creation, access or filename)')),
        ):
            with using_language(self.app, language):
                self.assertEqual(tuple(result[-1].meaning for result in segments), messages)

    def test_request_limit_error_uses_the_current_language(self):
        with patch('document_search.search.query.MAX_REQUEST', 1):
            with self.assertRaises(ExpressionError) as raised:
                compile_query('a b')
        self.assertEqual(raised.exception.diagnostic.code, 'request_limit')
        for language, message in (('de', 'Die Suchbedingung ist zu umfangreich'),
                                  ('en', 'The search condition is too extensive')):
            with using_language(self.app, language):
                self.assertEqual(str(raised.exception), message)

    def test_word_operators_require_uppercase_and_calls_require_adjacency(self):
        for language in ('de', 'en', 'pseudo'):
            with self.subTest(language=language), using_language(self.app, language):
                self.assertEqual(operator_names(), {'ODER': 'OR', 'UND': 'AND', 'NICHT': 'NOT',
                                                    'OR': 'OR', 'AND': 'AND', 'NOT': 'NOT'})
                self.assertEqual(word_operator('ODER'), 'OR')
                self.assertIsNone(word_operator('oder'))
                self.assertEqual(parse_expression('a OR (b c)').root.form, 'infix')
                self.assertEqual(parse_expression('a OR(b; c)').root.form, 'implicit')
                self.assertEqual(parse_expression('NICHT(b)', legacy=True).root.form, 'prefix')
                self.assertEqual(parse_expression('NOT(b)', native=True).root.form, 'prefix')


class StoredOperatorLanguageTests(unittest.TestCase):
    setUpClass = classmethod(test_ui.UiTests.setUpClass.__func__)
    setUp = test_ui.UiTests.setUp
    tearDown = test_ui.UiTests.tearDown
    wait = test_ui.UiTests.wait

    def test_a_previously_migrated_search_keeps_protected_words(self):
        store = self.window.saved_store
        text = r'a \ODER b \UND c \NICHT d'
        source = 'a ODER b UND c NICHT d'
        query = NasQuery(text=text, legacy_text=source)
        store.save_query('synthetic', query, ResultFilters())
        before = store.path.read_bytes()
        for language in ('de', 'en', 'pseudo'):
            with self.subTest(language=language), using_language(self.app, language):
                restored = NasQuery.from_dict(store.documents()['synthetic']['nas_query'])
                self.assertEqual(restored.text, text)
                expression = parse_expression(restored.text)
                self.assertEqual([node.value for node, _ in expression.terms()], source.split())
                self.assertEqual(native_request(restored.search_text, restored.keyword, legacy=True), (source, []))
        self.assertEqual(store.path.read_bytes(), before)

    def test_language_restart_keeps_an_inserted_placeholder_out_of_the_request(self):
        window = self.window
        field = window.search_input
        settings = window.settings_store.path
        with using_language(self.app, 'de'):
            field.setText('a')
            action = next(action for action in field.operator_actions() if action.data() == 'alternative')
            action.trigger()
            exchange = language_session.write_session(settings, language_session.capture(window))
        with using_language(self.app, 'en'):
            field.clear()
            language_session.restore(window, language_session.consume(settings, exchange.name))
            self.assertEqual(field.text(), 'ODER(a; Begriff)')
            query = window.prepared_query()
            self.assertEqual(native_request(query.text, query.keyword), ('a', []))

    def test_saved_search_and_history_restore_the_mixed_input_in_either_language(self):
        window = self.window
        field = window.search_input
        controller = window.query_bar_part
        text = 'ODER(a;  NOT(b)) UND c'
        with using_language(self.app, 'de'):
            field.setText(text)
            query = window.prepared_query()
            self.assertEqual(query.text, text)
            window.saved_store.save_query('synthetic', query, ResultFilters())
            window.search_history.add_query(query, ResultFilters())
            settings_path = window.settings_store.path
            exchange = language_session.write_session(settings_path, language_session.capture(window))

        keyword = native_request(text, query.keyword)
        with using_language(self.app, 'en'):
            field.clear()
            state = language_session.consume(settings_path, exchange.name)
            language_session.restore(window, state)
            controller.update_interpretation()
            self.assertEqual(field.text(), text)
            self.assertEqual(window.search_bar.word_line.full_text(), 'OR(a; NOT(b)) · c')

        for language, formula in (('en', 'OR(a; NOT(b)) · c'), ('de', 'ODER(a; NICHT(b)) · c')):
            with self.subTest(language=language), using_language(self.app, language):
                saved = window.saved_store.documents()['synthetic']
                history = window.search_history.entries()[0]
                for entry, load in ((saved, controller.load_saved_search),
                                    (history, controller.load_history_entry)):
                    self.assertEqual(entry['nas_query']['text'], text)
                    field.clear()
                    load(entry)
                    controller.update_interpretation()
                    self.assertEqual(field.text(), text)
                    self.assertEqual(window.search_bar.word_line.full_text(), formula)
                    restored = window.prepared_query()
                    self.assertEqual(native_request(restored.text, restored.keyword), keyword)
        self.assertFalse(self.transport.requests)


if __name__ == '__main__':
    unittest.main()
