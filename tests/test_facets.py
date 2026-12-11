from dataclasses import replace
import time
import unittest
from document_search.search.models import SearchHit
from document_search.search.result_filters import ResultFilters
from document_search.search.facets import counts


class FacetTests(unittest.TestCase):
    def rows(self):
        return [
            (
                SearchHit(
                    str(i) + "." + extension,
                    f"/{share}/{i}.{extension}",
                    "",
                    False,
                    extension,
                ),
                None,
            )
            for extension, share, amount in [
                ("pdf", "home", 48),
                ("docx", "team", 12),
                ("jpg", "home", 4),
            ]
            for i in range(amount)
        ]

    def test_self_excluding_and_or_dimensions(self):
        rows = self.rows()
        filters = ResultFilters(shares=("home",), extensions="pdf")
        facets = counts(rows, filters)
        self.assertEqual(facets["extensions"], {"pdf": 48, "jpg": 4, "docx": 0})
        self.assertEqual(facets["shares"], {"home": 48, "team": 0})
        self.assertEqual(sum(filters.matches(*row) for row in rows), 48)
        filters = replace(filters, extensions="pdf, jpg", shares=("home", "team"))
        self.assertEqual(sum(filters.matches(*row) for row in rows), 52)

    def test_ten_thousand_metadata_rows_and_no_file_reads(self):
        rows = [
            (SearchHit(f"{i}.pdf", f"/home/{i}.pdf", "", False, "pdf", i * 1024), None)
            for i in range(10000)
        ]
        filters = ResultFilters(min_kb=5000)
        start = time.monotonic()
        facets = counts(rows, filters)
        self.assertEqual(facets["categories"]["documents"], 5000)
        self.assertLess(time.monotonic() - start, 5)
