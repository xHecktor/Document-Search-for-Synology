"""Closed input formats of the diagnosis: requests, matrices, catalogs, privacy, session trials and test packages."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from document_search.api_diagnostics import testpackage
from document_search.api_diagnostics.native import import_native
from document_search.api_diagnostics.privacy import clean
from document_search.api_diagnostics.probe_catalog import validate_catalog
from document_search.api_diagnostics.reference_package import ReferencePackage, expected_matches
from document_search.api_diagnostics.session_trial import evidence
from document_search.errors import ConfigurationError

API = "SYNO.Finder.FileIndexing.Search"
CALL = {"api": API, "method": "search"}


class FolderCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, value, name="input.json"):
        path = self.folder / name
        path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
        return path


class NativeImportTests(FolderCase):
    def har(self, *requests):
        return self.write({"log": {"entries": [{"request": r} for r in requests]}})

    def test_values_come_from_address_form_and_body(self):
        url = "https://nas.example.invalid/webapi/entry.cgi?api=" + API + "&method=search"
        cases = [
            ({"url": url + "&size=5"}, {"size": 5}),
            ({"url": url, "postData": {"params": [{"name": "size", "value": "6"}, {"name": "from"}]}}, {"size": 6, "from": ""}),
            ({"url": url, "postData": {"mimeType": "application/json; charset=utf-8", "text": '{"size": 7}'}}, {"size": 7}),
            ({"url": url, "postData": {"mimeType": "application/json", "text": "[1]"}}, {}),
            ({"postData": {"text": "api=" + API + "&method=search&size=8&_sid=x"}}, {"size": 8}),
        ]
        for request, expected in cases:
            self.assertEqual(import_native(self.har({"url": "https://nas.example.invalid/"}, request)).params, {**CALL, **expected})

    def test_exactly_one_search_is_needed(self):
        call = {"postData": {"text": "api=" + API + "&method=search"}}
        for requests in ((), (call, call), ({"postData": {"text": "api=" + API + "&method=get"}},)):
            with self.assertRaisesRegex(ConfigurationError, "exactly one Finder search request"):
                import_native(self.har(*requests))

    def test_invalid_input_has_one_message(self):
        for value in ("{", "[]", {"log": {"entries": {}}}, {"log": {}}, {"log": {"entries": [1]}}, {"parameters": []}, {"parameters": {str(n): n for n in range(101)}},
                      {"api": "x"}, {"method": "x"}, {"version": 0}, {"version": "x"}, {"keyword": "x" * 256001}):
            with self.subTest(value=str(value)[:40]), self.assertRaisesRegex(ConfigurationError, "No valid local Finder"):
                import_native(self.write(value))
        with self.assertRaisesRegex(ConfigurationError, "limited to 8 MiB"):
            import_native(self.write(" " * (8 * 1024 * 1024 + 1)))

    def test_only_known_reference_values_are_kept(self):
        reference = {"files": 3, "folders": -1, "api_total": True, "category": "images", "categories": {"audio": 1, "other": 2, "video": "x"},
                     "dsm_version": "7.3-1", "package_version": "x", "other": 1}
        result = import_native(self.write({"request": {"keyword": '"x"', "cookies": "x"}, "reference": reference}))
        self.assertEqual(result.reference, {"files": 3, "category": "images", "categories": {"audio": 1}, "dsm_version": "7.3-1"})
        self.assertEqual(result.params, {"keyword": "x"})
        self.assertEqual(import_native(self.write({"parameters": {}, "reference": [1]})).reference, {})


class MatrixTests(FolderCase):
    ROW = {"datei": "a/b.pdf", "erwartete_metadaten": "Title=x", "bytes": "5", "sha256": "A" * 64}

    def load(self, rows, root="/docs/package/"):
        return ReferencePackage.load(self.write(rows), root)

    def test_a_valid_matrix_is_normalized(self):
        package = self.load([dict(self.ROW, other=1, dateisystem_mtime=5)])
        self.assertEqual(package.rows, (dict(self.ROW, bytes=5, sha256="a" * 64, dateisystem_mtime="5"),))
        self.assertEqual((package.root, package.path(package.rows[0])), ("/docs/package", "/docs/package/a/b.pdf"))

    def test_every_other_form_is_refused(self):
        rows = [[], {}, [1], [self.ROW] * 2, [self.ROW] * 101]
        rows += [[dict(self.ROW, datei=name)] for name in (1, "", "x" * 513, "a\\b", "/a", "a/../b", "C:/a", "a\nb")]
        rows += [[dict(self.ROW, **change)] for change in ({"erwartete_metadaten": 1}, {"erwartete_metadaten": "x" * 8193}, {"bytes": True}, {"bytes": -1},
                                                         {"bytes": "x"}, {"sha256": 1}, {"sha256": "x"})]
        rows.append([{k: v for k, v in self.ROW.items() if k != "bytes"}])
        for value in rows:
            with self.subTest(value=str(value)[:60]), self.assertRaisesRegex(ConfigurationError, "Check matrix invalid"):
                self.load(value)
        for root in ("docs", "//docs", "/docs\\a", "/docs/../a", "/docs\na", "/" + "x" * 1024):
            with self.subTest(root=root[:20]), self.assertRaisesRegex(ConfigurationError, "Check matrix invalid"):
                self.load([self.ROW], root)
        with self.assertRaisesRegex(ConfigurationError, "too large"):
            self.load(" " * (2 * 1024 * 1024 + 1))

    def test_expected_values_are_compared_by_their_kind(self):
        self.assertTrue(expected_matches("SYNOMDExposureTimeString", "1/125 sec.", ('"1/125 sec."',)))
        self.assertFalse(expected_matches("SYNOMDAperture", "2.8", ("x",)))
        self.assertTrue(expected_matches("SYNOMDFSSize", "5", 5.0))
        self.assertTrue(expected_matches("SYNOMDTitle", "x", ("y", '"x"')))


class CatalogTests(unittest.TestCase):
    def catalog(self, **changes):
        side = {"operator": "contains", "value": "x", "end": ""}
        case = {"id": "case-a", "description": "example", "test_type": "metadata_pair", "field": "SYNOMDTitle", "positive": side, "negative": dict(side, value="y"),
                "expected": {"positive": "includes_known_witness", "negative": "excludes_known_witness"}, "reference": "known_returned_metadata",
                "estimated_requests": 4, "experimental": False, **changes}
        return {"schema_version": 1, "application": "universal_search", "capability": "finder_metadata_search", "budget": {"requests": 5, "seconds": 5}, "cases": [case]}

    def test_each_rule_has_its_message(self):
        value = self.catalog()
        self.assertEqual(validate_catalog(value), value)
        self.assertIsNot(validate_catalog(value)["cases"], value["cases"])
        root = [({"schema_version": 2}, "version not supported"), ({"application": "x"}, "not allowed"), ({"capability": "x"}, "not allowed"),
                ({"budget": {"requests": 0, "seconds": 5}}, "outside the allowed limits"), ({"budget": {"requests": 5, "seconds": 1801}}, "outside the allowed limits"),
                ({"budget": {}}, "missing or unknown fields"), ({"cases": []}, "1 to 100"), ({"cases": value["cases"] * 2}, "ID invalid or duplicate")]
        cases = [({"id": "1"}, "ID invalid or duplicate"), ({"description": ""}, "description invalid"), ({"description": "a\nb"}, "description invalid"),
                 ({"test_type": "x"}, "Probe type or reference type"), ({"reference": "x"}, "Probe type or reference type"), ({"field": "x"}, "NAS field not allowed"),
                 ({"experimental": 1}, "Experiment marker"), ({"estimated_requests": 5}, "Experiment marker"), ({"expected": {}}, "Expected effect"),
                 ({"negative": {}}, "missing or unknown fields"), ({"negative": {"operator": "x", "value": "", "end": ""}}, "Operator not supported"), ({"other": 1}, "missing or unknown fields")]
        for changed, message in [({**value, **change}, message) for change, message in root] + [(self.catalog(**change), message) for change, message in cases]:
            with self.subTest(message=message), self.assertRaisesRegex(ConfigurationError, message):
                validate_catalog(copy.deepcopy(changed))


class PrivacyTests(unittest.TestCase):
    def test_only_fixed_values_stay_readable(self):
        value = {"agent": "sus", "sorter_field": "relevance", "file_type": "", "sorter_direction": "asc", "requestFormat": "JSON", "path": "entry.cgi",
                 "size": 5, "field": "SYNOMDTitle", "has_error": None}
        self.assertEqual(clean(value), value)
        for key, other in (("agent", "x"), ("sorter_field", "x"), ("file_type", "x"), ("sorter_direction", "x"), ("requestFormat", "x"),
                           ("path", "/docs"), ("path", "../entry.cgi"), ("path", 1), ("keyword", 5), ("field", "x"), ("field", 1), ("agent", ["x"])):
            expected = ["[anonymized]"] if isinstance(other, list) else "[anonymized]"
            self.assertEqual(list(clean({key: other}).values()), [expected])
        self.assertEqual(list(clean({"_sid": {"x": 1}}).values()), ["[removed]"])

    def test_depth_and_length_are_limited(self):
        self.assertEqual(clean([1.5, True, None], "size"), [1.5, True, None])
        self.assertEqual(len(clean(["x"] * 101)), 100)
        self.assertEqual(clean("x", depth=11), "[truncated]")


class SessionEvidenceTests(unittest.TestCase):
    ACTIVE = dict(mode="periodic", outcome="valid", uncontaminated=True, probes=3, elapsed_seconds=898, duration_minutes=15, timestamp=1000, process_id=1,
                  auth_generation=2, dsm_version="7.3", configured_timeout_minutes=5)
    IDLE = dict(ACTIVE, mode="idle", outcome="expired", dsm_code=106, auth_generation=1)

    def found(self, active=None, idle=None, scope="s", now=2000):
        reports = [{"scope": "s", "session_trial": {**self.IDLE, **(idle or {})}}, {"scope": "s"}, {"scope": "s", "session_trial": {**self.ACTIVE, **(active or {})}}]
        return evidence(reports, scope, now=now)

    def test_a_comparable_pair_is_evidence(self):
        self.assertEqual(self.found(), {**self.ACTIVE, "idle_expired": True, "periodic_survived": True})
        self.assertIsNone(self.found(scope="x"))

    def test_every_deviation_prevents_the_evidence(self):
        for change in ({"mode": "idle"}, {"outcome": "expired"}, {"uncontaminated": False}, {"probes": 2}, {"elapsed_seconds": 897}, {"timestamp": 2001}):
            self.assertIsNone(self.found(active=change), change)
        for change in ({"mode": "x"}, {"outcome": "x"}, {"dsm_code": 119}, {"uncontaminated": False}, {"process_id": 2}, {"auth_generation": 2}, {"dsm_version": "7.2"},
                       {"configured_timeout_minutes": 6}, {"duration_minutes": 16}, {"elapsed_seconds": 897}, {"timestamp": 2001}):
            self.assertIsNone(self.found(idle=change), change)
        self.assertIsNone(self.found(active={"dsm_version": "unknown"}, idle={"dsm_version": "unknown"}))
        self.assertIsNone(self.found(now=31 * 86400))


class PackageTests(FolderCase):
    def setUp(self):
        super().setUp()
        rows = [dict(datei=testpackage.FOLDER + "/new.txt", dateisystem_mtime="2024-01-02 03:04:05", content=b"new")]
        patcher = patch.object(testpackage, "matrix_rows", lambda: copy.deepcopy(rows))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.matrix = self.folder / "TESTMATRIX.json"

    def test_a_new_package_needs_an_empty_folder(self):
        self.assertEqual(testpackage.build(self.folder / "new", create=True), (1, 1, 1))
        self.write("x", "other.txt")
        with self.assertRaisesRegex(SystemExit, "is not empty"):
            testpackage.build(self.folder, create=True)
        with self.assertRaisesRegex(SystemExit, "There is no TESTMATRIX.json"):
            testpackage.build(self.folder)

    def test_an_existing_package_is_extended_once(self):
        self.write("x", "old.txt")
        old = {"datei": "old.txt", "dateisystem_mtime": "2024-01-02 03:04:05"}
        self.write([old, {"datei": testpackage.FOLDER + "/new.txt"}], "TESTMATRIX.json")
        before = self.matrix.read_bytes()
        self.assertEqual(testpackage.build(self.folder), (1, 2, 2))
        rows = json.loads(self.matrix.read_text(encoding="utf-8"))
        self.assertEqual([(r["datei"], r.get("bytes")) for r in rows], [("old.txt", None), (testpackage.FOLDER + "/new.txt", 3)])
        backup = self.folder / "TESTMATRIX.vor-1.2.0.json"
        self.assertEqual(backup.read_bytes(), before)
        self.assertEqual(testpackage.build(self.folder, set_existing_mtimes=False), (1, 2, 0))
        self.assertEqual(backup.read_bytes(), before)

    def test_a_wrong_folder_is_refused_unchanged(self):
        self.write({}, "TESTMATRIX.json")
        with self.assertRaisesRegex(SystemExit, "not a list"):
            testpackage.build(self.folder)
        self.write([{"datei": "a"}], "TESTMATRIX.json")
        with self.assertRaisesRegex(SystemExit, "Only 0 of 1 files"):
            testpackage.build(self.folder)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["TESTMATRIX.json"])


if __name__ == "__main__":
    unittest.main()
