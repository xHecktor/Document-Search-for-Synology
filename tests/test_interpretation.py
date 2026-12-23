"""Plain-language reading of the search text; it never changes the request."""

import ast
from datetime import datetime
from pathlib import Path
import unittest

from PySide6.QtWidgets import QApplication

from document_search.i18n import using_language, using_region
from document_search.search.interpretation import (
    DATE,
    ERROR,
    TERM,
    WARNING,
    blocking_errors,
    describe,
    interpret,
    plain_text,
)
from document_search.search.native_time import native_request, native_rewrite, search_rewrite
from document_search.search.nas_query import NasQuery
from document_search.errors import ConfigurationError

NOW = datetime(2026, 10, 16, 17, 30, 12)
ROOT = Path(__file__).resolve().parents[1]

HELP_EXAMPLES = (
    "Urlaub Beispielland",
    "Urlaub OR Beispielland",
    "Urlaub || Beispielland",
    "Urlaub NOT Entwurf",
    "Urlaub !Entwurf",
    "Urlaub -Entwurf",
    "Urlaub (Beispielland OR Musterland)",
    '"genaue Phrase"',
    "Urla*",
    "Urlau?",
    "Urlaub 2024",
    "Urlaub 2019-2021",
    "Urlaub yesterday",
    "Urlaub monday",
    "Urlaub March 2024",
    "Urlaub 3 days ago",
    "?rlaub",
    "Urlaub~",
)


