"""Independent simulated DSM responses exercise evidence and safety, not just HTTP success."""

import copy
import csv
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from document_search.api.client import DsmClient, Session
from document_search.api_diagnostics.filter_validation import (
    TEST_MATRIX,
    CONFIRMED,
    CONFLICT,
    UNKNOWN,
    FilterValidator,
    pair,
    metadata,
)
from document_search.api_diagnostics.native import NativeRequest
from document_search.api_diagnostics.runner import DiagnosticRunner
from document_search.api_diagnostics.store import DiagnosticStore, export
from document_search.config.settings import Config
from document_search.errors import TransportError
from document_search.search.criteria import FIELDS, operators_for
from document_search.search.service import DocumentService
from tests.fakes import MemoryStore
from tests.test_api_diagnostics import Backend


class FilterBackend(Backend):
    def __init__(self):
        super().__init__()
        self.forced_total = None
        self.missing_returned_metadata = False
        self.transient = None
        self.partial = False
        self.filtered_requests = 0
        self.cancel_event = None

    def post(self, values):
        filtered = False
        if values["api"].endswith(".Search"):
            clauses = json.loads(values["criteria_list"])
            filtered = len(clauses) > 1
            if filtered:
                self.filtered_requests += 1
                if self.transient:
                    self.requests.append(copy.deepcopy(values))
                    if self.transient == "timeout":
                        raise TransportError("private network detail", retryable=True)
                    return {"success": False, "error": {"code": self.transient}}
        response = super().post(values)
        if values["api"].endswith(".Search"):
            data = response["data"]
            data["total"] = (
                len(data["hits"]) if self.forced_total is None else self.forced_total
            )
            if filtered and self.missing_returned_metadata:
                for row in data["hits"]:
                    row.pop(json.loads(values["criteria_list"])[-1]["field"], None)
            if filtered and self.partial:
                data["has_error"] = True
            if filtered and self.cancel_event:
                self.cancel_event.set()
        return response


def make_service(backend):
    service = DocumentService(
        Config(dsm_url="https://nas.example.invalid", username="private-user"),
        store=MemoryStore(),
        client_factory=lambda session: DsmClient(backend, session=session),
    )
    service.vault().save_session(Session("private-sid", 1))
    return service


