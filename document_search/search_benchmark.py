"""Bounded, read-only local comparison of Search/Indicate scheduling.

Uses a snapshot of an existing SID, never automatic login. Identities are kept
only in memory for the comparison; reports contain no queries or file paths.
"""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import secrets
import threading
import time

from .search.native_time import native_request
from . import __version__
from .errors import ApiError, SessionExpired, TransportError, UserCancelled
from .search.nas_query import NasQuery


class CancelSignal:
    def __init__(self, event=None, path=None):
        self.event = event if event is not None else threading.Event()
        self.path = Path(path) if path else None

    def is_set(self):
        return self.event.is_set() or bool(self.path and self.path.exists())

    def set(self):
        self.event.set()

    def wait(self, seconds):
        until = time.monotonic() + seconds
        while not self.is_set() and time.monotonic() < until:
            self.event.wait(min(0.05, max(0, until - time.monotonic())))
        return self.is_set()



# The app has no fixed result limit anymore. Comparison tools keep their own upper limit (the
# earlier default of 50,000); a stand-in service may still set it through ``cache_limit``.
TOOL_HIT_LIMIT = 50000
# Developer measurement file: English, not translated.
FAILURE_HINT = "Check the existing sign-in and the local test file; do not export sign-in data."


def hit_limit(service):
    return getattr(service.config, 'cache_limit', TOOL_HIT_LIMIT)

def safe_error(error):
    result = {"type": type(error).__name__}
    if isinstance(error, TransportError):
        result["kind"] = error.kind
    if isinstance(error, (ApiError, SessionExpired)):
        result["code"] = error.code
    return result


def _queries(cases):
    """Validate the entire input before any request. Expected counts are not proof."""
    if not isinstance(cases, list) or not 1 <= len(cases) <= 5:
        raise ValueError("Use 1 to 5 cases")
    queries = []
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("Invalid case")
        if case.get("filters"):
            raise ValueError(
                "Use nas_query for conditions; legacy result filters are not NAS criteria"
            )
        if "nas_query" in case:
            query = NasQuery.from_dict(case["nas_query"])
        else:
            query = NasQuery(
                text=case.get("keyword", ""),
                mode=case.get("mode", "all"),
                extensions=case.get("extensions", ""),
            )
        if not query.text.strip() and not query.criteria():
            raise ValueError("Search text or NAS conditions required")
        queries.append(query)
    return queries


def _new_row(number, scheduling, query):
    return dict(
        case=number,
        scheduling=scheduling,
        mode=query.mode,
        criteria_fields=[c["field"] for c in query.criteria()],
        search_requests=0,
        indicate_attempts=0,
        returned=0,
        files=0,
        folders=0,
        unique_returned=0,
        technical_totals=[],
        partial=False,
        observed_end=False,
        stop_reason=None,
        first_page_ms=None,
        search_active_ms=0,
        pagination_wall_ms=None,
        indicate_ms=None,
        total_ms=None,
        native_counts=None,
        errors=[],
        verified=False,
        running=True,
    )


