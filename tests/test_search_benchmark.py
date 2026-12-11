"""Simulated scheduling evidence, never live NAS compatibility claims."""

import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest

from document_search.errors import ConfigurationError, SessionExpired, TransportError
from document_search.search.models import SearchPage, SearchHit
from document_search.search.counts import NativeCounts
from document_search.search_benchmark import benchmark, CancelSignal, run


class Backend:
    def __init__(self, parallel=False):
        self.config = SimpleNamespace(cache_limit=1000, directories_first=False)
        self.count_active = threading.Event()
        self.page_during_count = threading.Event()
        self.parallel = parallel
        self.requests = []
        self.count_calls = 0
        self.error = None
        self.count_error = None
        self.partial = False
        self.repeat = False
        self.session = object()
        self.invalidations = []

    def vault(self):
        return SimpleNamespace(
            session=lambda: self.session,
            invalidate_session=lambda s: self.invalidations.append(s),
        )

    def client(self, session):
        assert session is self.session
        backend = self

        class Client:
            def search(self, keyword, **kwargs):
                backend.requests.append((keyword, kwargs))
                if backend.error:
                    raise backend.error
                offset = kwargs["offset"]
                if offset and backend.parallel:
                    backend.count_active.wait(2)
                if offset and backend.count_active.is_set():
                    backend.page_during_count.set()
                effective = 0 if backend.repeat else offset
                hits = tuple(
                    SearchHit(
                        f"private{i}.pdf",
                        f"/private/{i}.pdf",
                        f"/volume/private/{i}.pdf",
                        i == 0,
                    )
                    for i in range(
                        effective, min(3, effective + (2 if effective == 0 else 1))
                    )
                )
                return SearchPage(
                    hits, 5280, offset, kwargs["size"], server_has_error=backend.partial
                )

            def indicate(self, keyword, **kwargs):
                backend.count_calls += 1
                backend.count_request = (keyword, kwargs)
                backend.count_active.set()
                try:
                    if backend.parallel:
                        if not backend.page_during_count.wait(2):
                            raise RuntimeError("Pagination did not overlap count")
                    if backend.count_error:
                        raise backend.count_error
                    return NativeCounts(3, 2, 0, 0, 0)
                finally:
                    backend.count_active.clear()

        return Client()