class FilterValidationTests(unittest.TestCase):
    def setUp(self):
        self.backend = FilterBackend()
        self.service = make_service(self.backend)
        self.cancelled = threading.Event()

    def runner(self, **kwargs):
        return DiagnosticRunner(
            self.service, self.cancelled, keyword="private-query", seconds=600, **kwargs
        )

    def selected(self, report):
        return [r for r in report["filter_validation"]["rows"] if r["selected"]]

    def test_all_28_fields_and_implemented_operators_have_paired_live_evidence(self):
        runner = self.runner(request_budget=300)
        report = runner.validate_filters()
        rows = self.selected(report)
        self.assertEqual(set(TEST_MATRIX), set(FIELDS))
        self.assertEqual(
            {(r["field"], r["operator"]) for r in rows},
            {(f, op) for f in FIELDS for op in operators_for(f) if op not in {"is_not", "not_between"}},
        )
        # This legacy fixture intentionally lacks supported photographic choices.
        rows = [r for r in rows if not r["operator"].startswith("synology")]
        self.assertTrue(rows)
        self.assertTrue(
            all(r["status"] == CONFIRMED for r in rows),
            [
                (r["field"], r["operator"], r["positive"], r["negative"])
                for r in rows
                if r["status"] != CONFIRMED
            ],
        )
        self.assertTrue(all(r["positive"]["anchor_returned"] for r in rows))
        self.assertTrue(all(not r["negative"]["anchor_returned"] for r in rows))
        self.assertTrue(all(r["native_syntax"] == "Nicht bestätigt" for r in rows))
        self.assertLessEqual(len(self.backend.requests), 300)
        signatures = []
        for request in self.backend.requests:
            self.assertIn(request["method"], ("query", "search", "getinfo", "list"))
            if request["api"].endswith(".Search"):
                signatures.append(
                    (
                        request["keyword"],
                        request["criteria_list"],
                        request["from"],
                        request["size"],
                    )
                )
        self.assertEqual(len(signatures), len(set(signatures)))
        self.assertGreater(
            sum((r["positive"] or {}).get("cached", False) for r in rows), 0
        )

    def test_default_100_request_budget_covers_each_field_before_later_operators(self):
        report = self.runner(request_budget=100).validate_filters()
        rows = self.selected(report)
        self.assertLessEqual(report["request_count"], 100)
        self.assertEqual({r["field"] for r in rows if r["attempted"]}, set(FIELDS))
        self.assertEqual(report["filter_validation"]["stop_reason"], "request_budget")
        self.assertTrue(any(r["reason"] == "request_budget" for r in rows))

    def test_successful_ignored_filters_are_counterexamples_and_codex_candidates(self):
        self.backend.ignored = True
        report = self.runner().validate_filters(fields=("SYNOMDTitle",))
        rows = self.selected(report)
        self.assertTrue(all(r["status"] == CONFLICT for r in rows))
        self.assertTrue(all(r["negative"]["passed"] is False for r in rows))
        self.assertEqual(len(report["filter_validation"]["correction_candidates"]), 4)

    def test_missing_metadata_is_never_used_as_negative_or_counterexample(self):
        self.backend.row.pop("SYNOMDTitle")
        report = self.runner().validate_filters(fields=("SYNOMDTitle",))
        self.assertEqual(self.backend.filtered_requests, 0)
        self.assertTrue(
            all(
                r["reason"] == "no_suitable_known_metadata"
                for r in self.selected(report)
            )
        )
        self.backend = FilterBackend()
        self.service = make_service(self.backend)
        self.backend.ignored = True
        self.backend.missing_returned_metadata = True
        report = self.runner().validate_filters(fields=("SYNOMDTitle",))
        self.assertTrue(all(r["status"] == UNKNOWN for r in self.selected(report)))
        self.assertFalse(report["filter_validation"]["correction_candidates"])

    def test_overreported_total_and_partial_negatives_never_prove_exclusion(self):
        for mode in ("total", "partial"):
            with self.subTest(mode=mode):
                self.backend = FilterBackend()
                self.service = make_service(self.backend)
                if mode == "total":
                    self.backend.forced_total = 5267
                else:
                    self.backend.partial = True
                report = self.runner().validate_filters(fields=("SYNOMDExtension",))
                row = self.selected(report)[0]
                self.assertEqual(row["status"], UNKNOWN)
                self.assertIsNone(row["negative"]["passed"])
                if mode == "total":
                    self.assertEqual(row["negative"]["total"], 5267)

    def test_repeated_1600_or_timeouts_pause_without_login_or_endless_retry(self):
        for failure in (1600, "timeout"):
            with self.subTest(failure=failure):
                self.backend = FilterBackend()
                self.backend.transient = failure
                self.service = make_service(self.backend)
                report = self.runner().validate_filters()
                self.assertEqual(self.backend.filtered_requests, 2)
                self.assertEqual(
                    report["filter_validation"]["stop_reason"],
                    "paused_repeated_transient_errors",
                )
                self.assertTrue(report["filter_validation"]["paused"])
                self.assertFalse(
                    any(r["api"] == "SYNO.API.Auth" for r in self.backend.requests)
                )

    def test_cancellation_time_limit_and_missing_sid_return_partial_reports(self):
        self.backend.cancel_event = self.cancelled
        report = self.runner().validate_filters()
        self.assertTrue(report["cancelled"])
        self.assertEqual(self.backend.filtered_requests, 1)
        self.assertEqual(
            len(report["filter_validation"]["rows"]),
            sum(map(len, TEST_MATRIX.values())),
        )
        self.cancelled.clear()
        runner = self.runner()
        runner.wire.deadline = 0
        result = runner.validate_filters()
        self.assertEqual(result["filter_validation"]["stop_reason"], "time_budget")
        self.assertEqual(result["request_count"], 0)
        self.service.vault().invalidate_session()
        result = self.runner().validate_filters()
        self.assertEqual(
            result["filter_validation"]["stop_reason"], "no_existing_session"
        )
        self.assertEqual(result["request_count"], 0)

    def test_session_expiry_pauses_without_reauthentication(self):
        self.backend.transient = 119
        report = self.runner().validate_filters()
        self.assertEqual(self.backend.filtered_requests, 1)
        self.assertEqual(report["filter_validation"]["stop_reason"], "session_expired")
        self.assertFalse(
            any(r["api"] == "SYNO.API.Auth" for r in self.backend.requests)
        )

    def test_group_deselection_is_retained_in_complete_matrix(self):
        report = self.runner().validate_filters(fields=("SYNOMDExtension",))
        rows = report["filter_validation"]["rows"]
        self.assertEqual({r["field"] for r in rows}, set(FIELDS))
        self.assertEqual(
            len(self.selected(report)), len(TEST_MATRIX["SYNOMDExtension"])
        )
        self.assertTrue(
            all(r["reason"] == "group_deselected" for r in rows if not r["selected"])
        )

    def test_native_syntax_requires_both_expressions_provenance_and_matching_versions(
        self,
    ):
        field = "SYNOMDFSSize"
        clauses = pair(field, "exact", metadata(self.backend.row, field))
        versions = dict(dsm_version="7.3.12345", package_version="1.5.1-1234")
        references = tuple(
            NativeRequest(
                dict(version=1, criteria_list=[c]),
                versions,
                "synthetic-reference-" + str(i),
            )
            for i, c in enumerate(clauses)
        )
        for source, refs, expected in (
            (False, references, False),
            (True, references[:1], False),
            (True, references, True),
        ):
            with self.subTest(source=source, count=len(refs)):
                report = self.runner().validate_filters(
                    fields=(field,),
                    native_references=refs,
                    native_source_confirmed=source,
                )
                row = next(r for r in self.selected(report) if r["operator"] == "exact")
                self.assertEqual(row["status"], CONFIRMED)
                self.assertEqual(row["native_syntax"] == CONFIRMED, expected)
        wrong = tuple(
            NativeRequest(
                ref.params, dict(versions, dsm_version="90080"), ref.fingerprint
            )
            for ref in references
        )
        result = self.runner().validate_filters(
            fields=(field,), native_references=wrong, native_source_confirmed=True
        )
        self.assertTrue(
            all(r["native_syntax"] != "Bestätigt" for r in self.selected(result))
        )

    def test_json_csv_and_database_keep_evidence_without_private_values(self):
        self.backend.leak = True
        report = self.runner().validate_filters(fields=("SYNOMDTitle", "SYNOMDFSSize"))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = DiagnosticStore(root / "runs.sqlite")
            store.save(report)
            export(report, root / "report.json")
            export(report, root / "report.csv", "csv")
            text = (
                (root / "report.json").read_text(encoding="utf-8")
                + (root / "report.csv").read_text("utf-8-sig")
                + json.dumps(store.history())
            )
            for secret in (
                "private-query",
                "private-user",
                "private-person",
                "private-author",
                "private-sid",
                "device-private",
                "password-private",
                "654321",
                "cookie-private",
            ):
                self.assertNotIn(secret, text)
            rows = list(
                csv.DictReader(
                    io.StringIO((root / "report.csv").read_text(encoding="utf-8-sig"))
                )
            )
            self.assertEqual(len(rows), sum(map(len, TEST_MATRIX.values())))
            self.assertIn("criteria", rows[0])
            self.assertIn("native_syntax", rows[0])

    def test_exported_filter_evidence_survives_local_history_reprojection(self):
        from document_search.api_diagnostics.reports import public_report
        report = self.runner().validate_filters(fields=("SYNOMDExtension",))
        selected = self.selected(report)[0]
        selected["negative"]["passed"] = None
        selected["negative"]["reason"] = "negative_page_not_proven_complete"
        selected["negative"]["response_complete"] = False
        selected["negative"]["count_evidence"] = dict(
            pages=1, unique_hits=39, native_count_agrees=True,
            observed_end=False, complete=False,
        )
        selected["status"] = UNKNOWN
        with tempfile.TemporaryDirectory() as directory:
            store = DiagnosticStore(Path(directory) / "runs.sqlite")
            store.save(report)
            read_back = store.history()[0]
            projected = public_report(read_back)
            row = next(r for r in projected["results"] if r.get("field") == "SYNOMDExtension")
            self.assertEqual(row["reason"], "paired_metadata_identity_evidence")
            self.assertIsNone(row["negative"])
            self.assertEqual(row["evidence"]["negative"]["reason"], "negative_page_not_proven_complete")
            self.assertEqual(row["evidence"]["negative"]["unique_hits"], 39)
            self.assertFalse(row["evidence"]["negative"]["observed_end"])
            self.assertTrue(row["evidence"]["negative"]["native_count_agrees"])
            self.assertIsNone(projected["stop_reason"])

    def test_public_report_keeps_real_baseline_timeout(self):
        from document_search.api_diagnostics.reports import public_report
        report = self.runner().validate_filters(fields=())
        report["filter_validation"]["stop_reason"] = "baseline_timeout"
        self.assertEqual(public_report(report)["stop_reason"], "baseline_timeout")

    def test_short_technically_inconsistent_page_probes_real_end_once(self):
        from tests.test_api_diagnostics import CATALOG
        from document_search.api.client import INDICATE_API
        class CountedBackend(FilterBackend):
            def post(self, values):
                if values["api"] == INDICATE_API:
                    self.requests.append(dict(values))
                    return {"success": True, "data": dict(file=1, document=1, audio=0, image=0, video=0)}
                return super().post(values)
        self.backend = CountedBackend()
        self.backend.forced_total = 2
        self.service = make_service(self.backend)
        with patch.dict(CATALOG, {INDICATE_API: dict(path="entry.cgi", minVersion=1, maxVersion=1, requestFormat="JSON")}):
            report = self.runner().validate_filters(
                fields=("SYNOMDExtension",),
                combinations=(("SYNOMDExtension", "exact"),),
            )
        reads = [r for r in self.backend.requests
                 if r["api"].endswith(".Search") and json.loads(r["from"]) == 1]
        self.assertTrue(reads, "A short page with Search.total mismatch must probe its real end")
        row = self.selected(report)[0]
        self.assertTrue(row["positive"]["passed"])
        self.assertFalse(row["positive"]["response_complete"])
        self.assertFalse(row["positive"]["count_evidence"]["observed_end"])
        # Baseline may probe ambiguity; a stable positive witness needs no end.

    def test_date_units_numeric_precision_and_zero_boundary_do_not_guess_metadata(self):
        from decimal import Decimal

        field = "SYNOMDFSSize"
        positive, negative = pair(field, "atmost", Decimal("0.5"))
        self.assertEqual(negative["value"], "[* TO 0.25]")
        self.assertEqual(positive["value"], "[* TO 0.5]")
        with self.assertRaises(ValueError):
            pair(field, "atmost", Decimal(0))
        with self.assertRaises(ValueError):
            metadata({"SYNOMDFSCreationDate": 1700000000000}, "SYNOMDFSCreationDate")
        with self.assertRaises(ValueError):
            metadata({"SYNOMDOwnerUserID": "Private Name"}, "SYNOMDOwnerUserID")
        day = {"SYNOMDFSCreationDate": 1700000000}
        pos, neg = pair(
            "SYNOMDFSCreationDate", "exact", metadata(day, "SYNOMDFSCreationDate")
        )
        low, high = pos["value"].strip("[]").split(" TO ")
        self.assertLessEqual(Decimal(low), 1700000000)
        self.assertGreaterEqual(Decimal(high), 1700000000)
        self.assertNotEqual(pos, neg)

    def test_changed_anchor_metadata_does_not_become_a_success(self):
        class ChangingBackend(FilterBackend):
            def post(self, values):
                response = super().post(values)
                if (
                    values["api"].endswith(".Search")
                    and len(json.loads(values["criteria_list"])) > 1
                ):
                    for row in response["data"]["hits"]:
                        row["SYNOMDTitle"] += " changed"
                return response

        self.backend = ChangingBackend()
        self.service = make_service(self.backend)
        report = self.runner().validate_filters(fields=("SYNOMDTitle",))
        self.assertTrue(all(row["status"] == UNKNOWN for row in self.selected(report)))
        self.assertTrue(
            all(
                not row["positive"]["anchor_unchanged"] for row in self.selected(report)
            )
        )

    def test_empty_group_selection_performs_no_requests(self):
        result = self.runner().validate_filters(fields=())
        self.assertEqual(result["request_count"], 0)
        self.assertEqual(
            result["filter_validation"]["stop_reason"], "no_selected_fields"
        )

    def test_timeout_is_clamped_to_remaining_budget_and_restored(self):
        self.backend.timeout = 8
        observed = []
        original = self.backend.post
        # Binary-exact virtual time crosses 256 seconds without depending on
        # runner uptime. With e.g. 255.999, (now + .5) - now is slightly > .5.
        clock = [255.75]

        def call(values):
            observed.append(self.backend.timeout)
            clock[0] += 1 / 64
            return original(values)

        self.backend.post = call
        with patch("time.monotonic", side_effect=lambda: clock[0]):
            runner = self.runner()
            runner.wire.deadline = clock[0] + 0.5
            result = runner.validate_filters(fields=("SYNOMDExtension",))
        self.assertTrue(observed)
        self.assertTrue(all(0 < value <= 0.5 for value in observed))
        self.assertEqual(observed, [0.5 - index / 64 for index in range(len(observed))])
        self.assertEqual(self.backend.timeout, 8)
        self.assertEqual(self.selected(result)[0]["status"], CONFIRMED)

    def test_cached_evidence_excludes_names_content_and_unneeded_metadata(self):
        runner = self.runner()
        validation = FilterValidator(runner, fields=("SYNOMDExtension",))
        validation.run()
        for _key, (page, rows, _index) in validation.cache.items():
            self.assertFalse(page.hits)
            for row in rows:
                self.assertNotIn("SYNOMDFSName", row)
                self.assertNotIn("highlight", row)
                self.assertNotIn("SYNOMDTextContent", row)
                self.assertNotIn("private", row["SYNOMDSharePath"])

    def test_text_phrase_with_quotes_and_umlauts_uses_real_literal_boundaries(self):
        from document_search.api_diagnostics.filter_validation import matches

        value = ('"Büro & Urlaub"',)
        positive, negative = pair("SYNOMDTitle", "exact", value)
        self.assertTrue(matches(positive, value, "text"))
        self.assertFalse(matches(negative, value, "text"))

    def test_identical_rejected_queries_are_not_retried_for_another_operator(self):
        self.backend.transient = 120
        report = self.runner(request_budget=300).validate_filters(
            fields=("SYNOMDFSSize",)
        )
        requests = [r for r in self.backend.requests if r["api"].endswith(".Search")]
        expressions = [r["criteria_list"] for r in requests]
        self.assertEqual(len(expressions), len(set(expressions)))
        self.assertTrue(all(r["status"] == UNKNOWN for r in self.selected(report)))
        self.assertTrue(
            any((r["positive"] or {}).get("cached") for r in self.selected(report))
        )


