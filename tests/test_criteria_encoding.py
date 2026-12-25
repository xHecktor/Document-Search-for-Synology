"""Request form and error messages of single NAS conditions and OR groups (``criteria.encode``)."""
import unittest
from datetime import datetime

from document_search.errors import ConfigurationError
from document_search.search.criteria import compile_criteria, encode, relative_range

SIZE, EXTENSION, CREATED = "SYNOMDFSSize", "SYNOMDExtension", "SYNOMDFSCreationDate"
TITLE, EXPOSURE, OWNER, YEAR = "SYNOMDTitle", "SYNOMDExposureTimeString", "SYNOMDOwnerUserID", "SYNOMDRecordingYear"
DATE_FROM, DATE_TO = "legacy_lower", "legacy_upper"


def condition(field, operator, value="", end="", **more):
    return dict(field=field, operator=operator, value=value, end=end, **more)


def seconds(*day):
    return int(datetime(*day).timestamp())


class EncodeTests(unittest.TestCase):
    def test_request_values(self):
        first, next_day = seconds(2026, 3, 1), seconds(2026, 3, 2)
        for item, expected in (
            (condition(EXTENSION, "exact", ".PDF, docx;txt  md"), "pdf OR docx OR txt OR md"),
            (condition(TITLE, "contains", " a b "), "a\\ b"),
            (condition(TITLE, "exact", 'a "b"'), '"a \\"b\\""'),
            (condition(TITLE, "not", "a"), "* && !a"),
            (condition(EXPOSURE, "contains", "1/125"), "*1\\/125*"),
            (condition(EXPOSURE, "contains", "*5*"), "*5*"),
            (condition(EXPOSURE, "not", "1/125"), "* && !1/125"),
            (condition(OWNER, "exact", "1026"), "[1026 TO 1026]"),
            (condition(YEAR, "exact", "1999"), "[1999 TO 1999]"),
            (condition(YEAR, "range", "1,5", "2.50"), "[1.5 TO 2.50]"),
            (condition(YEAR, "range", "", "7"), "[* TO 7]"),
            (condition(YEAR, "range", "7"), "[7 TO *]"),
            (condition(YEAR, "atleast", "7"), "[7 TO *]"),
            (condition(YEAR, "atmost", "7"), "[* TO 7]"),
            (condition(YEAR, "atleast", "7", "3"), "[7 TO *]"),
            (condition(SIZE, "atleast", "1024", display_unit="1024", display_unit_end="1"), "[1024 TO *]"),
            (condition(CREATED, "exact", "2026-03-01"), f"[{first} TO {next_day - 1}]"),
            (condition(CREATED, "range", "2026-03-01", "2026-03-01"), f"[{first} TO {next_day - 1}]"),
            (condition(CREATED, "atleast", "2026-03-01"), f"[{first} TO *]"),
            (condition(CREATED, "atmost", "2026-03-01"), f"[* TO {next_day - 1}]"),
            (condition(CREATED, "range", "", "2026-03-01", legacy_lower="0"), f"[0 TO {next_day - 1}]"),
            (condition(CREATED, "range", "2026-03-01", legacy_upper="2147483647"), f"[{first} TO 2147483647]"),
        ):
            with self.subTest(condition=item):
                self.assertEqual(encode(item), {"field": item["field"], "value": expected})

    def test_relative_days_become_a_range_up_to_today(self):
        start, end = relative_range(7)
        self.assertEqual(encode(condition(CREATED, "range", relative_days="7")),
                         encode(condition(CREATED, "range", start, end)))

    def test_not_between_and_its_place_in_a_group(self):
        outside = [{"field": YEAR, "value": "[* TO 4]"}, {"field": YEAR, "value": "[8 TO *]"}]
        item = condition(YEAR, "not_between", "5", "7")
        self.assertEqual(encode(item), {"compound": outside})
        self.assertEqual(encode({"group": [condition(TITLE, "contains", "a"), item]}),
                         {"compound": [{"field": TITLE, "value": "a"}, *outside]})
        self.assertEqual(encode({"group": [item] * 4}), {"compound": outside * 4})
        self.rejected({"group": [item] * 4 + [condition(TITLE, "contains", "a")]},
                      "After “not between” is expanded, at most eight alternatives per OR group are possible.")

    def rejected(self, item, message):
        with self.subTest(condition=item), self.assertRaises(ConfigurationError) as caught:
            encode(item)
        self.assertEqual(str(caught.exception), message)

    def test_malformed_conditions(self):
        good = condition(YEAR, "exact", "7")
        for item in (
            None, [], {}, {key: good[key] for key in ("field", "operator", "value")}, dict(good, other="1"),
            dict(good, field=1), dict(good, field="unknown"), dict(good, operator=1), dict(good, operator="equal"),
            dict(good, value=7), dict(good, value="7" * 513), dict(good, end=None), dict(good, end="7" * 513),
        ):
            self.rejected(item, "Invalid NAS metadata condition.")

    def test_rejected_values(self):
        number = "Invalid number or date; enter dates as YYYY-MM-DD."
        no_range = "Numbers and dates need a value or a range."
        text, empty = "Text conditions need a search value.", "Enter at least one value for the search filters."
        endings = "Enter file extensions as a comma-separated list."
        historical, days = "Invalid historical date limit.", "Invalid “in the last N days” value."
        order = "The start value is greater than the end value."
        for item, message in (
            (condition(YEAR, "contains", "7"), "Comparison not implemented for this NAS field."),
            (condition(YEAR, "exact"), empty),
            (condition(YEAR, "range", " ", " "), empty),
            (condition(YEAR, "exact", "7", "8"), no_range),
            (condition(YEAR, "exact", " ", "8"), no_range),
            (condition(YEAR, "exact", "x"), number),
            (condition(YEAR, "exact", "-1"), number),
            (condition(YEAR, "exact", "NaN"), number),
            (condition(YEAR, "exact", "1e19"), number),
            (condition(YEAR, "range", "8", "7"), order),
            (condition(CREATED, "exact", "2026-02-30"), number),
            (condition(CREATED, "exact", "9999-12-31"), number),
            (condition(CREATED, "range", "2026-03-02", "2026-03-01"), order),
            (condition(OWNER, "exact", "x"), "Choose the owner or group from the DSM list."),
            (condition(OWNER, "exact", "٣"), "Choose the owner or group from the DSM list."),
            (condition(TITLE, "contains", "a", "b"), text),
            (condition(TITLE, "contains", " ", "b"), text),
            (condition(EXTENSION, "exact", "pdf", "x"), endings),
            (condition(EXTENSION, "exact", ", ;"), endings),
            (condition(EXTENSION, "exact", ",".join("a" * 51)), endings),
            (condition(YEAR, "range", "", "7", legacy_lower="0"), historical),
            (condition(CREATED, "atmost", "2026-03-01", legacy_lower="0"), historical),
            (condition(CREATED, "range", "2026-03-01", legacy_lower="0"), historical),
            (condition(CREATED, "range", "", "2026-03-01", legacy_lower="1"), historical),
            (condition(CREATED, "range", "2026-03-01", "2026-03-01", legacy_upper="2147483647"), historical),
            (condition(YEAR, "exact", "7", display_unit="1"), "Invalid display unit."),
            (condition(SIZE, "exact", "7", display_unit=1), "Invalid display unit."),
            (condition(SIZE, "exact", "7", display_unit_end="7"), "Invalid display unit."),
            (condition(YEAR, "range", relative_days="7"), days),
            (condition(CREATED, "atleast", relative_days="7"), days),
            (condition(CREATED, "range", "2026-03-01", relative_days="7"), days),
            (condition(CREATED, "range", "", "2026-03-01", relative_days="7"), days),
            (condition(CREATED, "range", relative_days=7), days),
            (condition(CREATED, "range", relative_days="٣"), days),
            (condition(CREATED, "range", relative_days="x"), days),
            (condition(CREATED, "range", relative_days="0"), days),
            (condition(CREATED, "range", relative_days="36501"), days),
            (condition(CREATED, "range", relative_days="7", legacy_lower="0"), days),
        ):
            self.rejected(item, message)

    def test_rejected_groups(self):
        one = condition(YEAR, "exact", "7")
        size = "An OR group needs 2 to 8 conditions and a valid exclusion flag."
        for item, message in (
            ({"group": [one]}, size),
            ({"group": [one] * 9}, size),
            ({"group": "ab"}, size),
            ({"group": [one, one], "negated": 1}, size),
            ({"group": [one, one], "other": 1}, size),
            ({"group": [one, {"group": [one, one]}]}, "OR groups cannot be nested."),
            ({"group": [one, one], "negated": True}, "Expand excluded OR groups with the criteria list compiler."),
            ({"group": [one, condition(YEAR, "exact")]}, "Enter at least one value for the search filters."),
        ):
            self.rejected(item, message)

    def test_clause_limit_counts_expanded_conditions(self):
        outside, one = condition(YEAR, "not_between", "5", "7"), condition(YEAR, "exact", "7")
        self.assertEqual(len(compile_criteria([outside] * 33)), 33)
        self.assertEqual(len(compile_criteria([one] * 65, prefix=[{}])), 66)
        self.assertEqual(len(compile_criteria([{"group": [outside, one]}] * 33)), 33)
        for conditions, prefix in (([outside] * 33, [{}]), ([one] * 67, []), ([{"group": [outside, one]}] * 34, [])):
            with self.assertRaisesRegex(ConfigurationError, "at most 66 search filters"):
                compile_criteria(conditions, prefix=prefix)


if __name__ == "__main__":
    unittest.main()
