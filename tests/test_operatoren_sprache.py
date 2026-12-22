"""Both operator vocabularies work independently of the interface language."""

import unittest

from PySide6.QtWidgets import QApplication

from document_search.i18n import using_language
from document_search.search.expression import Function, Group, operator_names, parse_expression, word_operator
from document_search.search.nas_query import NasQuery
from document_search.search.native_time import native_request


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


if __name__ == '__main__':
    unittest.main()
