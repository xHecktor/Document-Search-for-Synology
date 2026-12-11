"""Product regression of the independently measured 22 Oct negations (no NAS)."""

import json
from pathlib import Path
import tempfile
import unittest

from document_search.api.client import DsmClient
from document_search.config.saved_searches import SavedSearches
from document_search.errors import ConfigurationError
from document_search.search.criteria import encode, compile_criteria, complement, group_exclusion_reason
from document_search.search.criteria_migration import unified
from document_search.search.filters import Filters
from document_search.search.local_match import condition_predicate, local_filter
from document_search.search.nas_query import NasQuery
from document_search.search.negation import FIELDS
from document_search.search.result_filters import ResultFilters


def condition(field="SYNOMDExtension", value="pdf", operator="is_not", **extra):
    return dict(field=field, operator=operator, value=value, end="", **extra)


PDF = condition(operator="exact")
OWNER = condition("SYNOMDOwnerUserID", "1034", "synology")
GROUP = condition("SYNOMDOwnerGroupID", "100", "synology")
DOCX = condition(value="docx", operator="exact")


class NegationEncoderTests(unittest.TestCase):
    def test_measured_golden_expressions(self):
        cases = (
            ("SYNOMDExtension", "pdf", "* && !(pdf)"),
            ("SYNOMDExtension", "pdf, docx", "* && !(pdf OR docx)"),
            ("SYNOMDOwnerUserID", "1034", "* && !1034"),
            ("SYNOMDOwnerGroupID", "100", "* && !100"),
            ("SYNOMDCodecs", "mp3", "* && !(mp3)"),
            ("SYNOMDAperture", "f/2.8", "* && ![f/2.8 TO f/2.8]"),
            ("SYNOMDExposureTimeString", "1/17 sec.", '* && !("1/17 sec.")'),
            ("SYNOMDExposureTimeString", '"1/17 sec."', '* && !("1/17 sec.")'),
            ("SYNOMDStarRating", "5", "* && !(5)"),
        )
        for field, value, expected in cases:
            with self.subTest(field=field, value=value):
                encoded = encode(condition(field, value))
                self.assertEqual(encoded, dict(field=field, value=expected))
                DsmClient.validate_query("Urlaub", "all", [encoded])
        self.assertEqual({f for f, _, _ in cases}, FIELDS)

    def test_normalization_escapes_literals_and_deduplicates_endings(self):
        self.assertEqual(encode(condition(value=" .PDF;docx, pdf "))["value"], "* && !(pdf OR docx)")
        self.assertEqual(encode(condition(value="c++"))["value"], r"* && !(c\+\+)")
        with self.assertRaises(ConfigurationError):  # multi-codec complement untested live
            encode(condition("SYNOMDCodecs", "h264 aac_lc"))
        self.assertEqual(encode(condition("SYNOMDCodecs", "x-y"))["value"], r"* && !(x\-y)")
        self.assertEqual(encode(condition("SYNOMDExposureTimeString", '  "1/125 sec."  '))["value"], '* && !("1/125 sec.")')

    def test_no_raw_fragments_invalid_ids_or_ranges(self):
        invalid = {
            "SYNOMDExtension": ["", ".", "..pdf", "pdf OR docx", "!(pdf)", "pdf*", 'p"df', "pdf\\doc", "pdf/abc", "x"*41, ",".join("x"+str(i) for i in range(51))],
            "SYNOMDOwnerUserID": ["", "name", "-1", "1 OR 2", " 1034", "１", "4294967296", "1.0", "1\n"],
            "SYNOMDOwnerGroupID": ["*", "!100", "100 && 1"],
            "SYNOMDCodecs": ["", "!(mp3)", "mp3 OR *", '"mp3"', "a\\b", "mp3\n"],
            "SYNOMDAperture": ["2.8", "[f/2.8 TO f/2.8]", "f/2.9", "!f/2.8"],
            "SYNOMDExposureTimeString": ["", "0 sec.", "1/0 sec.", "1/17 sec. OR x", '"1/17 sec.', '1/17 sec."', '"1/17 \\"sec."', r"1\/17 sec.", "[1/17 sec. TO 1/17 sec.]", "1/17\nsec."],
            "SYNOMDStarRating": ["0", "6", "5.0", "(5)", "!5", "5 OR 1"],
        }
        for field, values in invalid.items():
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ConfigurationError):
                    encode(condition(field, value))
        for field in FIELDS:
            with self.subTest(field=field), self.assertRaises(ConfigurationError):
                encode(dict(condition(field, "5"), end="6"))
        for field in ("SYNOMDFSSize", "SYNOMDAuthors", "SYNOMDContentModificationDate"):
            with self.assertRaises(ConfigurationError):
                encode(condition(field, "5"))

    def test_historical_text_not_and_original_positive_syntax_unchanged(self):
        self.assertEqual(encode(condition("SYNOMDCodecs", "mp3", "not"))["value"], "* && !mp3")
        self.assertEqual(encode(condition("SYNOMDExposureTimeString", '"1/125 sec."', "synology"))["value"], '["1/125 sec." TO "1/125 sec."]')
        self.assertEqual(encode(condition("SYNOMDOwnerUserID", "1034", "exact"))["value"], "[1034 TO 1034]")
        positive = complement(condition("SYNOMDExposureTimeString", "1/17 sec."))
        self.assertEqual(encode(positive)["value"], '["1/17 sec." TO "1/17 sec."]')

    def test_legacy_probe_catalog_does_not_claim_new_complements_through_old_local_matcher(self):
        from document_search.api_diagnostics.probe_catalog import validate_catalog
        catalog = json.loads((Path(__file__).parents[1]/"tools/probes/catalogs/pdf-extension.json").read_text(encoding="utf-8"))
        catalog["cases"][0]["positive"]["operator"] = "is_not"
        with self.assertRaises(ConfigurationError):
            validate_catalog(catalog)

    def test_uid_gid_boundaries_are_literal_and_missing_metadata_is_not_guessed(self):
        for field in ("SYNOMDOwnerUserID", "SYNOMDOwnerGroupID"):
            for value in ("0", "4294967295"):
                self.assertEqual(encode(condition(field, value))["value"], "* && !" + value)
            self.assertIsNone(condition_predicate(condition(field, "1034")))
        self.assertIsNone(local_filter([condition()]))
        self.assertIsNone(condition_predicate({"group": [PDF, DOCX], "negated": True}))

    def test_session_and_permission_errors_for_compiled_search_and_count_are_not_empty_results(self):
        from document_search.api.client import Session
        from document_search.errors import ApiError, SessionExpired
        class Backend:
            def __init__(self, code):
                self.code, self.requests = code, []
            def post(self, values):
                self.requests.append(values)
                return {"success": False, "error": {"code": self.code}}
        criteria = compile_criteria([{"group": [PDF, OWNER], "negated": True}])
        for method in ("search", "indicate"):
            for code, error in ((105, ApiError), (106, SessionExpired)):
                with self.subTest(method=method, code=code):
                    backend = Backend(code)
                    client = DsmClient(backend, session=Session("synthetic", 1000), clock=lambda: 100)
                    with self.assertRaises(error):
                        getattr(client, method)("Urlaub", criteria=criteria)
                    self.assertEqual(len(backend.requests), 1)
                    self.assertEqual(json.loads(backend.requests[0]["criteria_list"]), criteria)