class OrGroupBackend(FilterBackend):
    """Several files; plain clauses are AND-ed, a compound is an OR of its items."""

    def __init__(self, *, or_as_and=False):
        super().__init__()
        self.or_as_and = or_as_and
        base = self.row
        self.rows = []
        for index, (title, author, ext, size, day) in enumerate(
            (
                ("alpha", "nord", "pdf", 1000, 1700000000),
                ("beta", "sued", "docx", 5000, 1710000000),
                ("gamma", "west", "txt", 9000, 1720000000),
            )
        ):
            row = copy.deepcopy(base)
            row["SYNOMDSharePath"] = f"/home/private/file{index}.{ext}"
            row["SYNOMDPath"] = row["SYNOMDSharePath"]
            for field, (label, kind) in FIELDS.items():
                if kind == "text":
                    row[field] = title if field != "SYNOMDAuthors" else author
            row["SYNOMDExtension"] = ext
            row["SYNOMDFSSize"] = size
            row["SYNOMDContentModificationDate"] = day
            row["SYNOMDFSCreationDate"] = day
            self.rows.append(row)

    def matches(self, row, clause):
        import re

        if "compound" in clause:
            results = [self.matches(row, item) for item in clause["compound"]]
            return all(results) if self.or_as_and else any(results)
        if clause["field"] == "SYNOMDIsDir":
            return True
        raw = str(row.get(clause["field"], ""))
        want = re.sub(r"\\(.)", r"\1", clause["value"])
        if want.startswith("["):
            low, high = want.strip("[]").split(" TO ")
            return (low == "*" or float(raw) >= float(low)) and (
                high == "*" or float(raw) <= float(high)
            )
        if want.startswith("!") or want.startswith("* && !"):
            return want.split("!", 1)[1].strip('"').casefold() not in raw.casefold()
        if " OR " in want:
            return raw.casefold() in want.casefold().split(" or ")
        return want.strip('"').casefold() in raw.casefold()

    def post(self, values):
        if not values["api"].endswith(".Search"):
            return super().post(values)
        self.requests.append(dict(values))
        clauses = json.loads(values["criteria_list"])
        offset = json.loads(values["from"])
        rows = [
            copy.deepcopy(row)
            for row in self.rows
            if all(self.matches(row, clause) for clause in clauses)
        ]
        total = len(rows)
        rows = rows if offset == 0 else []
        return {
            "success": True,
            "data": {"hits": rows, "total": total, "has_error": False, "unavail": []},
        }


