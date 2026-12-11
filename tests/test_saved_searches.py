import json
from pathlib import Path
import tempfile
import unittest

from document_search.config.saved_searches import SavedSearches
from document_search.search.filters import Filters
from document_search.errors import ConfigurationError


class SavedSearchTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "saved-searches.json"
        self.store = SavedSearches(self.path)

    def tearDown(self):
        self.directory.cleanup()

    def test_save_replace_rename_delete_and_unicode_round_trip(self):
        filters = Filters(extensions="pdf", name_none="Entwurf", share_prefix="/home/Drive/Büro")
        self.store.save("Müller", "Rechnung Müller", "content", filters)
        entry = self.store.load()["Müller"]
        self.assertEqual(entry, {"keyword": "Rechnung Müller", "mode": "content", "filters": filters.to_dict()})
        with self.assertRaises(ConfigurationError):
            self.store.save("Müller", "urlaub", "name", Filters())
        self.store.save("Müller", "urlaub", "name", Filters(), replace=True)
        self.store.rename("Müller", "Urlaub")
        self.assertEqual(set(self.store.load()), {"Urlaub"})
        self.store.delete("Urlaub")
        self.assertEqual(self.store.load(), {})

    def test_invalid_file_is_not_overwritten_when_saving(self):
        raw = '{"Broken": {"keyword": "private", "sid": "never-valid"}}'
        self.path.write_text(raw, encoding='utf-8')
        with self.assertRaises(ConfigurationError):
            self.store.save("New", "rechnung", "all", Filters())
        self.assertEqual(self.path.read_text(encoding='utf-8'), raw)

    def test_advanced_conditions_round_trip_and_old_saved_queries_still_load(self):
        condition = dict(field="SYNOMDAuthors", operator="contains", value="Müller", end="")
        filters = Filters(syntax="boolean", content_phrase="Urlaub am Meer", match_source="content", extra_criteria=(condition,))
        self.store.save("Erweitert", 'Urlaub AND Meer NOT Entwurf', "content", filters)
        loaded = Filters.from_dict(self.store.load()["Erweitert"]["filters"])
        self.assertEqual(loaded.criteria(), filters.criteria())
        self.path.write_text(json.dumps({"Alt": {"keyword":"urlaub", "mode":"all", "filters":{"kind":"files"}}}), encoding='utf-8')
        self.assertEqual(Filters.from_dict(self.store.load()["Alt"]["filters"]).syntax, "simple")