class GroupComplementTests(unittest.TestCase):
    def test_de_morgan_and_multiple_sibling_groups(self):
        a = {"group": [PDF, OWNER]}
        b = {"group": [GROUP, DOCX]}
        not_a = dict(a, negated=True)
        self.assertEqual(compile_criteria([not_a]), [
            {"field": "SYNOMDExtension", "value": "* && !(pdf)"},
            {"field": "SYNOMDOwnerUserID", "value": "* && !1034"},
        ])
        encoded = compile_criteria([a, dict(b, negated=True), GROUP])
        self.assertEqual(encoded[0], encode(a))
        self.assertEqual(encoded[1:3], [encode(complement(GROUP)), encode(complement(DOCX))])
        self.assertEqual(encoded[3], encode(GROUP))
        DsmClient.validate_query("Urlaub", "all", encoded)
        self.assertEqual(compile_criteria([a, b]), [encode(a), encode(b)])
        with self.assertRaises(ConfigurationError):
            encode(not_a)  # never return a different dict/list shape

    def test_double_negation_uses_validated_positive_equality(self):
        for field, value in (("SYNOMDExtension", "pdf, docx"), ("SYNOMDOwnerUserID", "1034"), ("SYNOMDStarRating", "5"), ("SYNOMDExposureTimeString", "1/17 sec.")):
            negative = condition(field, value)
            wire = compile_criteria([{"group": [negative, PDF], "negated": True}])
            self.assertEqual(wire[0], encode(complement(negative)))
            self.assertFalse(wire[0]["value"].startswith("* && !"))

    def test_unsupported_comparisons_nesting_and_bad_flags_fail_closed(self):
        unsupported = [condition("SYNOMDFSSize", "10", "atleast"), condition("SYNOMDCodecs", "mp3", "contains"), condition("SYNOMDCodecs", "mp3", "not"), condition("SYNOMDOwnerUserID", "1034", "exact"), condition(value="document", operator="synology")]
        for member in unsupported:
            group = {"group": [PDF, member], "negated": True}
            self.assertTrue(group_exclusion_reason(group))
            with self.assertRaises(ConfigurationError):
                compile_criteria([group])
        for flag in ("false", 1, 0, None):
            with self.assertRaises(ConfigurationError):
                compile_criteria([{"group": [PDF, DOCX], "negated": flag}])
        for members in ([PDF], [PDF]*9, [PDF, {"group": [PDF, DOCX]}]):
            with self.assertRaises(ConfigurationError):
                compile_criteria([{"group": members, "negated": True}])

    def test_limits_are_checked_after_expansion_including_other_clauses(self):
        excluded = {"group": [PDF]*8, "negated": True}
        self.assertEqual(len(compile_criteria([excluded]*8, prefix=[encode(PDF)]*2)), 66)
        with self.assertRaisesRegex(ConfigurationError, "66 Suchfilter"):
            compile_criteria([excluded]*8, prefix=[encode(PDF)]*3)
        with self.assertRaisesRegex(ConfigurationError, "66 Suchfilter"):
            Filters.from_dict(dict(server_filters=True, kind="files", extra_criteria=[excluded]*8+[PDF]*2))
        DsmClient.validate_query("Urlaub", "all", compile_criteria([excluded]*8))