def test_texts():
    """Every literal search text used in test_native_time and test_query_warnings."""
    texts = set(HELP_EXAMPLES)
    for name in ("test_native_time.py", "test_query_warnings.py"):
        tree = ast.parse((ROOT / "tests" / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if 0 < len(node.value) <= 80 and "\n" not in node.value:
                    texts.add(node.value)
    return sorted(texts)


class InterpretationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(using_language(self.app, 'de'))

    def test_brief_example_reads_as_plain_german(self):
        segments = interpret("Urlaub AND (Beispielland OR Musterland) NOT Entwurf", now=NOW)
        self.assertEqual(
            plain_text(segments), "Urlaub und (Beispielland oder Musterland) ohne Entwurf"
        )
        self.assertEqual(blocking_errors(segments), [])
        self.assertIn(("oder", "operator"), describe(segments))

    def test_symbol_operators_have_the_same_reading(self):
        for text in (
            "Urlaub && (Beispielland || Musterland) !Entwurf",
            "+Urlaub +(Beispielland || Musterland) -Entwurf",
        ):
            self.assertEqual(
                plain_text(interpret(text, now=NOW)),
                "Urlaub und (Beispielland oder Musterland) ohne Entwurf",
                text,
            )

    def test_year_is_a_visible_date_filter(self):
        self.enterContext(using_region("de_DE"))
        segments = interpret("Urlaub 2024", now=NOW)
        dates = [s for s in segments if s.kind == DATE]
        self.assertEqual(len(dates), 1)
        self.assertEqual(dates[0].text, "2024")
        self.assertIn("Änderung, Erstellung, Nutzung oder Dateiname", dates[0].meaning)
        self.assertIn("01.01.2024", dates[0].detail)
        self.assertIn("31.12.2024", dates[0].detail)
        self.assertEqual(plain_text(segments).split(" · ")[0], "Urlaub")

    def test_quotes_protect_dates_while_native_reference_remains_available(self):
        segments = interpret('Urlaub "2024"', now=NOW)
        self.assertFalse([s for s in segments if s.kind == DATE])
        self.assertEqual(plain_text(segments), 'Urlaub und "2024"')
        self.assertEqual(native_request('Urlaub "2024"', str, [], NOW), ('Urlaub "2024"', []))
        # The historic native frontend audit is unchanged as a reference.
        self.assertEqual(native_rewrite('Urlaub "2024"', [], NOW)[0], 'Urlaub ""')
        self.assertTrue(blocking_errors(interpret('Urlaub ""', now=NOW)))

    def test_browser_audit_170_results_shape_the_reading(self):
        self.assertEqual(
            [s.text for s in interpret("Urlaub and Beispielland", now=NOW) if s.kind == TERM],
            ["Urlaub", "and", "Beispielland"],
        )
        self.assertFalse([s for s in interpret("Urlaub and Beispielland", now=NOW) if s.kind == WARNING])
        self.assertIn(
            "E-Mail (als zusammenhängender Begriff)", plain_text(interpret("E-Mail", now=NOW))
        )
        self.assertFalse(blocking_errors(interpret("Urlaub and", now=NOW)))

    def test_date_segments_match_the_native_rewrite_for_every_known_text(self):
        for text in test_texts():
            with self.subTest(text=text):
                segments = interpret(text, now=NOW)
                try:
                    compounds = search_rewrite(text, [], NOW)[1]
                except ConfigurationError:
                    self.assertTrue(blocking_errors(segments))
                    continue
                self.assertEqual(
                    len([s for s in segments if s.kind == DATE]), len(compounds)
                )

    def test_interpretation_never_changes_the_request(self):
        for text in test_texts():
            for syntax in ("simple", "boolean"):
                with self.subTest(text=text, syntax=syntax):
                    try:
                        query = NasQuery(text=text, syntax=syntax)
                    except Exception:
                        continue
                    try:
                        before = native_request(text, query.keyword, query.criteria(), NOW)
                    except ConfigurationError:
                        self.assertTrue(blocking_errors(interpret(text, syntax=syntax, now=NOW)))
                        continue
                    interpret(text, syntax=syntax, now=NOW)
                    after = native_request(text, query.keyword, query.criteria(), NOW)
                    self.assertEqual(before, after)

    def test_only_certain_failures_block(self):
        for text, message in (
            ("Urlaub)", "Schließende Klammer ohne öffnende"),
            ("Urlaub AND", "ohne passenden Suchbegriff"),
            ("OR Urlaub", "ohne passenden Suchbegriff"),
            ("Urlaub OR OR Beispielland", "ohne passenden Suchbegriff"),
            ('""', "Suchphrase ist leer"),
            ("Urlaub NOT", "ohne passenden Suchbegriff"),
        ):
            with self.subTest(text=text):
                errors = blocking_errors(interpret(text, now=NOW))
                self.assertTrue(errors)
                self.assertIn(message, errors[0].meaning)
        for text in ("E-Mail", "Rechnung-2024", "C++", "Urlaub UND Beispielland"):
            with self.subTest(text=text):
                self.assertEqual(blocking_errors(interpret(text, now=NOW)), [])

    def test_german_operator_words_are_interpreted_and_translated(self):
        text = "Urlaub UND Beispielland"
        segments = interpret(text, now=NOW)
        self.assertEqual(plain_text(segments), "Urlaub und Beispielland")
        self.assertFalse(any(s.extra.get("kind") == "german_operator" for s in segments))
        self.assertEqual(NasQuery(text=text).keyword(text), "(Urlaub && Beispielland)")

    def test_missing_closing_punctuation_is_a_nonblocking_hint(self):
        for text, message in (("(Urlaub", "Klammer ergänzt"), ('"offen', "Anführungszeichen ergänzt")):
            with self.subTest(text=text):
                segments = interpret(text, now=NOW)
                self.assertFalse(blocking_errors(segments))
                self.assertIn(message, [s.meaning for s in segments if s.kind == WARNING])

    def test_lowercase_or_and_not_offer_uppercase_correction(self):
        for word, after in (("or", "angebot"), ("not", "entwurf")):
            text = f"rechnung {word} {after}"
            with self.subTest(text=text):
                segments = interpret(text, now=NOW)
                self.assertEqual([s.text for s in segments if s.kind == TERM], text.split())
                hints = [s for s in segments if s.kind == WARNING]
                self.assertEqual(len(hints), 1)
                hint = hints[0]
                replacement = word.upper()
                self.assertEqual(hint.extra["kind"], "lowercase_operator")
                self.assertEqual(hint.extra["replacement"], replacement)
                self.assertEqual(hint.extra["corrected"], f"rechnung {replacement} {after}")
                self.assertEqual(hint.meaning, f"Als Verknüpfung {replacement} schreiben")
                self.assertEqual(
                    hint.detail,
                    f"„{word}“ wird als Wort gesucht. Als Verknüpfung {replacement} schreiben.",
                )

    def test_lowercase_operator_hint_requires_two_words_and_simple_syntax(self):
        for text, syntax in (
            ("or rechnung", "simple"),
            ("rechnung not", "simple"),
            ('rechnung "or" angebot', "simple"),
            ("rechnung or angebot", "boolean"),
            ("rechnung not entwurf", "boolean"),
            ("rechnung Or angebot", "simple"),
            ("rechnung and angebot", "simple"),
            ("rechnung und angebot", "simple"),
            ("rechnung oder angebot", "simple"),
            ("rechnung nicht angebot", "simple"),
        ):
            with self.subTest(text=text, syntax=syntax):
                segments = interpret(text, syntax=syntax, now=NOW)
                self.assertFalse(any(s.extra.get("kind") == "lowercase_operator" for s in segments))

    def test_slow_syntax_is_part_of_the_reading(self):
        segments = interpret("?rlaub", now=NOW)
        slow = next(s for s in segments if s.extra.get("kind") == "slow")
        self.assertIn("„?“ am Wortanfang", slow.detail)
        self.assertFalse(slow.blocking)
        self.assertFalse(
            any(s.extra.get("kind") == "slow" for s in interpret("Urla* Urlau?", now=NOW))
        )

    def test_date_text_is_cut_out_of_words_as_natively(self):
        segments = interpret("Rechnung-2024", now=NOW)
        self.assertEqual(plain_text(segments).split(" · ")[0], "Rechnung-")
        self.assertEqual(native_rewrite("Rechnung-2024", [], NOW)[0], "Rechnung-")

    def test_errors_and_empty_text(self):
        self.assertEqual(interpret("", now=NOW), [])
        self.assertEqual(interpret(None), [])
        self.assertEqual([s.kind for s in interpret("   ", now=NOW)], [])
        self.assertTrue(all(s.kind != ERROR for s in interpret("Urlaub", now=NOW)))


if __name__ == "__main__":
    unittest.main()
