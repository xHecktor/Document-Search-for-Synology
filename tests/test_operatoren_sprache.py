"""Both operator vocabularies work independently of the interface language."""

from types import SimpleNamespace
import unittest

from PySide6.QtWidgets import QApplication

from document_search.i18n import using_language
from document_search.search.expansion import expanded_text
from document_search.search.expression import (
    Function, Group, interface_operators, operator_names, parse_expression, word_operator,
)
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.search.native_time import native_request
from document_search.ui.search_bar import SearchInput
from document_search.ui.search_bar_marks import SubmittedMarks
from document_search.ui.search_formula import typed_items
from document_search.ui.search_help import rows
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

    def test_operator_display_falls_back_to_english(self):
        for language in (None, 'pseudo', 'unknown'):
            with self.subTest(language=language), using_language(self.app, language):
                self.assertEqual(tuple(interface_operators().names.values()), ('OR', 'AND', 'NOT'))
                self.assertEqual(interface_operators().separator, ';')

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

        keyword = native_request(text, query.keyword)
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
