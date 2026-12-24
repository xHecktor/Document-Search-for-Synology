"""Operator status data, presented operators and field groups (brief 0.12.0, 3.3-3.5)."""

from collections import Counter
import unittest

from document_search.api_diagnostics.filter_validation import TEST_MATRIX
from document_search.search.criteria import (
    FIELD_GROUPS,
    FIELDS,
    PRESENTED_OPERATORS,
    encode,
    operators_for,
    presented_key,
    presented_operators,
    relative_range,
)
from document_search.search import operator_status as status


class OperatorStatusTests(unittest.TestCase):
    def test_every_matrix_combination_has_exactly_one_status(self):
        keys = [(f, op) for f, ops in TEST_MATRIX.items() for op in ops]
        self.assertEqual(sorted(keys), sorted(status.STATUS))
        self.assertTrue(set(status.STATUS.values()) <= set(status.STATUSES))

    def test_reconstruction_reproduces_the_published_totals(self):
        counts = Counter(status.RECONSTRUCTED_2026_10_16.values())
        self.assertEqual(counts[status.CONFIRMED], 69)
        self.assertEqual(counts[status.SUSPICIOUS], 2)
        self.assertEqual(counts[status.OPEN], 61)
        originals = [
            k for k, v in status.RECONSTRUCTED_2026_10_16.items()
            if k[1].startswith("synology") and v == status.CONFIRMED
        ]
        self.assertEqual(len(originals), 28)
        no_metadata = [
            k for k, v in status.RECONSTRUCTED_2026_10_16.items()
            if k[0] in status.NO_METADATA_FIELDS and v == status.OPEN
        ]
        self.assertEqual(len(no_metadata), 26)  # 19 attempted + 7 late (budget)
        self.assertEqual(
            len(status.open_combinations(status.RECONSTRUCTED_2026_10_16)), 63
        )

    def test_live_results_of_17_and_18_october_are_applied(self):
        counts = Counter(status.STATUS.values())
        # Filter test 1.3.0 decided the last nine: the matrix is complete.
        self.assertEqual(counts[status.CONFIRMED], 124)
        self.assertEqual(counts[status.REFUTED], 8)
        self.assertEqual(counts[status.SUSPICIOUS], 0)
        self.assertEqual(counts[status.OPEN], 0)
        self.assertEqual(status.status("SYNOMDExposureTimeString", "contains"), status.CONFIRMED)
        for op in ("exact", "range", "atleast", "atmost", "synology_less", "synology_greater"):
            self.assertEqual(status.status("SYNOMDAperture", op), status.REFUTED, op)
        self.assertEqual(status.status("SYNOMDFSSize", "synology_greater"), status.CONFIRMED)
        for field in ("SYNOMDAuthors", "SYNOMDTitle", "SYNOMDCodecs", "SYNOMDExposureTimeString"):
            self.assertEqual(status.status(field, "not"), status.CONFIRMED, field)
        self.assertIn("as text", status.hint("SYNOMDAperture", "synology_less"))
        self.assertIn("as text", status.hint("SYNOMDAperture", "synology_greater"))
        self.assertEqual(status.status("SYNOMDAlbum", "contains"), status.CONFIRMED)
        self.assertEqual(status.open_combinations(), ())

    def test_hints_mark_without_hiding(self):
        self.assertEqual(status.hint("SYNOMDExtension", "exact"), "")
        old = status.RECONSTRUCTED_2026_10_16
        self.assertIn("not yet checked on your NAS", status.hint("SYNOMDAperture", "exact", old))
        self.assertIn("suspicious", status.hint("SYNOMDAlbum", "contains", old))
        self.assertIn("refuted", status.hint("SYNOMDAperture", "exact"))
        self.assertIn("text", status.hint("SYNOMDAperture", "exact"))
        self.assertEqual(status.hint("SYNOMDExposureTimeString", "contains"), "")

    def test_report_rows_update_status_without_downgrading(self):
        table = status.from_report(
            [
                dict(field="SYNOMDTitle", operator="not", status="Bestätigt"),
                dict(field="SYNOMDExtension", operator="exact", status="Nicht überprüfbar"),
                dict(field="SYNOMDAuthors", operator="contains", status="Widersprüchlich"),
                dict(field="unknown", operator="x", status="Bestätigt"),
                dict(field="SYNOMDAperture", operator="exact", status="Widersprüchlich"),
            ]
        )
        self.assertEqual(table[("SYNOMDAperture", "exact")], status.REFUTED)
        self.assertEqual(table[("SYNOMDTitle", "not")], status.CONFIRMED)
        self.assertEqual(table[("SYNOMDExtension", "exact")], status.CONFIRMED)
        self.assertEqual(table[("SYNOMDAuthors", "contains")], status.SUSPICIOUS)
        self.assertNotIn(("unknown", "x"), table)


