"""What a check report may contain, and how local reports become public ones."""
import copy
import math
import unittest

from document_search.api_diagnostics import reports as R
from document_search.api_diagnostics.values import CONFIRMED, CONTRADICTORY
from document_search.errors import ConfigurationError

FIELD = "SYNOMDFSSize"


def valid(**changes):
    value = R.new_report()
    value["results"] = [{"id": "case-a", "status": "confirmed"}]
    value.update(changes)
    return value


def with_row(**changes):
    return valid(results=[{"id": "case-a", "status": "confirmed", **changes}])


class ReportValidationTests(unittest.TestCase):
    def refused(self, cases, message, build=valid):
        for changes in cases:
            with self.subTest(changes=str(changes)[:80]):
                with self.assertRaises(ConfigurationError) as caught:
                    R.validate_report(build(**changes))
                self.assertEqual(str(caught.exception), message)

    def test_a_valid_report_is_returned_as_an_independent_copy(self):
        value = valid()
        result = R.validate_report(value)
        self.assertEqual(result, value)
        result["results"][0]["status"] = "incomplete"
        self.assertEqual(value["results"][0]["status"], "confirmed")

    def test_root_fields_and_schema_version_are_closed(self):
        self.refused([{"unknown": 1}, {"diagnostic_schema_version": 2}, {"diagnostic_schema_version": True}],
                     "Report schema unknown or fields not allowed.")
        missing = valid()
        del missing["scope"]
        for value in (missing, [], None):
            with self.assertRaisesRegex(ConfigurationError, "Report schema unknown"):
                R.validate_report(value)

    def test_each_root_value_has_its_own_message(self):
        self.refused([{"application": "x"}, {"check_type": "x"}, {"status": "x"}, {"stop_reason": "x"}], "Report type or check status invalid.")
        self.refused([{"id": 1}, {"id": "A" * 32}], "Report ID invalid.")
        self.refused([{"application_version": 1}, {"dsm_version": "x y"}, {"package_version": ""}, {"tool_version": "v1"}], "Version invalid.")
        self.refused([{"tool": 1}, {"tool": "x"}], "Tool ID invalid.")
        self.refused([{"scope": 1}, {"scope": "a"}], "Report scope invalid.")
        self.refused([{"timestamp": -1}, {"timestamp": 10**12}, {"request_count": 1.0}, {"request_count": 100001}, {"elapsed_seconds": 86401},
                      {"elapsed_seconds": math.nan}], "Report counters invalid.")
        self.refused([{"limitations": ()}, {"limitations": ["x"]}, {"error_codes": ()}, {"error_codes": [1] * 1001},
                      {"error_codes": [True]}, {"error_codes": [1000000]}], "Report evidence invalid.")
        self.refused([{"results": {}}, {"results": [{}] * 2001}], "Too many check results.")
        self.refused([{"running": 1}], "Invalid run state.")

    def test_reference_pagination_and_run_evidence(self):
        self.refused([{"reference_evidence": value} for value in (
            [], {"x": 1}, {"matrix_files": 101}, {"identified_files": True}, {"complete": 1},
            {"metadata_availability": []}, {"metadata_availability": {"x": 1}}, {"metadata_availability": {FIELD: 101}})],
            "Invalid reference package evidence.")
        self.refused([{"pagination": {}}, {"pagination_controls": [1]}, {"pagination": [{"x": 1}]}, {"pagination": [{"size": 1}] * 201}],
                     "Invalid pagination evidence.")
        self.refused([{"run_evidence": value} for value in ([], {"x": 1}, {"paused": 1}, {"confirmed": -1}, {"confirmed": True})],
                     "Invalid run figures.")
        value = valid(running=False, reference_evidence={"matrix_files": 3, "complete": True, "metadata_availability": {FIELD: 1}},
                      pagination=[{"size": 10, "has_error": False}], run_evidence={"paused": False, "confirmed": 1})
        self.assertEqual(R.validate_report(value), value)

    def test_result_rows_are_closed_and_unique(self):
        self.refused([{"unknown": 1}, {"id": 1}, {"id": "1a"}, {"status": "x"}], "Check result invalid or duplicate.", with_row)
        self.refused([{"results": [1]}, {"results": [{"id": "case-a"}]}, {"results": [{"id": "case-a", "status": "confirmed"}] * 2}],
                     "Check result invalid or duplicate.")
        self.refused([{"field": "x"}, {"field": FIELD, "operator": "x"}], "Unknown check field or operator.", with_row)
        self.refused([{key: 1} for key in ("positive", "negative", "native_syntax", "selected", "attempted", "reused")],
                     "Counter-check invalid.", with_row)
        self.refused([{"duration_ms": -1}, {"identity_count": 1.5}, {"identity_count": 100001}], "Result counter invalid.", with_row)
        self.refused([{"api_error": True}, {"api_error": 1000000}], "API error code invalid.", with_row)
        self.refused([{"api": 1}, {"api": "x y"}, {"method": 1}, {"method": "a-b"}], "API name invalid.", with_row)
        self.refused([{"reason": "x"}], "Unknown result reason.", with_row)
        self.refused([{"evidence": []}, {"evidence": {"x": {}}}, {"evidence": {"positive": 1}}, {"evidence": {"positive": {"x": 1}}}],
                     "Evidence fields not allowed.", with_row)
        self.refused([{"explanation": 1}, {"explanation": "x"}], "Explanation text not allowed.", with_row)

    def test_response_schemas_are_closed(self):
        deep = {"type": "string"}
        for _ in range(14):
            deep = {"type": "object", "keys": {"data": deep}}
        self.refused([{"response_schema": value} for value in (
            1, {"type": "x"}, {"type": "object", "x": 1}, {"type": "object", "keys": []}, {"type": "object", "keys": {"example person": {"type": "null"}}},
            {"type": "array", "items": {}}, {"type": "array", "items": [{"type": "null"}] * 51}, deep)], "Response schema invalid.", with_row)
        good = {"type": "object", "keys": {"unknown-key:0123456789ab": {"type": "array", "items": [{"type": "null"}]}}}
        self.assertEqual(R.validate_report(with_row(parameter_schema=good))["results"][0]["parameter_schema"], good)

    def test_the_first_problem_decides_and_broken_values_give_one_message(self):
        self.refused([{"id": 1, "tool": 1}], "Report ID invalid.")
        self.refused([{"application": []}, {"stop_reason": {}}], "Check report contains invalid data; no import.")

    def test_the_size_is_limited(self):
        rows = [{"id": f"case-{n}", "status": "confirmed", "criteria": {f"key{i}": "x" for i in range(100)}} for n in range(1500)]
        self.refused([{"results": rows}], "Report larger than 2 MiB.")


