import unittest

from document_search.search.query import compile_query
from document_search.search.query_warnings import slow_query_kinds, slow_query_warning


class QueryWarningTests(unittest.TestCase):
    def test_measured_slow_forms_are_detected(self):
        self.assertEqual(slow_query_kinds("?rlaub"), ["leading_question"])
        self.assertEqual(slow_query_kinds("Urlaub~"), ["fuzzy"])
        self.assertEqual(slow_query_kinds("Urlaub~2"), ["fuzzy"])
        self.assertEqual(
            slow_query_kinds("?rlaub && Rechnung~"), ["leading_question", "fuzzy"]
        )
        self.assertEqual(slow_query_kinds("(Rechnung || ?rlaub)"), ["leading_question"])
        self.assertEqual(slow_query_kinds("Rechnung -?rlaub"), ["leading_question"])

    def test_fast_or_literal_forms_do_not_warn(self):
        for text in (
            "Urla*",
            "Urlau?",
            "Urlaub",
            '"?rlaub Urlaub~"',
            "Urlaub\\~",
            "",
            None,
        ):
            self.assertEqual(slow_query_kinds(text), [], text)

    def test_boolean_translation_escapes_tilde_so_only_the_sent_text_counts(self):
        self.assertEqual(slow_query_kinds(compile_query("Urlaub~")), [])
        self.assertEqual(slow_query_kinds(compile_query("?rlaub")), ["leading_question"])

    def test_message_names_the_cause_and_a_fast_alternative(self):
        message = slow_query_warning("?rlaub Urlaub~")
        self.assertIn("“?” at the start of a word", message)
        self.assertIn("“~”", message)
        self.assertIn("Urla*", message)
        self.assertEqual(slow_query_warning("Urlaub"), "")


if __name__ == "__main__":
    unittest.main()