class OpenCombinationAndOrGroupTests(unittest.TestCase):
    def run_validation(self, backend, **kwargs):
        service = make_service(backend)
        runner = DiagnosticRunner(
            service,
            threading.Event(),
            keyword="private-query",
            seconds=600,
            request_budget=300,
        )
        return runner.validate_filters(**kwargs)

    def test_only_listed_combinations_are_selected(self):
        from document_search.search.operator_status import open_combinations

        listed = open_combinations()
        report = self.run_validation(FilterBackend(), combinations=listed)
        rows = report["filter_validation"]["rows"]
        selected = {(r["field"], r["operator"]) for r in rows if r["selected"]}
        self.assertEqual(selected, set(listed))
        self.assertEqual(len(rows), sum(map(len, TEST_MATRIX.values())))
        self.assertTrue(
            all(r["reason"] == "not_in_open_list" for r in rows if not r["selected"])
        )
        self.assertTrue(report["filter_validation"]["only_listed_combinations"])

    def test_unknown_combination_is_rejected(self):
        from document_search.errors import ConfigurationError

        with self.assertRaises(ConfigurationError):
            self.run_validation(
                FilterBackend(), combinations=[("SYNOMDExtension", "range")]
            )

    def test_or_group_returns_both_anchors_and_and_variant_neither(self):
        backend = OrGroupBackend()
        report = self.run_validation(
            backend, combinations=[("SYNOMDExtension", "exact")], or_groups=True
        )
        rows = {r["type"]: r for r in report["or_group_validation"]}
        self.assertEqual(set(rows), {"text_text", "date_text", "size_extension"})
        for row in rows.values():
            self.assertEqual(row["status"], CONFIRMED, row)
            self.assertEqual(row["or"]["anchors_returned"], 2)
            self.assertEqual(row["and"]["anchors_returned"], 0)
        compounds = [
            json.loads(r["criteria_list"])
            for r in backend.requests
            if r["api"].endswith(".Search") and "compound" in r["criteria_list"]
        ]
        self.assertTrue(compounds)
        self.assertTrue(all(len(c[-1]["compound"]) == 2 for c in compounds))
        exported = json.dumps(report["or_group_validation"])
        for private in ("alpha", "beta", "nord", "sued", "/home/private"):
            self.assertNotIn(private, exported)

    def test_compound_read_as_and_is_reported_as_contradiction(self):
        report = self.run_validation(
            OrGroupBackend(or_as_and=True),
            combinations=[("SYNOMDExtension", "exact")],
            or_groups=True,
        )
        statuses = {r["status"] for r in report["or_group_validation"]}
        self.assertEqual(statuses, {CONFLICT})

    def test_or_group_without_discriminating_anchors_stays_open(self):
        backend = OrGroupBackend()
        backend.rows = backend.rows[:1]
        report = self.run_validation(
            backend, combinations=[("SYNOMDExtension", "exact")], or_groups=True
        )
        self.assertTrue(
            all(
                r["status"] == UNKNOWN and r["reason"] == "no_discriminating_anchor_pair"
                for r in report["or_group_validation"]
            )
        )