class PresentedOperatorTests(unittest.TestCase):
    def test_every_presented_operator_points_to_an_encoder_operator(self):
        for field in FIELDS:
            for key, label, operator in presented_operators(field):
                with self.subTest(field=field, key=key):
                    self.assertIn(operator, operators_for(field))
                    if operator == "is_not":
                        self.assertEqual(status.status(field, operator), status.CONFIRMED)
                        self.assertIn("22.10.2026", status.hint(field, operator))
                    elif operator == "not_between":
                        self.assertEqual(status.status(field, operator), status.CONFIRMED)
                        self.assertIn("Composed of", status.hint(field, operator))
                    else:
                        self.assertIn(operator, TEST_MATRIX[field])
                    self.assertTrue(label)

    def test_one_list_per_field_type(self):
        self.assertEqual(
            [k for k, *_ in PRESENTED_OPERATORS["date"]],
            ["on", "between", "from", "until", "last_days"],
        )
        size = [label for key, label, op in presented_operators("SYNOMDFSSize")]
        self.assertEqual(size, ["about (±5 %)", "between", "not between", "at least", "at most"])
        self.assertNotIn("exact", [op for *_, op in presented_operators("SYNOMDFSSize")])
        self.assertEqual(presented_operators("SYNOMDRecordingYear")[0][1], "exactly")
        # Text on the NAS: equality and its measured complement, no ordering.
        photo = (("is", "is", "synology"), ("is_not", "is not", "is_not"))
        self.assertEqual(presented_operators("SYNOMDAperture"), photo)
        self.assertEqual(presented_operators("SYNOMDExposureTimeString"), photo)
        self.assertEqual(
            [op for *_, op in presented_operators("SYNOMDTitle")],
            ["contains", "synology", "not"],
        )
        self.assertEqual(presented_operators("SYNOMDOwnerUserID"), photo)
        self.assertLessEqual(max(len(presented_operators(f)) for f in FIELDS), 6)

    def test_hidden_variants_still_encode_for_saved_searches(self):
        condition = dict(field="SYNOMDFSSize", operator="synology_greater", value="10", end="")
        self.assertIsNone(presented_key(condition))
        self.assertEqual(encode(condition)["value"], "[10 TO *]")

    def test_last_days_is_a_range_computed_when_sent(self):
        condition = dict(
            field="SYNOMDContentModificationDate",
            operator="range",
            value="",
            end="",
            relative_days="30",
        )
        self.assertEqual(presented_key(condition), "last_days")
        first, last = relative_range(30)
        expected = encode(
            dict(field="SYNOMDContentModificationDate", operator="range", value=first, end=last)
        )
        self.assertEqual(encode(condition), expected)
        from datetime import date

        self.assertEqual(relative_range(1, date(2026, 10, 16)), ("2026-10-16", "2026-10-16"))
        for bad in ("0", "abc", "36501", 5):
            with self.assertRaises(Exception):
                encode(dict(condition, relative_days=bad))
        with self.assertRaises(Exception):
            encode(dict(condition, field="SYNOMDTitle", operator="contains"))

    def test_field_groups_cover_every_field(self):
        names = [name for name, fields in FIELD_GROUPS]
        self.assertEqual(names, ["frequent", "file", "document", "photo", "audio_video"])
        grouped = [f for name, fields in FIELD_GROUPS[1:] for f in fields]
        self.assertEqual(sorted(grouped), sorted(FIELDS))
        self.assertEqual(len(grouped), len(set(grouped)))
        self.assertTrue(set(FIELD_GROUPS[0][1]) <= set(FIELDS))


if __name__ == "__main__":
    unittest.main()


class SummaryItemTests(unittest.TestCase):
    def setUp(self):
        from document_search.i18n import using_region

        # Dates in the sentences follow the region; these expectations use a German one.
        region = using_region("de_DE")
        region.__enter__()
        self.addCleanup(region.__exit__, None, None, None)

    def test_each_condition_is_its_own_plain_language_item(self):
        from document_search.search.nas_query import NasQuery

        query = NasQuery(
            text="x",
            kind="files",
            extra_criteria=[
                dict(field="SYNOMDExtension", operator="exact", value="pdf, docx", end=""),
                dict(field="SYNOMDContentModificationDate", operator="atleast", value="2024-01-01", end=""),
                dict(field="SYNOMDFSSize", operator="synology", value="10485760", end=""),
                dict(field="SYNOMDAuthors", operator="contains", value="Müller", end=""),
                dict(field="SYNOMDOwnerUserID", operator="synology", value="1026", end=""),
                dict(field="SYNOMDFSSize", operator="synology_greater", value="10", end=""),
            ],
        )
        items = query.summary_items({"users": [("erika", 1026)]})
        self.assertEqual(
            [i.text for i in items],
            [
                "Result type: Files",
                "Extension: pdf, docx",
                "Modified from 01.01.2024",
                "File size about 10 MiB",
                "Author contains Müller",
                "Owner is erika",
                "File size: Synology: greater (limit included) 10 Bytes",
            ],
        )
        self.assertEqual([i.index for i in items[1:]], list(range(6)))
        self.assertEqual(query.summary({"users": [("erika", 1026)]}), " · ".join(i.text for i in items))
        self.assertEqual(NasQuery().summary(), "no further restrictions")
