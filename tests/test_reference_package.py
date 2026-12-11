"""Simulated indexed reference documents; no real NAS access or matrix contents."""

import copy
from decimal import Decimal
from fractions import Fraction
import json
from pathlib import Path
import re
import tempfile
import threading
import unittest
from document_search.api.client import INDICATE_API
from document_search.api_diagnostics.reference_package import (
    ReferencePackage,
    ReferenceValidator,
)
from document_search.api_diagnostics.runner import DiagnosticRunner
from document_search.api_diagnostics.filter_validation import CONFIRMED, UNKNOWN
from document_search.api_diagnostics.store import DiagnosticStore, export
from document_search.search.criteria import FIELDS
from document_search.errors import ConfigurationError
from tests.test_filter_validation import FilterBackend, make_service
from tests.test_client import hit


class ReferenceBackend(FilterBackend):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.ignored = False
        self.omit = set()
        self.native_available = True
        for name, size, title in [
            ("same.txt", 100, "Alpha title"),
            ("second.txt", 200, "Beta title"),
        ]:
            row = hit(name, "/reference/" + name)
            for field, (_, kind) in FIELDS.items():
                row[field] = (
                    1700000000
                    if kind == "date"
                    else (
                        100
                        if kind in ("size", "number", "duration", "identity")
                        else "txt" if kind == "extensions" else "Alpha value"
                    )
                )
            row.update(
                SYNOMDIsDir="n",
                SYNOMDFSSize=size,
                SYNOMDTitle=title,
                SYNOMDAperture="f/2.8",
                SYNOMDExposureTimeString="1/125 sec.",
                SYNOMDStarRating=3,
                SYNOMDCodecs="h264",
            )
            self.rows.append(row)
        foreign = copy.deepcopy(self.rows[0])
        foreign["SYNOMDSharePath"] = "/foreign/same.txt"
        self.rows.append(foreign)

    def selected(self, values):
        keyword = json.loads(values["keyword"])
        quoted = re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', keyword)
        names = [re.sub(r"\\(.)", r"\1", v) for v in quoted]
        rows = [
            copy.deepcopy(row)
            for row in self.rows
            if not names or row["SYNOMDFSName"] in names
        ]
        for clause in json.loads(values["criteria_list"]):
            if self.ignored:
                continue
            field, expression = clause["field"], clause["value"]

            def match(row):
                value = row.get(field)
                if value is None:
                    return False
                if field == "SYNOMDIsDir":
                    return str(value).lower() == expression.lower()

                def number(v):
                    return Fraction(
                        str(v).strip('"').removeprefix("f/").removesuffix(" sec.")
                    )

                if expression.startswith("["):
                    low, high = expression[1:-1].split(" TO ")
                    try:
                        return (low == "*" or number(value) >= number(low)) and (
                            high == "*" or number(value) <= number(high)
                        )
                    except (ValueError, ZeroDivisionError):
                        return False
                plain = expression.removeprefix("* && ")
                excluded = plain.startswith("!")
                text = plain[1:] if excluded else plain
                text = text.strip("()").strip('"')
                text = re.sub(r"\\(.)", r"\1", text)
                found = text.casefold() in str(value).casefold()
                return not found if excluded else found

            rows = [row for row in rows if match(row)]
        for row in rows:
            for field in self.omit:
                row.pop(field, None)
        return rows

    def post(self, values):
        if values["api"] == "SYNO.API.Info":
            response = super().post(values)
            if self.native_available:
                response["data"][INDICATE_API] = dict(
                    path="entry.cgi", minVersion=1, maxVersion=1, requestFormat="JSON"
                )
            return response
        if values["api"].endswith(".Search") or values["api"] == INDICATE_API:
            self.requests.append(copy.deepcopy(values))
            rows = self.selected(values)
            if values["api"] == INDICATE_API:
                return dict(
                    success=True,
                    data=dict(
                        file=len(rows), document=len(rows), image=0, audio=0, video=0
                    ),
                )
            offset, size = json.loads(values["from"]), json.loads(values["size"])
            return dict(
                success=True,
                data=dict(
                    hits=rows[offset : offset + size],
                    total=len(rows) * 4,
                    has_error=False,
                    unavail=[],
                ),
            )
        return super().post(values)


class ReferencePackageTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "TESTMATRIX.json"
        self.matrix = [
            dict(
                datei=name,
                gruppe="TXT",
                zweck="synthetic",
                erwartete_metadaten="Title=" + title,
                bytes=size,
                sha256="a" * 64,
                dateisystem_mtime="2024-01-01 12:00:00",
            )
            for name, size, title in [
                ("same.txt", 100, "Alpha title"),
                ("second.txt", 200, "Beta title"),
            ]
        ]
        self.path.write_text(json.dumps(self.matrix), encoding="utf-8")
        self.backend = ReferenceBackend()
        self.service = make_service(self.backend)

    def run_reference(
        self,
        *,
        budget=300,
        history=(),
        key=b"x" * 32,
        fields=None,
        originals_only=False,
    ):
        runner = DiagnosticRunner(
            self.service, threading.Event(), request_budget=budget, seconds=600
        )
        validator = ReferenceValidator(
            runner,
            ReferencePackage.load(self.path, "/reference"),
            privacy_key=key,
            history=history,
            pagination_pages=5,
            fields=fields,
        )
        if originals_only:
            for row in validator.rows:
                row["selected"] &= row["operator_family"] == "original_synology"
        return validator.run()

    def test_actual_matrix_schema_and_duplicate_names_use_full_nas_identity(self):
        other = copy.deepcopy(self.matrix[0])
        other["datei"] = "nested/same.txt"
        self.matrix.append(other)
        self.path.write_text(json.dumps(self.matrix), encoding="utf-8")
        nested = copy.deepcopy(self.backend.rows[0])
        nested["SYNOMDSharePath"] = "/reference/nested/same.txt"
        self.backend.rows.append(nested)
        report = self.run_reference(fields=("SYNOMDTitle",))
        ref = report["reference_package"]
        self.assertEqual(ref["matrix_files"], 3)
        self.assertEqual(ref["identified_files"], 3)
        self.assertEqual(len({r["file"] for r in ref["files"]}), 3)
        self.assertFalse(any(r["checksum_verified_on_nas"] for r in ref["files"]))
        self.assertEqual(ref["metadata_availability"]["SYNOMDTitle"], 3)
        encoded = json.dumps(report)
        for private in [
            "/reference",
            "/foreign",
            "same.txt",
            "Alpha title",
            "synthetic",
            "private-sid",
        ]:
            self.assertNotIn(private, encoded)

    def test_all_40_original_combinations_have_separate_effect_identity_and_native_count_proof(
        self,
    ):
        report = self.run_reference(originals_only=True)
        rows = [r for r in report["filter_validation"]["rows"] if r["selected"]]
        self.assertEqual(len(rows), 40)
        self.assertEqual(len(report["filter_validation"]["rows"]), 132)
        self.assertTrue(
            all(row["status"] == CONFIRMED for row in rows),
            [
                (
                    r["field"],
                    r["operator"],
                    r["status"],
                    r["reason"],
                    r["positive"],
                    r["negative"],
                )
                for r in rows
                if r["status"] != CONFIRMED
            ],
        )
        for row in rows:
            self.assertEqual(row["operator_family"], "original_synology")
            self.assertIn("syntax_proof", row)
            self.assertIn("effect_proof", row)
            self.assertIn("result_proof", row)
            negative = row["negative"]
            self.assertTrue(negative["response_complete"])
            self.assertTrue(negative["count_evidence"]["observed_end"])
            self.assertIsNotNone(negative["count_evidence"]["indicate"])
        self.assertTrue(
            any(
                r["positive"]["count_evidence"]["search_totals"][0]
                != r["positive"]["count_evidence"]["indicate"]["file"]
                for r in rows
            )
        )

    def test_missing_index_metadata_is_not_an_encoder_failure(self):
        self.backend.omit = {"SYNOMDTitle"}
        report = self.run_reference(fields=("SYNOMDTitle",))
        self.assertEqual(
            report["reference_package"]["metadata_availability"]["SYNOMDTitle"], 0
        )
        self.assertTrue(
            all(
                r["status"] == UNKNOWN
                for r in report["filter_validation"]["rows"]
                if r["selected"]
            )
        )
        self.assertEqual(report["filter_validation"]["correction_candidates"], [])

    def test_ignored_filters_produce_real_counterexamples_without_syntax_confusion(
        self,
    ):
        self.backend.ignored = True
        report = self.run_reference(fields=("SYNOMDTitle",))
        candidates = report["filter_validation"]["correction_candidates"]
        self.assertTrue(candidates)
        self.assertTrue(all(c["negative"]["passed"] is False for c in candidates))
        self.assertEqual(
            {
                r["operator_family"]
                for r in report["filter_validation"]["rows"]
                if r["selected"]
            },
            {"original_synology", "application_extension"},
        )

    def test_reuse_requires_versions_context_and_fresh_unchanged_index_data(self):
        first = self.run_reference(fields=("SYNOMDFSSize",))
        second = self.run_reference(fields=("SYNOMDFSSize",), history=(first,))
        self.assertTrue(
            any(
                r.get("reused_from") == first["id"]
                for r in second["filter_validation"]["rows"]
            )
        )
        self.assertLess(second["request_count"], first["request_count"])
        self.backend.rows[0]["SYNOMDFSSize"] = 101
        changed = self.run_reference(fields=("SYNOMDFSSize",), history=(first,))
        self.assertFalse(
            any(r.get("reused_from") for r in changed["filter_validation"]["rows"])
        )
        wrong = copy.deepcopy(first)
        wrong["reference_package"]["context_fingerprint"] = "different"
        self.assertFalse(
            any(
                r.get("reused_from")
                for r in self.run_reference(fields=("SYNOMDFSSize",), history=(wrong,))[
                    "filter_validation"
                ]["rows"]
            )
        )

    def test_budget_exhaustion_returns_a_sanitized_persistable_partial_report(self):
        report = self.run_reference(budget=5)
        self.assertEqual(report["filter_validation"]["stop_reason"], "request_budget")
        self.assertEqual(report["filter_validation"]["request_count"], 5)
        self.assertIn("reference_package", report)
        self.assertEqual(len(report["filter_validation"]["rows"]), 132)
        store = DiagnosticStore(Path(self.folder.name) / "diagnostics.sqlite")
        store.save(report)
        self.assertEqual(store.history()[0]["id"], report["id"])
        self.assertEqual(store.privacy_key(), DiagnosticStore(store.path).privacy_key())
        export(report, Path(self.folder.name) / "report.json")

    def test_repeated_native_count_1600_pauses_and_keeps_partial_results(self):
        original = self.backend.post

        def failing(values):
            if values["api"] == INDICATE_API:
                self.backend.requests.append(copy.deepcopy(values))
                return dict(success=False, error=dict(code=1600))
            return original(values)

        self.backend.post = failing
        report = self.run_reference(fields=("SYNOMDTitle",))
        self.assertEqual(
            report["filter_validation"]["stop_reason"],
            "paused_repeated_transient_errors",
        )
        self.assertEqual(
            sum(v["api"] == INDICATE_API for v in self.backend.requests), 2
        )

    def test_csv_matrix_and_numeric_exif_expectations(self):
        import csv
        from document_search.api_diagnostics.reference_package import expected_matches

        target = self.path.with_suffix(".csv")
        with target.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=self.matrix[0], delimiter=";")
            writer.writeheader()
            writer.writerows(self.matrix)
        package = ReferencePackage.load(target, "/reference")
        self.assertEqual(len(package.rows), 2)
        self.assertTrue(expected_matches("SYNOMDAperture", "f/2.8", Decimal("2.8")))
        self.assertTrue(
            expected_matches(
                "SYNOMDExposureTimeString", "1/125 sec.", ('"1/125 sec."',)
            )
        )

    def test_path_traversal_unknown_schema_and_bad_hash_are_rejected(self):
        for mutation in [
            dict(datei="../other.txt"),
            dict(datei="/private.txt"),
            dict(sha256="bad"),
        ]:
            rows = copy.deepcopy(self.matrix)
            rows[0].update(mutation)
            self.path.write_text(json.dumps(rows), encoding='utf-8')
            with self.subTest(mutation=mutation), self.assertRaises(ConfigurationError):
                ReferencePackage.load(self.path, "/reference")