class NegationPersistenceTests(unittest.TestCase):
    def test_saved_search_roundtrip_and_immutable_query_preserve_all_flags(self):
        conditions = [{"group": [PDF, OWNER], "negated": True}, {"group": [GROUP, DOCX], "negated": False}, condition("SYNOMDExposureTimeString", "1/17 sec.")]
        query = NasQuery(text="Urlaub", mode="name", expand=True, exact_terms=["pdf"], extra_criteria=conditions)
        original = query.to_dict()
        conditions[0]["negated"] = False
        with tempfile.TemporaryDirectory() as folder:
            store = SavedSearches(Path(folder)/"searches.json")
            store.save_query("Ausschlüsse", query, ResultFilters())
            restored = NasQuery.from_dict(store.documents()["Ausschlüsse"]["nas_query"])
            self.assertEqual(restored.to_dict(), original)
            self.assertEqual(restored.criteria(), query.criteria())
            self.assertEqual(hash(restored), hash(query))
            self.assertEqual(store.load()["Ausschlüsse"]["schema"], 2)
        self.assertEqual(unified(query), query)
        self.assertIn("ODER-Gruppe ausschließen:", query.summary())
        self.assertIn("ist nicht", query.summary())

    def test_old_schema2_group_and_legacy_filters_keep_exact_wire_and_storage(self):
        old = NasQuery(text="Urlaub", extra_criteria=[{"group": [PDF, OWNER]}, condition("SYNOMDCodecs", "mp3", "not")])
        serialized = json.loads(json.dumps(old.to_dict()))
        restored = NasQuery.from_dict(serialized)
        self.assertEqual(restored.to_dict(), serialized)
        self.assertEqual(restored.criteria(), old.criteria())
        self.assertNotIn("negated", restored.to_dict()["extra_criteria"][0])
        migrated = unified(NasQuery(text="Urlaub", extensions="pdf", extra_criteria=[{"group": [PDF, OWNER], "negated": True}]))
        self.assertEqual(migrated.criteria()[0], encode(PDF))
        self.assertTrue(migrated.to_dict()["extra_criteria"][1]["negated"])

    def test_distinct_paths_with_colliding_doc_ids_survive_result_cache(self):
        from document_search.search.coordinator import SearchResultCache
        from document_search.search.models import SearchHit
        cache = SearchResultCache(generation=1)
        rows = [(SearchHit("same.pdf", f"/share/folder{i}/same.pdf", f"/volume1/share/folder{i}/same.pdf", False, "pdf", doc_id="collision"), None) for i in range(15)]
        self.assertEqual(len(cache.append(rows, 1)), 15)
        self.assertEqual(len(cache.append(rows, 1)), 0)
        self.assertEqual(len(cache.rows), 15)