class LuceneNegationBackend(OrGroupBackend):
    """A field clause with only a negation matches nothing, as in Lucene."""

    def matches(self, row, clause):
        import re

        value = clause.get("value", "") if "compound" not in clause else ""
        variant = re.fullmatch(r"\* && !(.+)|\(\* !(.+)\)|\+\* -(.+)", value)
        if variant:
            word = re.sub(r"\\(.)", r"\1", next(g for g in variant.groups() if g))
            return word.strip('"').casefold() not in str(row.get(clause["field"], "")).casefold()
        if value.startswith("!"):
            return False
        return super().matches(row, clause)


class ProbeVersion120Tests(OpenCombinationAndOrGroupTests):
    def test_not_is_sent_with_a_positive_part_and_works_like_live(self):
        backend = LuceneNegationBackend()
        report = self.run_validation(backend, combinations=[("SYNOMDTitle", "not")])
        row = next(r for r in report["filter_validation"]["rows"] if r["selected"])
        self.assertEqual(row["status"], CONFIRMED)
        sent = [
            c["value"]
            for r in backend.requests
            if r["api"].endswith(".Search")
            for c in json.loads(r["criteria_list"])
            if c.get("field") == "SYNOMDTitle"
        ]
        self.assertTrue(sent and all(v.startswith("* && !") for v in sent))

    def test_exclusion_may_return_files_without_the_field(self):
        backend = LuceneNegationBackend()
        backend.rows[2].pop("SYNOMDTitle")  # a file without any title
        report = self.run_validation(backend, combinations=[("SYNOMDTitle", "not")])
        row = next(r for r in report["filter_validation"]["rows"] if r["selected"])
        self.assertEqual(row["status"], CONFIRMED, row["positive"])
        self.assertGreaterEqual(row["positive"]["absent_values"], 1)

    def test_complete_answer_without_matching_anchor_is_a_counterexample(self):
        class NoNegation(LuceneNegationBackend):
            def matches(self, row, clause):
                if "!" in clause.get("value", ""):
                    return False  # the NAS returning nothing for any exclusion
                return super().matches(row, clause)

        report = self.run_validation(NoNegation(), combinations=[("SYNOMDTitle", "not")])
        row = next(r for r in report["filter_validation"]["rows"] if r["selected"])
        self.assertEqual(row["status"], CONFLICT)
        self.assertEqual(row["positive"]["reason"], "matching_anchor_missing_complete_response")

    def test_not_variants_show_which_encoding_finds_matching_files(self):
        service = make_service(LuceneNegationBackend())
        runner = DiagnosticRunner(
            service, threading.Event(), keyword="private-query", seconds=600,
            request_budget=300,
        )
        report = FilterValidator(
            runner,
            combinations=[("SYNOMDExtension", "exact")],
            or_groups=True,
            pagination_pages=2,
        ).run()
        rows = {r["variant"]: r for r in report["not_variants"]}
        self.assertEqual(rows["bang"]["status"], CONFLICT)
        for name in ("wildcard_and_not", "wildcard_space_not", "required_wildcard_minus"):
            self.assertEqual(rows[name]["status"], CONFIRMED, rows[name])
        self.assertNotIn("alpha", json.dumps(report["not_variants"]))

    def test_or_group_reports_single_condition_controls(self):
        report = self.run_validation(
            OrGroupBackend(), combinations=[("SYNOMDExtension", "exact")], or_groups=True
        )
        row = next(r for r in report["or_group_validation"] if r["type"] == "text_text")
        self.assertTrue(row["a_alone"]["own_anchor_returned"])
        self.assertTrue(row["b_alone"]["own_anchor_returned"])
        self.assertTrue(row["or"]["a_returned"] and row["or"]["b_returned"])

    def test_contains_uses_whole_index_tokens(self):
        value = ("SYNOCAM_Alpha",)
        clause = pair("SYNOMDAcquisitionMake", "contains", value)[0]
        self.assertEqual(clause["value"], "SYNOCAM_Alpha")


