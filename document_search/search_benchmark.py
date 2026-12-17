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



# Abnahme L, Punkt 6: die App hat keine feste Treffergrenze mehr. Vergleichswerkzeuge behalten ihre eigene
# Obergrenze (bisheriger Standard 50.000), ein gestellter Dienst darf sie weiter über ``cache_limit`` setzen.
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
    if not isinstance(cases, list) or not 1 <= len(cases) <= 5:
        raise ValueError("Use 1 to 5 cases")
    # Validate the entire input before any request. Expected counts are not proof.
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
            # Independent clients/transports: never mutate shared timeouts or query state.
            search_client, count_client = service.client(session), service.client(
                session
            )
            search_client.renew_session = count_client.renew_session = None
            run_started = clock()
            row = dict(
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
            report["runs"].append(row)
            if progress:
                progress(report)
            identities, seen_pages = set(), set()
            context = secrets.token_hex(12)
            offset = serial = 0
            empty_offset = None
            compiled, criteria = native_request(
                query.text, query.keyword, query.criteria()
            )

            def count():
                begin = clock()
                errors = []
                attempts = 0
                try:
                    for attempt in range(2):
                        gate()
                        try:
                            attempts += 1
                            report["real_dsm_requests"] = True
                            result = count_client.indicate(
                                compiled, mode=query.mode, criteria=criteria
                            )
                            gate()
                            return result.to_dict(), errors, attempts, None
                        except TransportError as error:
                            errors.append(safe_error(error))
                            if attempt or not error.retryable:
                                raise
                            if cancel.wait(0.25):
                                raise UserCancelled()
                except Exception as error:
                    if isinstance(error, SessionExpired):
                        service.vault().invalidate_session(session)
                        cancel.set()
                    if not errors or not isinstance(error, TransportError):
                        errors.append(safe_error(error))
                    return None, errors, attempts, type(error).__name__
                finally:
                    row["indicate_ms"] = round((clock() - begin) * 1000)

            def fetch():
                nonlocal serial
                gate()
                serial += 1
                begin = clock()
                row["search_requests"] += 1
                report["real_dsm_requests"] = True
                try:
                    page = search_client.search(
                        compiled,
                        mode=query.mode,
                        offset=offset,
                        size=min(100, hit_limit(service) - row["returned"]),
                        directories_first=service.config.directories_first,
                        criteria=criteria,
                        orig_keyword=query.text,
                        query_id=context,
                        query_serial=serial,
                    )
                    gate()
                    return page
                finally:
                    row["search_active_ms"] += round((clock() - begin) * 1000)

            count_output = None
            future = None
            # One background count worker; pagination itself remains sequential.
            with ThreadPoolExecutor(max_workers=1) as pool:
                try:
                    while row["returned"] < hit_limit(service):
                        if row["search_requests"] >= max_pages:
                            row["stop_reason"] = "page_limit"
                            break
                        page = fetch()
                        if row["first_page_ms"] is None:
                            row["first_page_ms"] = round((clock() - run_started) * 1000)
                            if scheduling == "parallel":
                                future = pool.submit(count)
                            else:
                                count_output = count()
                        if page.total not in row["technical_totals"]:
                            row["technical_totals"].append(page.total)
                        row["partial"] |= page.server_has_error or bool(
                            page.unavailable_count
                        )
                        if not page.hits:
                            if row["partial"]:
                                row["stop_reason"] = "partial_response"
                                break
                            # Same end verification in both modes; counters never cap loading.
                            if empty_offset == offset:
                                row["observed_end"] = True
                                row["stop_reason"] = "observed_end"
                                break
                            empty_offset = offset
                            continue
                        empty_offset = None
                        batch = tuple(
                            (h.share_path, h.doc_id, h.name) for h in page.hits
                        )
                        if batch in seen_pages:
                            row["stop_reason"] = "repeated_page"
                            break
                        seen_pages.add(batch)
                        identities.update(batch)
                        row["returned"] += len(page.hits)
                        row["folders"] += sum(h.is_dir for h in page.hits)
                        offset += len(page.hits)
                        if progress:
                            progress(report)
                        if row["partial"]:
                            row["stop_reason"] = "partial_response"
                            break
                    else:
                        row["stop_reason"] = "cache_limit"
                except (Exception, KeyboardInterrupt) as error:
                    if isinstance(error, KeyboardInterrupt):
                        cancel.set()
                    row["errors"].append({"operation": "search", **safe_error(error)})
                    row["stop_reason"] = (
                        "cancelled"
                        if isinstance(error, (UserCancelled, KeyboardInterrupt))
                        else (
                            "time_limit"
                            if isinstance(error, TimeoutError)
                            else "search_error"
                        )
                    )
                    if isinstance(error, SessionExpired):
                        service.vault().invalidate_session(session)
                        cancel.set()
                finally:
                    row["pagination_wall_ms"] = round((clock() - run_started) * 1000)
                    if future is not None:
                        count_output = future.result()
            if count_output:
                row["native_counts"], errors, row["indicate_attempts"], failure = (
                    count_output
                )
                row["errors"].extend({"operation": "indicate", **e} for e in errors)
                row["indicate_failure"] = failure
            row["total_ms"] = round((clock() - run_started) * 1000)
            row["files"] = row["returned"] - row["folders"]
            row["unique_returned"] = len(identities)
            row["native_count_matches"] = (
                None
                if row["native_counts"] is None
                else row["native_counts"]["file"] == len(identities)
            )
            row["verified"] = (
                row["observed_end"]
                and not row["partial"]
                and row["returned"] == len(identities)
                and row["native_count_matches"] is True
            )
            snapshots[scheduling] = identities
            row["running"] = False
            if progress:
                progress(report)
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
