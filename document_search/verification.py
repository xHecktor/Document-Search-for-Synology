"""Local DSM comparison using an existing protected session; no secrets in reports."""

import json
from pathlib import Path
import secrets
import threading
from . import __version__
from .search.filters import Filters



# Abnahme L, Punkt 6: die App hat keine feste Treffergrenze mehr. Vergleichswerkzeuge behalten ihre eigene
# Obergrenze (bisheriger Standard 50.000), ein gestellter Dienst darf sie weiter über ``cache_limit`` setzen.
TOOL_HIT_LIMIT = 50000


def hit_limit(service):
    return getattr(service.config, 'cache_limit', TOOL_HIT_LIMIT)

def verify(service, cases, *, cancelled=None):
    cancelled = cancelled or threading.Event()
    if not isinstance(cases, list) or not 1 <= len(cases) <= 20:
        raise ValueError("Use 1 to 20 local comparison cases")
    results = []
    for number, case in enumerate(cases, 1):
        if not isinstance(case, dict) or not isinstance(case.get("keyword", ""), str):
            raise ValueError("Invalid case")
        keyword = case.get("keyword", "")
        if "nas_query" in case:
            from .search.nas_query import NasQuery

            filters = NasQuery.from_dict(case["nas_query"])
            mode = filters.mode
            keyword = filters.text
        else:
            filters = Filters.from_dict(case.get("filters", {}))
            mode = case.get("mode", "all")
        expected = case.get("expected_count")
        if expected is not None and (type(expected) is not int or expected < 0):
            raise ValueError("Invalid native count")
        native = None
        if case.get("native_paths_file"):
            raw = Path(case["native_paths_file"]).read_bytes()
            if len(raw) > 32 * 1024 * 1024:
                raise ValueError("Native comparison file too large")
            paths = json.loads(raw)
            if not isinstance(paths, list) or any(
                not isinstance(path, str) for path in paths
            ):
                raise ValueError("Native paths must be a local list")
            native = set(paths)
        context = secrets.token_hex(8)
        offset = count = directories = content = serial = 0
        seen = set()
        partial = False
        raw_total = 0
        exhausted = False
        while count < hit_limit(service):
            if cancelled.is_set():
                raise ValueError("Cancelled local comparison")
            serial += 1
            result = service.search(
                keyword,
                mode,
                offset,
                cancelled,
                size=min(100, hit_limit(service) - count),
                filters=filters,
                query_id=context,
                query_serial=serial,
            )
            page = result.page
            raw_total = page.total
            partial |= page.server_has_error or bool(page.unavailable_count)
            count += len(page.hits)
            directories += sum(hit.is_dir for hit in page.hits)
            content += sum(hit.match_source in {"content", "both"} for hit in page.hits)
            if native is not None:
                seen.update(hit.share_path for hit in page.hits)
            if not page.hits or page.next_offset is None:
                exhausted = True
                break
            offset = page.next_offset
        count_match = None if expected is None else count == expected
        paths_match = None if native is None else seen == native
        results.append(
            {
                "case": number,
                "mode": mode,
                "criteria_fields": [item["field"] for item in filters.criteria()],
                "returned": count,
                "api_total": raw_total,
                "directories": directories,
                "content_evidence": content,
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
        )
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
            "hint": "Programm lokal anmelden, Einstellungen und Vergleichsfälle prüfen. Keine Anmeldedaten in den Bericht übernehmen.",
        }
    Path(report).write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return 0 if result["passed"] else 1