class _Run:
    """One search with its count, one after the other or at the same time. ``row`` is its part of the report."""

    def __init__(self, service, session, query, row, *, report, cancel, gate, clock, max_pages, progress):
        self.service, self.session, self.query, self.row = service, session, query, row
        self.report, self.cancel, self.gate, self.clock = report, cancel, gate, clock
        self.max_pages = max_pages
        self.progress = progress or (lambda report: None)
        # Independent clients/transports: never mutate shared timeouts or query state.
        self.search_client, self.count_client = service.client(session), service.client(session)
        self.search_client.renew_session = self.count_client.renew_session = None
        self.identities, self.seen_pages = set(), set()
        self.context = secrets.token_hex(12)
        self.offset = self.serial = 0
        self.empty_offset = None

    def elapsed(self, since):
        return round((self.clock() - since) * 1000)

    def session_expired(self):
        self.service.vault().invalidate_session(self.session)
        self.cancel.set()

    def count(self):
        """Counts, errors, number of requests and the type of the final error."""
        begin = self.clock()
        errors = []
        attempts = 0
        try:
            for attempt in range(2):
                self.gate()
                try:
                    attempts += 1
                    self.report["real_dsm_requests"] = True
                    result = self.count_client.indicate(
                        self.compiled, mode=self.query.mode, criteria=self.criteria
                    )
                    self.gate()
                    return result.to_dict(), errors, attempts, None
                except TransportError as error:
                    errors.append(safe_error(error))
                    if attempt or not error.retryable:
                        raise
                    if self.cancel.wait(0.25):
                        raise UserCancelled()
        except Exception as error:
            if isinstance(error, SessionExpired):
                self.session_expired()
            if not errors or not isinstance(error, TransportError):
                errors.append(safe_error(error))
            return None, errors, attempts, type(error).__name__
        finally:
            self.row["indicate_ms"] = self.elapsed(begin)

    def fetch(self):
        self.gate()
        self.serial += 1
        begin = self.clock()
        self.row["search_requests"] += 1
        self.report["real_dsm_requests"] = True
        try:
            page = self.search_client.search(
                self.compiled,
                mode=self.query.mode,
                offset=self.offset,
                size=min(100, hit_limit(self.service) - self.row["returned"]),
                directories_first=self.service.config.directories_first,
                criteria=self.criteria,
                orig_keyword=self.query.text,
                query_id=self.context,
                query_serial=self.serial,
            )
            self.gate()
            return page
        finally:
            self.row["search_active_ms"] += self.elapsed(begin)

    def add_page(self, page):
        """Take over a page; returns the reason to stop, or None to continue."""
        row = self.row
        if page.total not in row["technical_totals"]:
            row["technical_totals"].append(page.total)
        row["partial"] |= page.server_has_error or bool(page.unavailable_count)
        if not page.hits:
            if row["partial"]:
                return "partial_response"
            # Same end verification in both modes; counters never cap loading.
            if self.empty_offset == self.offset:
                row["observed_end"] = True
                return "observed_end"
            self.empty_offset = self.offset
            return None
        self.empty_offset = None
        batch = tuple((h.share_path, h.doc_id, h.name) for h in page.hits)
        if batch in self.seen_pages:
            return "repeated_page"
        self.seen_pages.add(batch)
        self.identities.update(batch)
        row["returned"] += len(page.hits)
        row["folders"] += sum(h.is_dir for h in page.hits)
        self.offset += len(page.hits)
        self.progress(self.report)
        return "partial_response" if row["partial"] else None

    def load_pages(self, started, after_first_page):
        while self.row["returned"] < hit_limit(self.service):
            if self.row["search_requests"] >= self.max_pages:
                return "page_limit"
            page = self.fetch()
            if self.row["first_page_ms"] is None:
                self.row["first_page_ms"] = self.elapsed(started)
                after_first_page()
            reason = self.add_page(page)
            if reason:
                return reason
        return "cache_limit"

    def search_failed(self, error):
        if isinstance(error, KeyboardInterrupt):
            self.cancel.set()
        self.row["errors"].append({"operation": "search", **safe_error(error)})
        if isinstance(error, SessionExpired):
            self.session_expired()
        if isinstance(error, (UserCancelled, KeyboardInterrupt)):
            return "cancelled"
        return "time_limit" if isinstance(error, TimeoutError) else "search_error"

    def execute(self, started):
        row, query = self.row, self.query
        self.compiled, self.criteria = native_request(
            query.text, query.keyword, query.criteria()
        )
        count_output = future = None

        # One background count worker; pagination itself remains sequential.
        with ThreadPoolExecutor(max_workers=1) as pool:
            def after_first_page():
                nonlocal count_output, future
                if row["scheduling"] == "parallel":
                    future = pool.submit(self.count)
                else:
                    count_output = self.count()

            try:
                row["stop_reason"] = self.load_pages(started, after_first_page)
            except (Exception, KeyboardInterrupt) as error:
                row["stop_reason"] = self.search_failed(error)
            finally:
                row["pagination_wall_ms"] = self.elapsed(started)
                if future is not None:
                    count_output = future.result()
        if count_output:
            row["native_counts"], errors, row["indicate_attempts"], row["indicate_failure"] = count_output
            row["errors"].extend({"operation": "indicate", **e} for e in errors)
        self.finish(started)

    def finish(self, started):
        row, unique = self.row, len(self.identities)
        row["total_ms"] = self.elapsed(started)
        row["files"] = row["returned"] - row["folders"]
        row["unique_returned"] = unique
        row["native_count_matches"] = (
            None if row["native_counts"] is None else row["native_counts"]["file"] == unique
        )
        row["verified"] = (
            row["observed_end"]
            and not row["partial"]
            and row["returned"] == unique
            and row["native_count_matches"] is True
        )
        row["running"] = False