class PublicReportTests(unittest.TestCase):
    def test_side_evidence_keeps_only_bounded_known_values(self):
        evidence = R.side_evidence({"passed": None, "complete": False, "hits": 3, "x": 1, "reason": "x", "api_error": 5, "pages": -1,
                                    "count_evidence": {"search_totals": [1, 2], "partial": None, "indicate": {"file": 4}}})
        self.assertEqual(evidence, {"hits": 3, "api_error": 5, "search_totals": [1, 2], "partial": None, "native_file_count": 4,
                                    "response_complete": False, "status": "incomplete"})
        self.assertEqual(R.side_evidence({"passed": True})["status"], "passed")
        self.assertEqual(R.side_evidence({"passed": False})["status"], "failed")

    def test_a_filter_report(self):
        field = FIELD
        row = dict(field=field, operator="exact", selected=True, attempted=True, native_syntax=CONFIRMED, reason="x",
                   positive={"passed": True, "reason": "not_started"}, negative={"passed": False, "api_error": 7})
        result = R.public_report({"id": "x", "timestamp": 5, "filter_validation": {"rows": [row, dict(row, operator="atleast", selected=False)], "duration_ms": 1500},
                                  "requests": [{"dsm_code": 7}, {"dsm_code": 7}, {"dsm_code": None}], "budget": {"requests": 9}, "scope": "x"})
        first, second = result["results"]
        self.assertEqual((first["status"], first["api_error"], first["reason"], first["native_syntax"]), ("contradicted", 7, "incomplete_pair", True))
        self.assertEqual(first["evidence"]["positive"], {"status": "passed", "reason": "not_started"})
        self.assertEqual(second["status"], "not_tested")
        self.assertEqual((result["check_type"], result["elapsed_seconds"], result["error_codes"], result["scope"], result["request_count"]),
                         ("filters", 1.5, [7], None, 3))
        self.assertEqual(result["run_evidence"], dict(maximum_requests=9, confirmed=0, contradicted=1, incomplete=0, not_tested=0,
                         execution_complete=True, evaluation_complete=True, cancelled=False, paused=False))

    def test_tests_cases_and_additional_checks(self):
        result = R.public_report({"id": "0" * 32, "timestamp": 5, "tests": [{"id": "dns", "status": "passed"}, {"id": "a b", "status": "observed"}],
                                  "selected_tests": ["dns", "session"], "stop_reason": "unknown"})
        self.assertEqual([r["status"] for r in result["results"]], ["confirmed", "incomplete", "not_tested"])
        self.assertEqual((result["results"][2]["reason"], result["status"]), ("legacy_limitations", "incomplete"))
        result = R.public_report({"tool": "native-browser-audit", "tool_version": "2.0", "cases": [
            {"id": "case-a", "syntax_comparison": "matches", "status": "native_request_observed"}, {"id": "case-b"}],
            "or_group_validation": [{"id": "case-a", "status": CONFIRMED, "reason": "x", "or": {"passed": True}}],
            "photo_probes": {"order": [{"status": CONTRADICTORY, "reason": "x", "hits": 2}]}, "not_variants": [{"id": "case-n", "reason": "not_started"}]})
        self.assertEqual((result["tool"], result["tool_version"], result["check_type"]), ("native-browser-audit", "2.0", "browser_audit"))
        self.assertEqual([(r["id"], r["status"], r.get("reason"), r.get("evidence")) for r in result["results"]], [
            ("case-a", "incomplete", None, None), ("case-b", "incomplete", None, None),
            ("auxiliary-0", "confirmed", "paired_metadata_identity", {"or": {"status": "passed"}}),
            ("auxiliary-1", "contradicted", "contradictory_metadata_identity", {"positive": {"hits": 2}}),
            ("case-n", "incomplete", "not_started", {"positive": {"reason": "not_started"}})])

    def test_reference_package_and_public_input(self):
        result = R.public_report({"filter_validation": {}, "reference_package": {"matrix_files": 2, "x": 1, "metadata_availability": {FIELD: 1, "x": 2}},
                                  "running": True, "pagination": [{"size": 1, "x": 2}]})
        self.assertEqual(result["reference_evidence"], {"matrix_files": 2, "metadata_availability": {FIELD: 1}})
        self.assertEqual((result["check_type"], result["running"], result["pagination"]), ("reference_package", True, [{"size": 1}]))
        again = R.public_report(dict(copy.deepcopy(result), extra=1, dsm_version="example"))
        self.assertEqual(again, dict(result, dsm_version=R.UNKNOWN_VERSION))


if __name__ == "__main__":
    unittest.main()