class PhotoBackend(OrGroupBackend):
    """Aperture and exposure stored as text; ranges compare as text or number."""

    def __init__(self, *, order="text"):
        super().__init__()
        self.order = order
        for row, aperture, exposure in zip(
            self.rows,
            ("f/2.8", "f/5.6", "f/11.0"),
            ("1/125 sec.", "1/30 sec.", "1/1000 sec."),
        ):
            row["SYNOMDAperture"] = aperture
            row["SYNOMDExposureTimeString"] = exposure

    @staticmethod
    def number(text):
        from fractions import Fraction

        text = text.strip().strip('"').strip().removesuffix("sec.").strip()
        return Fraction(text.removeprefix("f/"))

    def matches(self, row, clause):
        import re

        field = clause.get("field")
        if "compound" in clause or field not in (
            "SYNOMDAperture",
            "SYNOMDExposureTimeString",
        ):
            return super().matches(row, clause)
        raw = str(row.get(field, ""))
        value = clause["value"]
        if value.startswith("["):
            low, high = value[1:-1].split(" TO ")
            if self.order == "number":
                try:
                    key, lo, hi = (
                        self.number(raw),
                        None if low == "*" else self.number(low),
                        None if high == "*" else self.number(high),
                    )
                except (ValueError, ZeroDivisionError):
                    return False
            else:
                key = raw.casefold()
                lo = None if low == "*" else low.strip('"').casefold()
                hi = None if high == "*" else high.strip('"').casefold()
            return (lo is None or key >= lo) and (hi is None or key <= hi)
        if re.search(r"(?<!\\)/", value):
            return False  # an unescaped "/" starts a regular expression
        wildcard = "*" in value
        word = re.sub(r"\\(.)", r"\1", value).replace("*", "").strip('"')
        if wildcard or value.startswith('"'):
            return word.casefold() in raw.casefold()
        return word.casefold() in raw.casefold().split()