def benchmark(
    service,
    cases,
    *,
    mode="both",
    max_seconds=600,
    max_pages=200,
    cancelled=None,
    progress=None,
    clock=time.monotonic,
):
    if mode not in {"both", "sequential", "parallel"}:
        raise ValueError("Invalid benchmark mode")
    if type(max_pages) is not int or not 1 <= max_pages <= 1000:
        raise ValueError("Page limit must be 1 to 1000")
    if type(max_seconds) not in (int, float) or not 1 <= max_seconds <= 1800:
        raise ValueError("Time limit must be 1 to 1800 seconds")
    queries = _queries(cases)
    cancel = cancelled if cancelled is not None else CancelSignal()
    session = service.vault().session()
    if session is None:
        raise SessionExpired()
    started = clock()
    report = dict(
        version=__version__,
        real_dsm_requests=False,
        contains_queries_paths_or_secrets=False,
        authentication="existing_sid_only",
        max_seconds=max_seconds,
        max_pages_per_mode=max_pages,
        timing_scope="API requests and decoding; no local path resolution",
        order_caveat="Fixed order; later runs may benefit from NAS caches. No causal proof from one pair.",
        runs=[],
        comparisons=[],
        passed=False,
    )

    def gate():
        if cancel.is_set():
            raise UserCancelled()
        if clock() - started >= max_seconds:
            raise TimeoutError()

    orders = ("sequential", "parallel") if mode == "both" else (mode,)
    for number, query in enumerate(queries, 1):
        snapshots = {}
        for scheduling in orders:
            try:
                gate()
            except (UserCancelled, TimeoutError):
                report["stopped"] = "cancelled" if cancel.is_set() else "time_limit"
                break
            row = _new_row(number, scheduling, query)
            run = _Run(service, session, query, row, report=report, cancel=cancel, gate=gate, clock=clock,
                       max_pages=max_pages, progress=progress)
            run_started = clock()
            report["runs"].append(row)
            run.progress(report)
            run.execute(run_started)
            snapshots[scheduling] = run.identities
            run.progress(report)
        if len(snapshots) == 2:
            same = snapshots["sequential"] == snapshots["parallel"]
            report["comparisons"].append(
                dict(
                    case=number,
                    identical_returned_identities=same,
                    comparable=same
                    and all(
                        r["verified"] for r in report["runs"] if r["case"] == number
                    ),
                )
            )
        if cancel.is_set() or clock() - started >= max_seconds:
            break
    report["elapsed_ms"] = round((clock() - started) * 1000)
    report["passed"] = (
        len(report["runs"]) == len(queries) * len(orders)
        and all(r["verified"] for r in report["runs"])
        and all(c["comparable"] for c in report["comparisons"])
    )
    return report


def run(
    service,
    case_file,
    report_file,
    *,
    mode="both",
    max_seconds=600,
    max_pages=200,
    cancel_file=None,
):
    report_file = Path(report_file)
    latest = None

    def save(report):
        nonlocal latest
        temporary = report_file.with_name(report_file.name + ".tmp")
        temporary_text = json.dumps(report, indent=2, ensure_ascii=False)
        temporary.write_text(temporary_text, encoding="utf-8")
        temporary.replace(report_file)
        latest = json.loads(temporary_text)

    try:
        raw = Path(case_file).read_bytes()
        if len(raw) > 1024 * 1024:
            raise ValueError("Case file too large")
        result = benchmark(
            service,
            json.loads(raw)["cases"],
            mode=mode,
            max_seconds=max_seconds,
            max_pages=max_pages,
            cancelled=CancelSignal(path=cancel_file),
            progress=save,
        )
    except Exception as error:
        result = (
            latest
            if latest is not None
            else dict(version=__version__, contains_queries_paths_or_secrets=False)
        )
        result.update(
            passed=False,
            error=safe_error(error),
            hint=FAILURE_HINT,
        )
    save(result)
    return 0 if result["passed"] else 1
