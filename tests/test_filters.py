import unittest
from dataclasses import replace

from document_search.search.filters import Filters
from document_search.search.models import SearchHit
from document_search.drive.paths import ResolvedPath
from document_search.errors import ConfigurationError


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.hit = SearchHit("Urlaub Müller 2026.pdf", "/home/Drive/Urlaub Müller 2026.pdf", "", False,
                             "pdf", 4096, "2026-06-15", None)
        self.local = ResolvedPath(r"C:\Drive\Urlaub Müller 2026.pdf", True)

    def test_all_any_excluded_words_unicode_extensions_and_share_boundary(self):
        filters = Filters(kind="files", extensions="DOCX, .PDF", name_all="urlaub MÜLLER", name_any="2026 2025",
                          name_none="Entwurf", share_prefix="/home/Drive", local_only=True)
        self.assertTrue(filters.matches(self.hit, self.local))
        self.assertFalse(filters.matches(replace(self.hit, name="Urlaub Müller Entwurf 2026.pdf"), self.local))
        self.assertFalse(filters.matches(replace(self.hit, share_path="/home/DriveBackup/file.pdf"), self.local))
        self.assertFalse(filters.matches(self.hit, ResolvedPath(r"Z:\file.pdf", False)))
        self.assertFalse(filters.matches(self.hit, None))

    def test_size_date_ranges_and_unknown_metadata(self):
        filters = Filters(min_kb=4, max_kb=4, date_from="2026-06-01", date_to="2026-06-30")
        self.assertTrue(filters.matches(self.hit, None))
        self.assertFalse(filters.matches(replace(self.hit, size=None), None))
        self.assertFalse(filters.matches(replace(self.hit, modified="invalid"), None))
        self.assertFalse(filters.matches(replace(self.hit, modified="2026-07-01"), None))
        self.assertFalse(filters.matches(replace(self.hit, size=4097), None))

    def test_directories_and_invalid_saved_conditions(self):
        self.assertTrue(Filters(kind="directories").matches(replace(self.hit, is_dir=True), None))
        self.assertFalse(Filters(kind="files").matches(replace(self.hit, is_dir=True), None))
        for values in ({"kind": "invalid"}, {"date_to": "2026-99-99"}, {"local_only": 1}, {"min_kb": -1}, {"other": "ignored"}):
            with self.subTest(values=values), self.assertRaises(ConfigurationError):
                Filters.from_dict(values)
