import json
from pathlib import Path
import tempfile
import unittest
from dataclasses import replace
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.search.coordinator import (
    SearchCoordinator,
    migrate_legacy,
    SearchResultCache,
)
from document_search.search.filters import Filters
from document_search.search.models import SearchHit
from document_search.config.saved_searches import SavedSearches


class SearchStateTests(unittest.TestCase):
    def test_draft_local_and_active_are_independent_and_nested_criteria_frozen(self):
        condition = dict(
            field="SYNOMDAuthors", operator="contains", value="Müller", end=""
        )
        query = NasQuery(text="Rechnung", extra_criteria=(condition,))
        state = SearchCoordinator()
        state.prepare(query)
        active = state.execute()
        condition["value"] = "Changed"
        state.set_filters(ResultFilters(extensions="pdf"))
        self.assertEqual(state.active, active)
        self.assertFalse(state.dirty)
        state.prepare(replace(query, extensions="docx"))
        self.assertTrue(state.dirty)
        self.assertNotIn("Changed", str(active.query.criteria()))
        state.cache.append(
            [(SearchHit("a", "/home/a", "/volume/a", False), None)], active.generation
        )
        state.execute()
        self.assertEqual(state.cache.rows, [])
        self.assertEqual(state.filters.extensions, "pdf")
        self.assertEqual(
            state.cache.append(
                [(SearchHit("stale", "/home/stale", "", False), None)],
                active.generation,
            ),
            [],
        )

    def test_migration_preserves_legacy_activation_and_source_without_mixing_new_states(
        self,
    ):
        old = Filters(
            extensions="pdf",
            content_all="Rechnung",
            name_none="Entwurf",
            match_source="content",
        )
        query, local = migrate_legacy("Müller", "all", old.to_dict())
        self.assertEqual(query.mode, "content")
        self.assertEqual(query.extensions, "")
        self.assertEqual(local.extensions, "pdf")
        query, local = migrate_legacy(
            "Müller", "all", replace(old, server_filters=True).to_dict()
        )
        self.assertEqual(query.extensions, "")
        self.assertEqual(
            next(
                item["value"]
                for item in query.criteria()
                if item["field"] == "SYNOMDExtension"
            ),
            local.extensions,
        )
        self.assertFalse(hasattr(local, "criteria"))
        self.assertFalse(hasattr(query, "matches"))

    def test_saved_migration_backup_and_complex_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "saved-searches.json"
            raw = json.dumps(
                {
                    "Alt": {
                        "keyword": "Büro",
                        "mode": "all",
                        "filters": Filters(
                            server_filters=True, extensions="pdf"
                        ).to_dict(),
                    }
                }
            ).encode()
            path.write_bytes(raw)
            store = SavedSearches(path)
            entries = store.documents()
            self.assertEqual(path.with_name(path.name + ".v040.bak").read_bytes(), raw)
            self.assertEqual(entries["Alt"]["nas_query"]["extensions"], "")
            self.assertEqual(
                entries["Alt"]["nas_query"]["extra_criteria"][0]["value"], "pdf"
            )
            store.documents()
            self.assertEqual(path.with_name(path.name + ".v040.bak").read_bytes(), raw)
            query = NasQuery(
                text="Erika Impfungen", expand=True, exact_terms=("Erika",)
            )
            filters = ResultFilters(shares=("home", "team"), text="Büro")
            store.save_query("Neu", query, filters)
            entry = store.documents()["Neu"]
            self.assertEqual(NasQuery.from_dict(entry["nas_query"]), query)
            self.assertEqual(ResultFilters.from_dict(entry["result_filters"]), filters)

    def test_shared_path_deduplicates_but_unqualified_doc_id_does_not(self):
        cache = SearchResultCache(1)
        hits = [
            SearchHit("a", "/home/a", "", False, doc_id="1"),
            SearchHit("same", "/home/a", "", False, doc_id="2"),
            SearchHit("same-id", "/home/b", "", False, doc_id="1"),
        ]
        self.assertEqual(len(cache.append([(h, None) for h in hits], 1)), 2)
        self.assertEqual([h.share_path for h, _ in cache.rows], ["/home/a", "/home/b"])

    def test_document_ids_are_validated_and_qualified_by_physical_path(self):
        from tests.test_client import hit

        payload = hit("A.pdf", "/home/A.pdf")
        payload["additional"] = {"doc_id": None}
        parsed = SearchHit.from_payload(payload)
        self.assertEqual(parsed.doc_id, "")
        cache = SearchResultCache(1)
        first = SearchHit(
            "A.pdf", "/home/A.pdf", "/volume/home/A.pdf", False, doc_id="1"
        )
        second = SearchHit(
            "B.pdf", "/team/B.pdf", "/volume/team/B.pdf", False, doc_id="1"
        )
        self.assertEqual(len(cache.append([(first, None), (second, None)], 1)), 2)
