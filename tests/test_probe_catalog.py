import copy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from document_search.api_diagnostics.probe_catalog import load_catalog, validate_catalog, run_catalog, MAX_BYTES
from document_search.api_diagnostics.runner import DiagnosticRunner
from document_search.api_diagnostics.reports import validate_report, new_report, compatible, load_report
from document_search.errors import ConfigurationError
from tests.test_filter_validation import FilterBackend, make_service

EXAMPLE = Path(__file__).resolve().parents[1] / "tools/probes/catalogs/pdf-extension.json"


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.catalog = load_catalog(EXAMPLE)

    def test_machine_readable_schema_uses_the_same_field_operator_matrix(self):
        from document_search.api_diagnostics.probe_catalog import json_schema
        schema = json_schema()
        self.assertEqual(schema, json.loads((EXAMPLE.parent.parent / "catalog.schema.json").read_text(encoding="utf-8")))
        self.assertEqual(len(schema["properties"]["cases"]["items"]["allOf"]), 28)

    def execute(self, *, backend=None, cancelled=None, requests=100):
        backend = backend or FilterBackend()
        runner = DiagnosticRunner(make_service(backend), cancelled or threading.Event(), keyword="private-query", request_budget=requests)
        return run_catalog(runner, self.catalog), backend

    def test_exportable_run_evidence_keeps_selected_and_effective_budgets(self):
        result,_=self.execute(requests=50)
        self.assertEqual(result["run_evidence"]["maximum_requests"],min(50,self.catalog["budget"]["requests"]))
        self.assertEqual(result["run_evidence"]["selected_combinations"],len(self.catalog["cases"]))
        self.assertTrue(result["run_evidence"]["execution_complete"])
        self.assertEqual(validate_report(result),result)

    def test_new_case_added_only_in_json_runs_paired_real_validator(self):
        changed = copy.deepcopy(self.catalog["cases"][0])
        changed["id"] = "second-json-only-case"
        changed["negative"]["value"] = "jpg"
        self.catalog["cases"].append(changed)
        duplicate = copy.deepcopy(self.catalog["cases"][0])
        duplicate["id"] = "cached-third-case"
        self.catalog["cases"].append(duplicate)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "additional-case.json"
            path.write_text(json.dumps(self.catalog), encoding="utf-8")
            self.catalog = load_catalog(path)
        result, backend = self.execute()
        self.assertEqual([r["status"] for r in result["results"]], ["confirmed"] * 3)
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(backend.filtered_requests, 3)  # identical requests reused
        self.assertFalse(result["results"][0]["native_syntax"])
        text = json.dumps(result)
        for secret in ("private-query", "private-person", "private-user", "session-for-tests", "document.pdf"):
            self.assertNotIn(secret, text)

    def test_ignored_filter_is_counterexample_not_success(self):
        backend = FilterBackend()
        backend.ignored = True
        result, _ = self.execute(backend=backend)
        self.assertEqual(result["status"], "contradicted")
        self.assertFalse(result["results"][0]["negative"])

    def test_missing_metadata_never_proves_negative(self):
        backend = FilterBackend()
        backend.row.pop("SYNOMDExtension")
        result, _ = self.execute(backend=backend)
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(result["results"][0]["negative"])

    def test_budget_cancel_and_repeated_errors_stop(self):
        result, backend = self.execute(requests=1)
        self.assertLessEqual(len(backend.requests), 1)
        self.assertIn(result["stop_reason"], ("request_budget", "catalog_unavailable"))
        event = threading.Event()
        event.set()
        result, backend = self.execute(cancelled=event)
        self.assertEqual(result["stop_reason"], "cancelled")
        self.assertEqual(backend.requests, [])
        backend = FilterBackend()
        backend.cancel_event = threading.Event()
        result, _ = self.execute(backend=backend, cancelled=backend.cancel_event)
        self.assertEqual(result["stop_reason"], "cancelled")
        self.assertNotEqual(result["status"], "confirmed")
        backend = FilterBackend()
        backend.transient = 1600
        result, _ = self.execute(backend=backend)
        self.assertEqual(result["stop_reason"], "paused_repeated_transient_errors")
        self.assertLessEqual(backend.filtered_requests, 2)

    def test_time_limit_and_expired_session_do_not_start_login(self):
        import time
        backend = FilterBackend()
        runner = DiagnosticRunner(make_service(backend), threading.Event(), keyword="private-query")
        runner.wire.deadline = time.monotonic() - 1
        result = run_catalog(runner, self.catalog)
        self.assertEqual(result["stop_reason"], "time_budget")
        self.assertEqual(backend.requests, [])
        backend = FilterBackend()
        backend.transient = 106
        result, _ = self.execute(backend=backend)
        self.assertEqual(result["stop_reason"], "session_expired")
        self.assertFalse(any(r.get("method") == "login" for r in backend.requests))

    def test_unknown_schema_operator_api_and_executable_fields_are_rejected(self):
        variants = []
        for key, val in (("schema_version", 999), ("api", "SYNO.FileStation.Delete"), ("url", "https://elsewhere.invalid"), ("python", "__import__('os')")):
            c = copy.deepcopy(self.catalog)
            c[key] = val
            variants.append(c)
        c = copy.deepcopy(self.catalog)
        c["cases"][0]["positive"]["operator"] = "execute"
        variants.append(c)
        for c in variants:
            with self.assertRaises(ConfigurationError):
                validate_catalog(c)

    def test_invalid_large_and_duplicate_json_rejected_without_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cases.json"
            for value in (b"{", b"x" * (MAX_BYTES+1), b'{"schema_version":1,"schema_version":2}'):
                path.write_bytes(value)
                with self.assertRaises(ConfigurationError):
                    load_catalog(path)

    def test_report_import_is_strict_and_application_comparison_separate(self):
        report, _ = self.execute()
        self.assertEqual(validate_report(report), report)
        other = dict(report, application="synology_drive")
        self.assertFalse(compatible(report, other))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            with patch("subprocess.run") as run:
                self.assertEqual(load_report(path), report)
                run.assert_not_called()
            report["password"] = "must-never-import"
            path.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaises(ConfigurationError):
                load_report(path)

    def test_import_keeps_detailed_existing_record_and_export_removes_scope(self):
        from document_search.api_diagnostics.store import DiagnosticStore
        from document_search.api_diagnostics.reports import write_report
        result, _ = self.execute()
        with tempfile.TemporaryDirectory() as directory:
            store = DiagnosticStore(Path(directory) / "history.sqlite")
            detailed = dict(result, local_detail="existing-detail")
            store.save(detailed)
            self.assertFalse(store.import_report(result))
            self.assertEqual(store.history()[0]["local_detail"], "existing-detail")
            path = Path(directory) / "public.json"
            write_report(result, path)
            public = load_report(path)
            self.assertIsNone(public["scope"])

    def test_public_observation_comparison_detects_schema_changes_without_value_changes(self):
        from document_search.api_diagnostics.store import compare
        original = new_report(application_name="synology_drive", check_type="source_observation", tool="drive-observer",scope="a"*64)
        original["results"] = [dict(id="observed-read", status="incomplete", parameter_schema={"type":"object"}, response_schema={"type":"object"})]
        changed = copy.deepcopy(original)
        changed["results"][0]["response_schema"] = {"type":"array"}
        changed["results"][0]["parameter_schema"] = {"type":"object", "keys":{"offset":{"type":"integer"}}}
        difference = compare(original, changed)
        self.assertEqual(difference["response_schemas_changed"], ["observed-read"])
        self.assertEqual(difference["parameter_schemas_changed"], ["observed-read"])
        self.assertEqual(difference["results_changed"], [])


if __name__ == "__main__":
    unittest.main()
