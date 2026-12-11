"""Independent source-derived fixtures; no original JavaScript loaded/executed."""

import json
from pathlib import Path
from datetime import datetime
from decimal import Decimal
import unittest

from document_search.search.criteria import FIELDS, encode, operators_for
from document_search.search.synology import (
    operators,
    evidence,
    ORIGINAL,
    EXTENSION,
    UNVERIFIED,
)
from document_search.search.synology_data import CHOICES, CATEGORIES, SELECTORS
from document_search.search.nas_query import NasQuery
from document_search.api_diagnostics.filter_validation import pair, matches, metadata
from document_search.errors import ConfigurationError

REFERENCE = json.loads(
    (Path(__file__).parent / "fixtures/synology-190-filters.json").read_text(
        encoding="utf-8"
    )
)


def condition(field, value="", operator="synology", end=""):
    return dict(field=field, operator=operator, value=value, end=end)


class SynologySemanticsTests(unittest.TestCase):
    def test_all_original_field_operator_vectors_compare_actual_encoder_output(self):
        self.assertEqual(len(REFERENCE["fields"]), 28)
        expected = {
            (f["field"], op) for f in REFERENCE["fields"] for op in f["operators"]
        }
        observed = set()
        for vector in REFERENCE["vectors"]:
            c = vector["condition"]
            with self.subTest(
                field=c["field"], operator=c["operator"], value=c["value"]
            ):
                self.assertEqual(encode(c), vector["expected"])
                observed.add((c["field"], c["operator"]))
        self.assertEqual(expected, observed)
        for entry in REFERENCE["fields"]:
            self.assertEqual(tuple(entry["operators"]), operators(entry["field"]))
            self.assertEqual(entry["selector"], SELECTORS[entry["field"]])
            self.assertEqual(entry["choices"], CHOICES.get(entry["field"], []))

    def test_tolerance_zero_subunit_rounding_and_api_units(self):
        for field in (
            "SYNOMDFSSize",
            "SYNOMDDurationSecond",
            "SYNOMDResolutionWidthDPI",
            "SYNOMDResolutionHeightDPI",
        ):
            for value, expected in [
                ("0", "[0 TO 1]"),
                ("0.01", "[0 TO 1]"),
                ("0.9", "[0 TO 1]"),
                ("1.1", "[1 TO 2]"),
                ("20", "[19 TO 21]"),
                ("21", "[19 TO 23]"),
                ("1048576", "[996147 TO 1101005]"),
                ("90", "[85 TO 95]"),
            ]:
                with self.subTest(field=field, value=value):
                    self.assertEqual(encode(condition(field, value))["value"], expected)
        self.assertEqual(
            encode(condition("SYNOMDFSSize", "0", "synology_less"))["value"], "[0 TO 0]"
        )
        self.assertEqual(
            encode(condition("SYNOMDResolutionWidthDPI", "300"))["value"],
            "[285 TO 315]",
        )

    def test_dates_open_bounds_offsets_dst_rounding_and_2038_limit(self):
        field = "SYNOMDLastUsedDate"

        def date_case(value, end, expected):
            self.assertEqual(
                encode(condition(field, value, "synology_range", end))["value"],
                expected,
            )

        date_case("", "2026-01-01T00:00:00Z", "[0 TO 1767225600]")
        date_case("2026-01-01T00:00:00+00:00", "", "[1767225600 TO 2147483647]")
        date_case(
            "2026-03-29T00:00:00+01:00",
            "2026-03-30T00:00:00+02:00",
            "[1774738800 TO 1774821600]",
        )
        date_case(
            "2026-10-25T00:00:00+02:00",
            "2026-10-26T00:00:00+01:00",
            "[1792879200 TO 1792969200]",
        )
        date_case("1970-01-01T00:00:00.499Z", "1970-01-01T00:00:00.500Z", "[0 TO 1]")
        date_case(
            "2039-01-01T00:00:00Z", "2039-01-02T00:00:00Z", "[2177452800 TO 2177539200]"
        )
        with self.assertRaises(ConfigurationError):
            encode(condition(field, "", "synology_range"))
        with self.assertRaises(ConfigurationError):
            encode(condition(field, "2039-01-01T00:00:00Z", "synology_range"))
        with self.assertRaises(ConfigurationError):
            encode(condition(field, "2026-02-30", "synology_range"))

    def test_choice_wire_values_and_extension_field_switch(self):
        for category, expected in [("dir", "Y"), ("file", "N")]:
            self.assertEqual(
                encode(condition("SYNOMDExtension", category)),
                dict(field="SYNOMDIsDir", value=expected),
            )
        for category, extensions in CATEGORIES.items():
            self.assertEqual(
                encode(condition("SYNOMDExtension", category))["value"],
                " OR ".join(extensions),
            )
        self.assertEqual(
            encode(condition("SYNOMDExtension", "type:C++ a*?"))["value"],
            r"C\+\+\ a\*\?",
        )
        for field, values in CHOICES.items():
            if field == "SYNOMDExtension":
                continue
            for value in values:
                with self.subTest(field=field, value=value):
                    encoded = encode(condition(field, value))["value"]
                    self.assertIn(value, encoded)
        self.assertEqual(encode(condition("SYNOMDCodecs", "h264"))["value"], "(h264)")
        self.assertEqual(encode(condition("SYNOMDStarRating", "3"))["value"], "(3)")
        self.assertEqual(
            encode(condition("SYNOMDAperture", "f/2.8"))["value"], "[f/2.8 TO f/2.8]"
        )
        self.assertEqual(
            encode(
                condition("SYNOMDExposureTimeString", '"1/125 sec."', "synology_less")
            )["value"],
            '[* TO "1/125 sec."]',
        )

    def test_text_phrase_and_legacy_wire_outputs_remain_distinct(self):
        field = "SYNOMDTitle"
        self.assertEqual(
            encode(condition(field, "A*? B", "synology"))["value"], r"A\*\?\ B"
        )
        self.assertEqual(encode(condition(field, "A*? B", "exact"))["value"], '"A*? B"')
        self.assertEqual(
            encode(condition(field, "A*? B", "contains"))["value"], r"A*?\ B"
        )
        for c, expected in [
            (condition("SYNOMDFSSize", "100", "exact"), "[100 TO 100]"),
            (condition("SYNOMDAperture", "2.8", "exact"), "[2.8 TO 2.8]"),
            (condition("SYNOMDOwnerUserID", "1000", "exact"), "[1000 TO 1000]"),
            (condition("SYNOMDStarRating", "3", "exact"), "[3 TO 3]"),
            (condition("SYNOMDExtension", "file", "exact"), "file"),
        ]:
            self.assertEqual(encode(c)["value"], expected)
            query = NasQuery(extra_criteria=(c,))
            self.assertEqual(
                NasQuery.from_dict(query.to_dict()).criteria(), query.criteria()
            )
        self.assertEqual(evidence("synology"), ORIGINAL)
        self.assertEqual(evidence("exact"), UNVERIFIED)
        self.assertEqual(evidence("exact", True), EXTENSION)
        # Static source proof never promises an observed NAS effect.
        self.assertEqual(evidence("synology", False), ORIGINAL)

    def test_v090_saved_search_is_byte_exact_after_reading_and_mixed_resave(self):
        import tempfile
        from document_search.config.saved_searches import SavedSearches
        from document_search.search.result_filters import ResultFilters

        old = NasQuery(
            text="synthetic",
            extra_criteria=(
                condition("SYNOMDFSSize", "100", "exact"),
                condition("SYNOMDAperture", "2.8", "exact"),
            ),
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "saved-searches.json"
            store = SavedSearches(path)
            store.save_query("legacy", old, ResultFilters())
            original = path.read_bytes()
            stored = store.documents()["legacy"]
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(
                NasQuery.from_dict(stored["nas_query"]).criteria(), old.criteria()
            )
            mixed = NasQuery(
                text="synthetic",
                extra_criteria=(
                    *old.extra_criteria,
                    condition("SYNOMDAperture", "f/2.8"),
                ),
            )
            store.save_query("mixed", mixed, ResultFilters())
            self.assertEqual(
                NasQuery.from_dict(store.documents()["mixed"]["nas_query"]), mixed
            )
            self.assertEqual(
                NasQuery.from_dict(store.documents()["legacy"]["nas_query"]).criteria(),
                old.criteria(),
            )

    def test_invalid_values_are_rejected_without_silent_coercion(self):
        for c in [
            condition("SYNOMDFSSize", None),
            condition("SYNOMDFSSize", "null"),
            condition("SYNOMDFSSize", ""),
            condition("SYNOMDFSSize", 0),
            condition("SYNOMDLastUsedDate", "", "synology_range", None),
            condition("SYNOMDAperture", "2.8"),
            condition("SYNOMDAperture", "f/3.3"),
            condition("SYNOMDExposureTimeString", "1/125"),
            condition("SYNOMDStarRating", "0"),
            condition("SYNOMDOwnerUserID", "example"),
            condition("SYNOMDExtension", "pdf"),
            condition("SYNOMDFSSize", "NaN"),
            condition("SYNOMDFSSize", "-1"),
            condition("SYNOMDTitle", "x", "synology_greater"),
        ]:
            with self.subTest(c=c), self.assertRaises(ConfigurationError):
                encode(c)

    def test_automated_pairs_inspect_actual_metadata_not_just_success(self):
        for field, value in [
            ("SYNOMDFSSize", Decimal("100")),
            ("SYNOMDDurationSecond", Decimal("90")),
            ("SYNOMDResolutionWidthDPI", Decimal("300")),
            ("SYNOMDOwnerUserID", Decimal("1000")),
            ("SYNOMDStarRating", Decimal("3")),
            ("SYNOMDCodecs", ("h264",)),
            ("SYNOMDAperture", ("f/2.8",)),
            ("SYNOMDAperture", Decimal("2.8")),
            ("SYNOMDExposureTimeString", ('"1/125 sec."',)),
            ("SYNOMDExposureTimeString", ("1/125 sec.",)),
            ("SYNOMDLastUsedDate", Decimal("1700000000")),
            ("SYNOMDExtension", ("pdf",)),
        ]:
            for op in operators(field):
                with self.subTest(field=field, operator=op):
                    positive, negative = pair(field, op, value, "absenttoken")
                    self.assertTrue(matches(positive, value, FIELDS[field][1]))
                    self.assertFalse(matches(negative, value, FIELDS[field][1]))