class PhotoProbeTests(OpenCombinationAndOrGroupTests):
    OPEN = [
        ("SYNOMDAperture", op)
        for op in ("exact", "range", "atleast", "atmost", "synology_less", "synology_greater")
    ] + [
        ("SYNOMDExposureTimeString", op)
        for op in ("contains", "synology_less", "synology_greater")
    ]

    def rows(self, report):
        return {
            (r["field"], r["operator"]): r
            for r in report["filter_validation"]["rows"]
            if r["selected"]
        }

    def test_text_order_is_proven_and_aperture_numbers_find_nothing(self):
        report = self.run_validation(PhotoBackend(order="text"), combinations=self.OPEN)
        order = {(r["field"], r["operator"]): r for r in report["photo_probes"]["order"]}
        self.assertEqual(len(order), 4)
        for row in order.values():
            self.assertEqual(row["status"], CONFLICT, row)
            self.assertEqual(row["reason"], "photo_order_text")
            self.assertTrue(row["bounds"])
        rows = self.rows(report)
        for op in ("exact", "range", "atleast", "atmost"):
            row = rows[("SYNOMDAperture", op)]
            self.assertNotEqual(row["reason"], "no_suitable_known_metadata")
            self.assertNotEqual(row["status"], CONFIRMED, row)

    def test_numeric_order_confirms_both_directions_and_own_operators(self):
        report = self.run_validation(PhotoBackend(order="number"), combinations=self.OPEN)
        for row in report["photo_probes"]["order"]:
            self.assertEqual(row["status"], CONFIRMED, row)
            self.assertEqual(row["reason"], "photo_order_numeric")
        rows = self.rows(report)
        for op in ("exact", "range", "atleast", "atmost"):
            self.assertEqual(rows[("SYNOMDAperture", op)]["status"], CONFIRMED, op)

    def test_exposure_contains_variants_find_the_working_encoding(self):
        report = self.run_validation(PhotoBackend(), combinations=self.OPEN)
        variants = {r["variant"]: r for r in report["photo_probes"]["exposure_contains"]}
        self.assertEqual(variants["token"]["status"], CONFLICT)
        self.assertEqual(variants["fraction_raw"]["status"], CONFLICT)
        self.assertEqual(variants["fraction_escaped"]["status"], CONFIRMED)
        self.assertEqual(variants["fraction_prefix"]["status"], CONFIRMED)
        self.assertTrue(variants["fraction_escaped"]["anchor_has_fraction"])

    def test_probes_run_only_for_selected_photo_combinations(self):
        report = self.run_validation(
            PhotoBackend(), combinations=[("SYNOMDExtension", "exact")]
        )
        self.assertNotIn("photo_probes", report)

    def test_probe_report_holds_no_paths_or_file_values(self):
        from document_search.search.synology_data import CHOICES

        report = self.run_validation(PhotoBackend(), combinations=self.OPEN)
        exported = json.dumps(report["photo_probes"])
        for private in ("/home/private", "alpha", "1/125 sec."):
            self.assertNotIn(private, exported)
        # Bounds are only public Synology choice values, never file values.
        for row in report["photo_probes"]["order"]:
            for bound in row["bounds"]:
                self.assertIn(bound["bound"], CHOICES[row["field"]])