class BenchmarkTests(unittest.TestCase):
    def test_sequential_counts_before_more_pages_and_keeps_technical_total_separate(
        self,
    ):
        backend = Backend()
        result = benchmark(backend, [dict(keyword="private-query")], mode="sequential")
        row = result["runs"][0]
        self.assertTrue(result["passed"])
        self.assertFalse(backend.page_during_count.is_set())
        self.assertEqual([r[1]["offset"] for r in backend.requests], [0, 2, 3, 3])
        self.assertEqual((row["returned"], row["files"], row["folders"]), (3, 2, 1))
        self.assertEqual(row["technical_totals"], [5280])
        self.assertEqual(row["native_counts"]["file"], 3)
        self.assertTrue(row["observed_end"])
        for key in (
            "first_page_ms",
            "indicate_ms",
            "search_active_ms",
            "pagination_wall_ms",
            "total_ms",
        ):
            self.assertIsInstance(row[key], int)
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual(len({r[1]["query_id"] for r in backend.requests}), 1)

    def test_parallel_proves_actual_overlap_not_just_thread_creation(self):
        backend = Backend(parallel=True)
        result = benchmark(
            backend, [dict(keyword="other", extensions="pdf")], mode="parallel"
        )
        self.assertTrue(result["passed"])
        self.assertTrue(backend.page_during_count.is_set())
        self.assertEqual(backend.count_request[0], backend.requests[0][0])
        self.assertEqual(
            backend.count_request[1]["criteria"], backend.requests[0][1]["criteria"]
        )
        self.assertTrue(
            any(
                c["field"] == "SYNOMDExtension"
                for c in backend.count_request[1]["criteria"]
            )
        )

    def test_both_modes_compare_actual_identities_without_exporting_them(self):
        report = benchmark(Backend(), [dict(keyword="other")])
        self.assertTrue(report["passed"])
        self.assertEqual(
            [r["scheduling"] for r in report["runs"]], ["sequential", "parallel"]
        )
        self.assertTrue(report["comparisons"][0]["identical_returned_identities"])
        self.assertNotIn("/private", json.dumps(report))

    def test_count_timeout_retries_at_most_once_and_does_not_discard_search(self):
        backend = Backend()
        backend.count_error = TransportError(
            "secret exception", kind="timeout", retryable=True
        )
        report = benchmark(backend, [dict(keyword="other")], mode="parallel")
        row = report["runs"][0]
        self.assertFalse(report["passed"])
        self.assertEqual(backend.count_calls, 2)
        self.assertEqual(row["returned"], 3)
        self.assertTrue(row["observed_end"])
        self.assertEqual(row["indicate_attempts"], 2)
        self.assertEqual(row["errors"][0]["kind"], "timeout")
        self.assertNotIn("secret exception", json.dumps(report))

    def test_page_limit_partial_repeat_and_expired_sid_never_claim_complete(self):
        for variant in ("limit", "partial", "repeat", "expired"):
            with self.subTest(variant=variant):
                backend = Backend()
                if variant == "partial":
                    backend.partial = True
                if variant == "repeat":
                    backend.repeat = True
                if variant == "expired":
                    backend.error = SessionExpired(119)
                report = benchmark(
                    backend,
                    [dict(keyword="other")],
                    mode="sequential",
                    max_pages=1 if variant == "limit" else 10,
                )
                self.assertFalse(report["passed"])
                self.assertFalse(report["runs"][0]["observed_end"])
                if variant == "expired":
                    self.assertEqual(backend.invalidations, [backend.session])
                    self.assertEqual(backend.count_calls, 0)

    def test_cancellation_and_budget_prevent_further_requests(self):
        backend = Backend()
        flag = CancelSignal()
        flag.set()
        report = benchmark(backend, [dict(keyword="other")], cancelled=flag)
        self.assertFalse(report["passed"])
        self.assertFalse(backend.requests)
        ticks = iter([0, 2, 2, 2, 2, 2, 2])
        report = benchmark(
            backend, [dict(keyword="other")], max_seconds=1, clock=lambda: next(ticks)
        )
        self.assertEqual(report["stopped"], "time_limit")
        self.assertFalse(backend.requests)

    def test_cancel_file_and_failed_runner_still_write_safe_report(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cases = root / "cases.json"
            report = root / "report.json"
            cancel = root / "cancel"
            cases.write_text(json.dumps(dict(cases=[dict(keyword="private-query")])), encoding='utf-8')
            cancel.touch()
            backend = Backend()
            self.assertEqual(run(backend, cases, report, cancel_file=cancel), 1)
            self.assertFalse(backend.requests)
            self.assertNotIn("private-query", report.read_text(encoding='utf-8'))
            self.assertFalse(json.loads(report.read_text(encoding='utf-8'))["passed"])

    def test_invalid_input_is_rejected_before_any_request(self):
        backend = Backend()
        for cases in (
            [],
            [dict(keyword="a", mode="invalid")],
            [dict(keyword="a", filters={"extensions": "pdf"})],
        ):
            with self.assertRaises((ValueError, ConfigurationError)):
                benchmark(backend, cases)
        self.assertFalse(backend.requests)

    def test_equal_counts_with_different_identities_are_not_comparable(self):
        backend = Backend()
        original = backend.client
        made = []

        def client(session):
            value = original(session)
            made.append(value)
            if len(made) == 3:
                from dataclasses import replace

                search = value.search

                def changed(keyword, **kwargs):
                    page = search(keyword, **kwargs)
                    return replace(
                        page,
                        hits=tuple(
                            replace(h, share_path=h.share_path + "-changed")
                            for h in page.hits
                        ),
                    )

                value.search = changed
            return value

        backend.client = client
        report = benchmark(backend, [dict(keyword="other")])
        self.assertTrue(all(r["verified"] for r in report["runs"]))
        self.assertFalse(report["comparisons"][0]["identical_returned_identities"])
        self.assertFalse(report["passed"])

    def test_missing_sid_cannot_start_requests_or_auto_login(self):
        backend = Backend()
        backend.session = None
        with self.assertRaises(SessionExpired):
            benchmark(backend, [dict(keyword="other")])
        self.assertFalse(backend.requests)
        self.assertEqual(backend.count_calls, 0)

    def test_progress_is_incomplete_until_end_and_has_no_private_data(self):
        snapshots = []

        def progress(report):
            snapshots.append(json.loads(json.dumps(report)))

        result = benchmark(
            Backend(),
            [dict(keyword="private-query")],
            mode="parallel",
            progress=progress,
        )
        self.assertTrue(result["passed"])
        self.assertTrue(snapshots[0]["runs"][0]["running"])
        self.assertFalse(snapshots[0]["passed"])
        self.assertFalse(snapshots[-1]["runs"][0]["running"])
        self.assertNotIn("private-query", json.dumps(snapshots))
        self.assertNotIn("/private", json.dumps(snapshots))

    def test_partial_page_keeps_delivered_rows_but_never_claims_end(self):
        backend = Backend()
        backend.partial = True
        report = benchmark(backend, [dict(keyword="other")], mode="sequential")
        row = report["runs"][0]
        self.assertEqual(row["returned"], 2)
        self.assertEqual(row["unique_returned"], 2)
        self.assertEqual(row["stop_reason"], "partial_response")
        self.assertFalse(row["observed_end"])
        self.assertFalse(report["passed"])

    def test_runner_preserves_completed_mode_when_later_setup_fails(self):
        backend = Backend()
        original = backend.client
        calls = []

        def client(session):
            calls.append(True)
            if len(calls) == 3:
                raise TransportError("PRIVATE FAILURE TEXT")
            return original(session)

        backend.client = client
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cases, report = root / "cases.json", root / "report.json"
            cases.write_text(json.dumps(dict(cases=[dict(keyword="other")])), encoding='utf-8')
            self.assertEqual(run(backend, cases, report), 1)
            data = json.loads(report.read_text(encoding='utf-8'))
            self.assertEqual(len(data["runs"]), 1)
            self.assertTrue(data["runs"][0]["verified"])
            self.assertFalse(data["passed"])
            self.assertNotIn("PRIVATE FAILURE TEXT", report.read_text(encoding='utf-8'))
