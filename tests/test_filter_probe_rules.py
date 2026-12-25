"""Pages, native counts and verdicts of the paired filter checks."""
import threading
import time
import unittest
from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace as NS

from document_search.api_diagnostics import filter_validation as V
from document_search.api.client import INDICATE_API
from document_search.errors import ApiError, SessionExpired, TransportError, UserCancelled

FIELD = "SYNOMDTitle"
CLAUSE = {"field": FIELD, "value": '"alpha"'}


@dataclass(frozen=True)
class Page:
    total: int
    server_has_error: bool = False
    unavailable_count: int = 0
    hits: tuple = ()


def row(name, **values):
    return {"SYNOMDSharePath": "/docs/" + name, FIELD: "alpha", **values}


class ProbeCase(unittest.TestCase):
    def setUp(self):
        self.pages, self.counts, self.requests = [], [], []
        wire = NS(records=[], maximum=100, deadline=time.monotonic() + 1000, stop_reason=None)
        self.runner = NS(cancelled=threading.Event(), wire=wire, catalog={}, keyword="x", report={}, search=self.search, progress=lambda *a: None,
                         client=NS(indicate=self.indicate))
        self.validator = V.FilterValidator(self.runner)

    def search(self, **options):
        self.requests.append(options)
        self.runner.wire.records.append({"duration_ms": 2})
        answer = self.pages.pop(0)
        if isinstance(answer, Exception):
            raise answer
        rows, total = answer
        return Page(total), rows

    def indicate(self, keyword, **options):
        answer = self.counts.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return NS(to_dict=lambda: {"file": answer})

    def side(self, *pages, positive=True, clause=None):
        self.pages = list(pages)
        anchor = self.validator.compact([row("a")], {FIELD})[0]
        return self.validator.side(FIELD, clause or CLAUSE, anchor, positive=positive)


class SideTests(ProbeCase):
    def test_verdicts_of_the_positive_side(self):
        for pages, passed, reason in (
                ([([row("a")], 1)], True, "matching_anchor_returned"),
                ([([], 0)], False, "matching_anchor_missing_complete_response"),
                ([([row("b")], 1)], None, "anchor_not_in_bounded_page"),
                ([([row("b", SYNOMDTitle="beta")], 1)], False, "metadata_or_identity_counterexample"),
                ([([row("a"), {}], 2)], None, "missing_metadata_or_partial_response"),
                ([([row("a"), row("b", SYNOMDTitle=None)], 2)], None, "missing_metadata_or_partial_response")):
            with self.subTest(reason=reason):
                self.setUp()
                result = self.side(*pages)
                self.assertEqual((result["passed"], result["reason"]), (passed, reason))
        self.assertEqual((result["missing_values"], result["hits"], result["duration_ms"], result["request_count"]), (1, 2, 2, 1))

    def test_verdicts_of_the_negative_side(self):
        self.assertEqual(self.side(([], 0), positive=False)["reason"], "known_anchor_excluded_complete_page")
        self.setUp()
        self.validator.pagination_pages = 1
        rows = [row(str(n)) for n in range(100)]
        self.assertEqual(self.side((rows, 200), positive=False)["reason"], "negative_page_not_proven_complete")

    def test_an_exclusion_may_return_files_without_a_value(self):
        clause = {"field": FIELD, "value": '* && !"beta"'}
        result = self.side(([row("a"), row("b", SYNOMDTitle="")], 2), clause=clause)
        self.assertEqual((result["passed"], result["absent_values"], result["missing_values"]), (True, 1, 0))

    def test_errors_stay_open_and_are_not_repeated(self):
        result = self.side(ApiError(400))
        self.assertEqual((result["passed"], result["reason"], result["api_error"], result["cached"]), (None, "api_or_protocol_error", 400, False))
        self.assertTrue(self.side()["cached"])
        other = dict(CLAUSE, value='"beta"')
        self.assertEqual(self.side(TransportError("x", retryable=True), clause=other)["reason"], "transient_error")
        self.assertIsNone(self.validator.stop_reason)
        self.assertEqual(self.side(ApiError(1600), clause=dict(CLAUSE, value='"gamma"'))["reason"], "transient_error")
        self.assertEqual(self.validator.stop_reason, "paused_repeated_transient_errors")

    def test_cancelling_and_an_expired_session_stop_the_run(self):
        result = self.side(UserCancelled())
        self.assertEqual((result["reason"], result["hits"], result["total"], self.validator.stop_reason), ("cancelled", 0, 0, "cancelled"))
        self.setUp()
        result = self.side(SessionExpired())
        self.assertEqual((result["reason"], self.validator.stop_reason), ("session_expired",) * 2)