class ExposureContainsEncodingTests(unittest.TestCase):
    def test_exposure_contains_is_sent_with_wildcards_and_escaped_slash(self):
        from document_search.search.criteria import encode
        from document_search.search.local_match import matches

        clause = encode(
            dict(field="SYNOMDExposureTimeString", operator="contains", value="1/125", end="")
        )
        self.assertEqual(clause["value"], "*1\\/125*")
        self.assertTrue(matches(clause, ("1/125 sec.",), "text"))
        self.assertFalse(matches(clause, ("1/30 sec.",), "text"))
        # Other text fields keep the plain word.
        title = encode(dict(field="SYNOMDTitle", operator="contains", value="Urlaub", end=""))
        self.assertEqual(title["value"], "Urlaub")


class CategoryBackend(OrGroupBackend):
    """Synology categories expand to 'a OR b OR …' of endings."""

    def matches(self, row, clause):
        if "compound" not in clause and clause.get("field") == "SYNOMDExtension" and " OR " in clause["value"]:
            return str(row.get("SYNOMDExtension", "")) in clause["value"].split(" OR ")
        return super().matches(row, clause)


class CategoryCheckTests(OpenCombinationAndOrGroupTests):
    def test_each_category_gets_an_inside_and_an_outside_file(self):
        backend = CategoryBackend()
        backend.rows[0]["SYNOMDExtension"] = "pdf"   # document
        backend.rows[1]["SYNOMDExtension"] = "jpg"   # image
        backend.rows[2]["SYNOMDExtension"] = "mp3"   # audio
        report = self.run_validation(backend, combinations=[("SYNOMDExtension", "synology")])
        rows = {r["category"]: r for r in report["category_checks"]}
        self.assertEqual(set(rows), {"document", "image", "audio", "video"})
        for name in ("document", "image", "audio"):
            self.assertEqual(rows[name]["status"], CONFIRMED, rows[name])
            self.assertFalse(rows[name]["outside_returned"])
        self.assertEqual(rows["video"]["reason"], "no_category_anchor")
        self.assertNotIn("/home/private", json.dumps(report["category_checks"]))

    def test_a_foreign_file_in_the_answer_is_a_contradiction(self):
        class Loose(CategoryBackend):
            def matches(self, row, clause):
                if "compound" not in clause and " OR " in clause.get("value", ""):
                    return True
                return super().matches(row, clause)

        backend = Loose()
        backend.rows[0]["SYNOMDExtension"] = "pdf"
        backend.rows[1]["SYNOMDExtension"] = "jpg"  # docx would be a document too
        report = self.run_validation(backend, combinations=[("SYNOMDExtension", "synology")])
        rows = {r["category"]: r for r in report["category_checks"]}
        self.assertEqual(rows["document"]["status"], CONFLICT)
        self.assertEqual(rows["document"]["reason"], "category_foreign_returned")
