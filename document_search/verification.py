"""Local DSM comparison using an existing protected session; no secrets in reports."""

import json
from pathlib import Path
import secrets
import threading
from . import __version__
from .search.filters import Filters



# The app has no fixed result limit anymore. Comparison tools keep their own upper limit (the
# earlier default of 50,000); a stand-in service may still set it through ``cache_limit``.
TOOL_HIT_LIMIT = 50000


def hit_limit(service):
    return getattr(service.config, 'cache_limit', TOOL_HIT_LIMIT)

def _native_paths(name):
    """Paths of the local comparison file; None without one."""
    if not name:
        return None
    raw = Path(name).read_bytes()
    if len(raw) > 32 * 1024 * 1024:
        raise ValueError("Native comparison file too large")
    paths = json.loads(raw)
    if not isinstance(paths, list) or any(not isinstance(path, str) for path in paths):
        raise ValueError("Native paths must be a local list")
    return set(paths)


def _read_case(case):
    """Search text, mode, filters and expected count of a case."""
    if not isinstance(case, dict) or not isinstance(case.get("keyword", ""), str):
        raise ValueError("Invalid case")
    if "nas_query" in case:
        from .search.nas_query import NasQuery

        filters = NasQuery.from_dict(case["nas_query"])
        keyword, mode = filters.text, filters.mode
    else:
        filters = Filters.from_dict(case.get("filters", {}))
        keyword, mode = case.get("keyword", ""), case.get("mode", "all")
    expected = case.get("expected_count")
    if expected is not None and (type(expected) is not int or expected < 0):
        raise ValueError("Invalid native count")
    return keyword, mode, filters, expected


def _pages(service, keyword, mode, filters, cancelled):
    """Pages up to the end of the results or the limit."""
    context = secrets.token_hex(8)
    offset = count = serial = 0
    while count < hit_limit(service):
        if cancelled.is_set():
            raise ValueError("Cancelled local comparison")
        serial += 1
        page = service.search(
            keyword,
            mode,
            offset,
            cancelled,
            size=min(100, hit_limit(service) - count),
            filters=filters,
            query_id=context,
            query_serial=serial,
        ).page
        yield page
        if not page.hits or page.next_offset is None:
            return
        count += len(page.hits)
        offset = page.next_offset


def _verify_case(service, number, case, cancelled):
    keyword, mode, filters, expected = _read_case(case)
    native = _native_paths(case.get("native_paths_file"))
    pages = list(_pages(service, keyword, mode, filters, cancelled))
    hits = [hit for page in pages for hit in page.hits]
    partial = any(page.server_has_error or page.unavailable_count for page in pages)
    exhausted = bool(pages) and (not pages[-1].hits or pages[-1].next_offset is None)
    count_match = None if expected is None else len(hits) == expected
    seen = {hit.share_path for hit in hits}
    paths_match = None if native is None else seen == native
    return {
        "case": number,
        "mode": mode,
        "criteria_fields": [item["field"] for item in filters.criteria()],
        "returned": len(hits),
        "api_total": pages[-1].total if pages else 0,
        "directories": sum(hit.is_dir for hit in hits),
        "content_evidence": sum(hit.match_source in {"content", "both"} for hit in hits),
        "partial": partial,
        "server_end": exhausted,
        "native_count_matches": count_match,
        "native_paths_match": paths_match,
        "native_missing": None if native is None else len(native - seen),
        "native_extra": None if native is None else len(seen - native),
        "verified": exhausted
        and not partial
        and (count_match is True or paths_match is True)
        and count_match is not False
        and paths_match is not False,
    }


def verify(service, cases, *, cancelled=None):
    cancelled = cancelled or threading.Event()
    if not isinstance(cases, list) or not 1 <= len(cases) <= 20:
        raise ValueError("Use 1 to 20 local comparison cases")
    results = [_verify_case(service, number, case, cancelled) for number, case in enumerate(cases, 1)]
    return {
        "version": __version__,
        "real_dsm_requests": True,
        "contains_queries_paths_or_secrets": False,
        "passed": all(result["verified"] for result in results),
        "cases": results,
    }


def run(service, case_file, report):
    try:
        raw = Path(case_file).read_bytes()
        if len(raw) > 1024 * 1024:
            raise ValueError("Case file too large")
        result = verify(service, json.loads(raw)["cases"])
    except Exception as error:
        result = {
            "version": __version__,
            "passed": False,
            "error_type": type(error).__name__,
            "hint": "Sign in to the program on this PC, check the settings and the comparison cases. Do not put credentials in the report.",
        }
    Path(report).write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return 0 if result["passed"] else 1