class DamagedAnswerTests(ProbeCase):
    def test_an_entry_that_is_no_object_is_an_invalid_value_and_does_not_end_the_check(self):
        result = self.side(([row("a"), "damaged", None], 3), ([], 3))
        self.assertEqual((result["anchor_returned"], result["missing_values"], result["hits"]), (True, 2, 3))


class PageTests(ProbeCase):
    def measured(self, *pages, require_end=None):
        self.pages = list(pages)
        self.validator.query((CLAUSE,), require_end=require_end)
        return next(iter(self.validator.query_evidence.values()))

    def test_the_end_of_a_short_answer_is_proven_by_an_empty_page(self):
        evidence = self.measured(([row("a")], 1), ([], 1), require_end=True)
        self.assertEqual((evidence["observed_end"], evidence["complete"], evidence["pages"]), (True, True, 2))
        self.assertEqual([(r.get("offset"), r.get("serial")) for r in self.requests], [(None, None), (1, 1)])
        self.assertEqual(self.requests[0]["query_id"], self.requests[1]["query_id"])

    def test_a_known_answer_is_extended_only_for_the_end(self):
        self.measured(([row("a")], 1))
        self.assertTrue(self.validator.query((CLAUSE,))[1])
        evidence = self.measured(([], 1), require_end=True)
        self.assertEqual((len(self.requests), evidence["observed_end"]), (2, True))

    def test_repeated_rows_and_changed_totals_are_partial(self):
        evidence = self.measured(([row("a")], 5), ([row("a")], 6))
        self.assertEqual([evidence[k] for k in ("duplicate_page", "partial", "totals_changed", "unique_hits", "complete")], [True, True, True, 1, False])
        self.assertEqual(self.pages, [])

    def test_native_counts_confirm_or_contradict(self):
        self.runner.catalog = {INDICATE_API: {}}
        for count, agrees in ((1, True), (2, False)):
            self.validator = V.FilterValidator(self.runner)
            self.counts = [count]
            evidence = self.measured(([row("a")], 1), ([], 1), require_end=True)
            self.assertEqual((evidence["native_count_agrees"], evidence["complete"]), (agrees, agrees))

    def test_a_missing_count_method_is_asked_only_once(self):
        self.runner.catalog = {INDICATE_API: {}}
        self.counts = [ApiError(103)]
        self.assertEqual(self.measured(([row("a")], 1))["indicate_error"], 103)
        self.assertTrue(self.validator.indicate_unavailable)
        self.side(([], 0), clause=dict(CLAUSE, value='"beta"'))
        self.assertEqual(self.counts, [])

    def test_repeated_temporary_count_errors_stop_and_an_expired_session_is_passed_on(self):
        self.runner.catalog = {INDICATE_API: {}}
        self.counts = [ApiError(1600), TransportError("x", retryable=True), SessionExpired()]
        self.assertEqual(self.measured(([row("a")], 1))["indicate_error"], 1600)
        self.assertIsNone(self.validator.stop_reason)
        self.pages = [([row("a")], 1)]
        self.validator.query((dict(CLAUSE, value='"beta"'),))
        self.assertEqual(self.validator.stop_reason, "paused_repeated_transient_errors")
        self.validator.stop_reason, self.pages = None, [([], 0)]
        with self.assertRaises(SessionExpired):
            self.validator.query((dict(CLAUSE, value='"gamma"'),))


class ConditionTests(unittest.TestCase):
    def test_unsuitable_metadata_gives_no_pair(self):
        for field, operator, value in (("SYNOMDAperture", "exact", ("x",)), ("SYNOMDFSSize", "exact", ("5",)), ("SYNOMDTitle", "contains", ("--",)),
                                       ("SYNOMDFSSize", "exact", Decimal("1e19"))):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                V.pair(field, operator, value, "absent")

    def test_both_sides_use_known_values(self):
        self.assertEqual([c["value"] for c in V.pair("SYNOMDTitle", "exact", ("alpha",), "absent")], ['"alpha"', '"absent"'])
        self.assertIn("absent", V.pair("SYNOMDTitle", "not", ("alpha",), "absent")[0]["value"])
        self.assertIn("two_parts", V.pair("SYNOMDTitle", "contains", ("one two_parts",), "absent")[0]["value"])
        self.assertEqual([c["value"] for c in V.pair("SYNOMDFSSize", "atmost", Decimal(8), None)], ["[* TO 8]", "[* TO 4]"])


if __name__ == "__main__":
    unittest.main()
