import unittest
from datetime import datetime

from document_search.api.client import DsmClient
from document_search.search.query import compile_query
from document_search.search.native_time import (
    construct_keyword,
    native_request,
    native_rewrite,
    parse_dates,
)

NOW = datetime(2026, 10, 16, 17, 30, 12)


def ts(*parts):
    return int(datetime(*parts).timestamp())


def compound(start, end, text):
    value = "[{} TO {}]".format(start, end)
    return {
        "compound": [
            {"field": "SYNOMDContentModificationDate", "value": value},
            {"field": "SYNOMDFSCreationDate", "value": value},
            {"field": "SYNOMDLastUsedDate", "value": value},
            {"field": "SYNOMDSearchFileName", "value": text},
            {"field": "SYNOMDWildcard", "value": text},
        ]
    }


class NativeTimeTests(unittest.TestCase):
    def test_every_supported_family_has_a_recognised_help_example(self):
        from document_search.search.native_time import EXAMPLES, NOT_RECOGNISED, SUPPORTED

        self.assertEqual(set(EXAMPLES), set(SUPPORTED))
        for key, (example, label) in EXAMPLES.items():
            results = parse_dates(example, NOW)
            self.assertEqual([r.text.strip() for r in results], [example], key)
        for text in NOT_RECOGNISED:
            self.assertEqual(parse_dates(text, NOW), [], text)

    def test_year_becomes_local_calendar_year_compound(self):
        keyword, criteria = native_rewrite("Urlaub 2024", [], NOW)
        self.assertEqual(keyword, "Urlaub ")
        self.assertEqual(
            criteria,
            [compound(ts(2024, 1, 1), ts(2024, 12, 31, 23, 59, 59), "2024")],
        )

    def test_year_range_variants(self):
        for text in ("2019-2021", "2019~2021", "2019 to 2021", "2019 - 2021"):
            keyword, criteria = native_rewrite("Urlaub " + text, [], NOW)
            self.assertEqual(keyword.strip(), "Urlaub", text)
            self.assertEqual(
                criteria[0]["compound"][0]["value"],
                "[{} TO {}]".format(ts(2019, 1, 1), ts(2021, 12, 31, 23, 59, 59)),
                text,
            )

    def test_years_outside_native_bounds_stay_in_keyword(self):
        for text in ("Urlaub 1919", "Urlaub 2027", "x2024"):
            keyword, criteria = native_rewrite(text, [], NOW)
            self.assertEqual(criteria, [], text)
        # A reversed range is rejected as a whole; the scan then finds the later year.
        keyword, criteria = native_rewrite("Urlaub 2021-2019", [], NOW)
        self.assertEqual(keyword, "Urlaub 2021-")
        self.assertEqual(criteria[0]["compound"][3]["value"], "2019")

    def test_casual_days_use_local_midnight_to_end_of_day(self):
        cases = {
            "today": ((2026, 10, 16), (2026, 10, 16)),
            "yesterday": ((2026, 10, 15), (2026, 10, 15)),
            "tomorrow": ((2026, 10, 17), (2026, 10, 17)),
            "TODAY": ((2026, 10, 16), (2026, 10, 16)),
        }
        for word, (first, last) in cases.items():
            keyword, criteria = native_rewrite("Urlaub " + word, [], NOW)
            self.assertEqual(keyword, "Urlaub ", word)
            self.assertEqual(
                criteria[0]["compound"][0]["value"],
                "[{} TO {}]".format(ts(*first), ts(*last, 23, 59, 59)),
                word,
            )
            self.assertEqual(criteria[0]["compound"][3]["value"], word)

    def test_live_verified_forms_from_browser_audit_1_6_0(self):
        # Ranges observed in the native request on 16.10.2026 (a Friday).
        cases = {
            "Urlaub 2024/01/01~2024/12/31": ((2024, 1, 1), (2024, 12, 31)),
            "Urlaub 05/03/2024": ((2024, 5, 3), (2024, 5, 3)),
            "Urlaub March 2024": ((2024, 3, 1), (2024, 3, 1)),
            "Urlaub monday": ((2026, 10, 19), (2026, 10, 19)),
            "Urlaub 3 days ago": ((2026, 10, 13), (2026, 10, 13)),
        }
        for text, (first, last) in cases.items():
            keyword, criteria = native_rewrite(text, [], NOW)
            self.assertEqual(keyword, "Urlaub ", text)
            self.assertEqual(len(criteria), 1, text)
            self.assertEqual(
                criteria[0]["compound"][0]["value"],
                "[{} TO {}]".format(ts(*first), ts(*last, 23, 59, 59)),
                text,
            )
        self.assertEqual(native_rewrite("Urlaub last week", [], NOW), ("Urlaub last week", []))

    def test_live_verified_forms_from_browser_audit_1_6_2(self):
        # Measured on 16.10.2026: "March" -> 1 March 2027; "5 hours ago" at about
        # 18:54 -> 13:54:00-13:54:59.
        _, criteria = native_rewrite("Urlaub March", [], NOW)
        self.assertEqual(
            criteria[0]["compound"][0]["value"],
            "[{} TO {}]".format(ts(2027, 3, 1), ts(2027, 3, 1, 23, 59, 59)),
        )
        _, criteria = native_rewrite("Urlaub 5 hours ago", [], NOW)
        self.assertEqual(
            criteria[0]["compound"][0]["value"],
            "[{} TO {}]".format(ts(2026, 10, 16, 12, 30), ts(2026, 10, 16, 12, 30, 59)),
        )
        # Nearest also picks the past year when it is closer.
        self.assertEqual(parse_dates("august", NOW)[0].start.timestamp(), ts(2026, 8, 1))

    def test_weekday_is_nearest_and_ago_units(self):
        self.assertEqual(parse_dates("sat", NOW)[0].start.timestamp(), ts(2026, 10, 17))
        self.assertEqual(parse_dates("wednesday", NOW)[0].start.timestamp(), ts(2026, 10, 14))
        self.assertEqual(parse_dates("2 weeks ago", NOW)[0].start.timestamp(), ts(2026, 10, 2))
        self.assertEqual(parse_dates("a month ago", NOW)[0].start.timestamp(), ts(2026, 9, 16))
        self.assertEqual(parse_dates("1 year ago", NOW)[0].start.timestamp(), ts(2025, 10, 16))
        # Invalid month/day: only the year parser still matches.
        self.assertEqual([r.text for r in parse_dates("13/40/2024", NOW)], ["2024"])

    def test_dangling_operator_blocks_rewrite(self):
        self.assertEqual(native_rewrite("Urlaub && 2024", [], NOW), ("Urlaub && 2024", []))
        self.assertEqual(native_rewrite("2024 || Urlaub", [], NOW), ("2024 || Urlaub", []))

    def test_existing_criteria_come_first(self):
        base = [{"field": "SYNOMDExtension", "value": "pdf"}]
        _, criteria = native_rewrite("Urlaub 2024", base, NOW)
        self.assertEqual(criteria[0], base[0])
        self.assertIn("compound", criteria[1])
        self.assertEqual(base, [{"field": "SYNOMDExtension", "value": "pdf"}])

    def test_keyword_construction_matches_native_frontend(self):
        self.assertEqual(construct_keyword("*Urlaub  **x"), "Urlaub x")
        self.assertEqual(construct_keyword("a:b:c"), "a b:c")
        self.assertEqual(native_rewrite("Urla*", [], NOW), ("Urla*", []))
        self.assertEqual(native_rewrite("Urlaub", [], NOW), ("Urlaub", []))

    def test_merged_range_and_overlap(self):
        results = parse_dates("today to tomorrow", NOW)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].text, "today to tomorrow")
        self.assertEqual(results[0].end.timestamp(), ts(2026, 10, 17, 23, 59, 59))
        results = parse_dates("2024-05-03", NOW)
        self.assertEqual([r.text for r in results], ["2024-05-03"])

    def test_boolean_mode_rewrites_typed_text_before_translation(self):
        keyword, criteria = native_request("Urlaub 2024", compile_query, [], NOW)
        self.assertEqual(keyword, "Urlaub")
        self.assertEqual(len(criteria), 1)
        keyword, criteria = native_request("Urlaub && 2024", compile_query, [], NOW)
        self.assertEqual((keyword, criteria), ("(Urlaub && 2024)", []))
        # The application protects quoted dates; the reference rewrite above
        # remains unchanged for historic browser parity audits.
        keyword, criteria = native_request('"2024"', compile_query, [], NOW)
        self.assertEqual((keyword, criteria), (compile_query('"2024"'), []))

    def test_simple_mode_sends_native_rewrite_unchanged(self):
        self.assertEqual(
            native_request("Urlaub today", lambda text: text, [], NOW),
            native_rewrite("Urlaub today", [], NOW),
        )

    def test_content_spelling_queries_pass_unchanged(self):
        """Requests A and B stay as built, with their phrases, groups and exclusions, whatever the search text contains."""
        from dataclasses import replace
        from document_search.search.nas_query import NasQuery

        query = NasQuery(text='angebot zwirbelquast')
        for text in ('("zwirbel quast" OR zwlrbelquast OR begriﬀe OR "gru nzwirbel") NOT zwirbelquast NOT überweisung',
                     '("zwirbel quast") (angebot OR offerte) NOT zwirbelquast'):
            with self.subTest(text=text):
                variant = replace(query, text=text, mode='content')
                self.assertEqual(native_request(variant.search_text, variant.keyword, variant.criteria(), NOW),
                                 (text, []))

    def test_rewritten_request_passes_client_validation(self):
        keyword, criteria = native_rewrite("2024", [], NOW)
        self.assertEqual(keyword, "")
        DsmClient.validate_query(keyword, "all", criteria)
        with self.assertRaises(ValueError):
            DsmClient.validate_query(
                "x", "all", [{"compound": [{"field": "SYNOMDPath", "value": "y"}]}]
            )
        with self.assertRaises(ValueError):
            DsmClient.validate_query("x", "all", [{"compound": [criteria[0]]}])


if __name__ == "__main__":
    unittest.main()
