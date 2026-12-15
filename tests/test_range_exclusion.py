"""Exclusive interval boundaries, persisted intent and native clause budgets."""
from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from document_search.errors import ConfigurationError
from document_search.search.criteria import encode, compile_criteria, FIELDS, presented_operators
from document_search.search.condition_text import describe
from document_search.search.nas_query import NasQuery, thaw
from document_search.search.result_filters import ResultFilters
from document_search.config.saved_searches import SavedSearches


def outside(field="SYNOMDFSSize", value="10", end="20"):
    return dict(field=field, operator="not_between", value=value, end=end)


def matches(clause, value):
    if "compound" in clause:
        return any(matches(item, value) for item in clause["compound"])
    low, high = clause["value"][1:-1].split(" TO ")
    return (low == "*" or value >= int(low)) and (high == "*" or value <= int(high))


class RangeExclusionTests(unittest.TestCase):
    def test_all_presented_range_fields_offer_composed_exclusion(self):
        for field in FIELDS:
            operators = [op for _, _, op in presented_operators(field)]
            self.assertEqual("not_between" in operators, "range" in operators, field)

    def test_numeric_boundaries_exclude_endpoints_for_each_numeric_field(self):
        for field, (_, kind) in FIELDS.items():
            if kind not in {"number", "size", "duration"} or field == "SYNOMDAperture":
                continue
            with self.subTest(field=field):
                encoded = encode(outside(field))
                self.assertEqual(encoded, {"compound": [dict(field=field, value="[* TO 9]"), dict(field=field, value="[21 TO *]")]})
                self.assertEqual([n for n in range(9, 22) if matches(encoded, n)], [9, 21])

    def test_zero_and_equal_boundaries(self):
        self.assertEqual(encode(outside(value="0", end="0")), {"compound": [dict(field="SYNOMDFSSize", value="[1 TO *]")]})
        for value in ("", "-1", "1.5", "NaN"):
            with self.assertRaises(ConfigurationError):
                encode(outside(value=value))
        with self.assertRaises(ConfigurationError):
            encode(outside(value="21", end="20"))

    def test_full_calendar_days_and_explicit_timezone_seconds(self):
        field = "SYNOMDContentModificationDate"
        encoded = encode(outside(field, "2024-01-01", "2024-12-31"))
        for day, expected in (("2023-12-31T23:59:59", True), ("2024-01-01T00:00:00", False),
                              ("2024-12-31T23:59:59", False), ("2025-01-01T00:00:00", True)):
            self.assertEqual(matches(encoded, int(datetime.fromisoformat(day).timestamp())), expected)
        encoded = encode(outside(field, "2024-03-31T01:59:59+01:00", "2024-03-31T03:00:00+02:00"))
        low = int(datetime.fromisoformat("2024-03-31T01:59:59+01:00").timestamp())
        self.assertEqual([matches(encoded, low + offset) for offset in (-1, 0, 1, 2)], [True, False, False, True])

    def test_persisted_operator_and_readable_summary_remain_intact(self):
        condition = outside("SYNOMDContentModificationDate", "2024-01-01", "2024-12-31")
        query = NasQuery(text="synthetisch", extra_criteria=(condition,))
        with tempfile.TemporaryDirectory() as directory:
            store = SavedSearches(Path(directory)/"searches.json")
            store.save_query("Bereich ausschließen", query, ResultFilters())
            restored = NasQuery.from_dict(store.documents()["Bereich ausschließen"]["nas_query"])
        self.assertEqual(restored, query)
        self.assertEqual(thaw(restored.extra_criteria[0]), condition)
        from document_search.i18n import using_region

        # Dates follow the region, the words the interface language.
        with using_region("de_DE"):
            self.assertEqual(describe(condition), "Modification date not between 01.01.2024 and 31.12.2024")
        with using_region("en_US"):
            self.assertEqual(describe(condition), "Modification date not between 01/01/2024 and 12/31/2024")

    def test_expansion_counts_twice_and_or_groups_stay_flat(self):
        simple = dict(field="SYNOMDTitle", operator="contains", value="Test", end="")
        self.assertEqual(len(compile_criteria([simple]*64+[outside()])), 65)
        with self.assertRaises(ConfigurationError):
            compile_criteria([simple]*65+[outside()])
        group = {"group": [outside(), simple]}
        encoded = encode(group)
        self.assertEqual(len(encoded["compound"]), 3)
        self.assertTrue(all(set(item)=={"field", "value"} for item in encoded["compound"]))
        with self.assertRaises(ConfigurationError):
            encode({"group": [outside()]*5})
