"""Bounded local request import and comparison. Never replays imported requests."""

import json
import hashlib
import re
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit
from .privacy import SECRET, parameters, schema, key_name
from ..config.legacy_names import REDACTION_MARKS
from ..errors import ConfigurationError

PARAMETERS = (
    "version",
    "keyword",
    "orig_keyword",
    "criteria_list",
    "indice",
    "file_type",
    "agent",
    "query_id",
    "query_serial",
    "search_weight_list",
    "sorter_field",
    "sorter_direction",
    "sorter_show_directory_first",
    "from",
    "size",
    "fields",
    "highlight",
)
MEANINGS = {
    "keyword": "Search expression of the project call; word splitting not verified across installations.",
    "orig_keyword": "Original search text; exact effect unclear.",
    "criteria_list": "Conditions of field and value. Being present does not prove that the filter works.",
    "from": "Requested offset; compare the actual pages.",
    "size": "Requested page size; compare what is actually delivered.",
    "query_id": "Search context; anonymized in the report.",
    "query_serial": "Serial number in the search context; check the effect by comparing.",
    "search_weight_list": "Weighted search fields as in the previous project call.",
    "sorter_field": "Requested sort column.",
    "sorter_direction": "Requested sort direction.",
    "sorter_show_directory_first": "Requested priority of folders.",
}


@dataclass(frozen=True)
class NativeRequest:
    params: dict = field(repr=False)
    reference: dict
    fingerprint: str


def decode(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            return value
    return value


def import_native(path):
    from pathlib import Path

    file = Path(path)
    try:
        if file.stat().st_size > 8 * 1024 * 1024:
            raise ConfigurationError("Import limited to 8 MiB.")
        raw = file.read_bytes()
        payload = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(payload, dict):
            raise ValueError
        if "log" in payload:
            entries = payload["log"]["entries"]
            if not isinstance(entries, list) or len(entries) > 20000:
                raise ValueError
            matches = []
            for entry in entries:
                req = entry.get("request", {})
                values = {}
                for key, items in parse_qs(
                    urlsplit(req.get("url", "")).query, keep_blank_values=True
                ).items():
                    values[key] = items[-1]
                post = req.get("postData", {})
                for item in post.get("params", []):
                    values[item["name"]] = item.get("value", "")
                text = post.get("text", "")
                if text:
                    if post.get("mimeType", "").split(";")[0] == "application/json":
                        parsed = json.loads(text)
                        if isinstance(parsed, dict):
                            values.update(parsed)
                    else:
                        values.update(
                            {
                                k: v[-1]
                                for k, v in parse_qs(
                                    text, keep_blank_values=True
                                ).items()
                            }
                        )
                if (
                    values.get("api") == "SYNO.Finder.FileIndexing.Search"
                    and values.get("method") == "search"
                ):
                    matches.append(values)
            if len(matches) != 1:
                raise ConfigurationError(
                    "The HAR must contain exactly one Finder search request. Reduce it locally to the wanted request first."
                )
            values = matches[0]
            reference = {}
        else:
            values = payload.get("parameters", payload.get("request", payload))
            reference = payload.get("reference", {})
        if not isinstance(values, dict) or len(values) > 100:
            raise ValueError
        if (
            values.get("api", "SYNO.Finder.FileIndexing.Search")
            != "SYNO.Finder.FileIndexing.Search"
            or values.get("method", "search") != "search"
        ):
            raise ValueError
        version = decode(values.get("version", 1))
        if type(version) is not int or not 1 <= version <= 100:
            raise ValueError
        decoded = {
            str(k): decode(v)
            for k, v in values.items()
            if not SECRET.search(str(k)) and k not in {"url", "headers", "cookies"}
        }
        if len(json.dumps(decoded, ensure_ascii=False)) > 256000:
            raise ValueError
        if schema(decoded).get("type") != "object":
            raise ValueError
        public = {}
        if isinstance(reference, dict):
            for key in ("files", "folders", "native_count", "api_total", "received"):
                if type(reference.get(key)) is int and 0 <= reference[key] <= 10**10:
                    public[key] = reference[key]
            categories = reference.get("categories")
            if isinstance(categories, dict):
                public["categories"] = {
                    key: value
                    for key, value in categories.items()
                    if key
                    in {
                        "all_files",
                        "files",
                        "folders",
                        "documents",
                        "images",
                        "notes",
                        "audio",
                        "video",
                    }
                    and type(value) is int
                    and 0 <= value <= 10**10
                }
            if reference.get("category") in (
                "files",
                "all_files",
                "documents",
                "images",
                "notes",
                "folders",
            ):
                public["category"] = reference["category"]
            for key in ("dsm_version", "package_version"):
                if isinstance(reference.get(key), str) and re.fullmatch(
                    r"[0-9.\-]{1,40}", reference[key]
                ):
                    public[key] = reference[key]
        return NativeRequest(decoded, public, hashlib.sha256(raw).hexdigest())
    except ConfigurationError:
        raise
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        UnicodeError,
    ):
        raise ConfigurationError(
            "No valid local Finder JSON or HAR reference. No imported content was run."
        ) from None


def application_parameters(
    query,
    *,
    size=20,
    offset=0,
    query_id="local-comparison",
    serial=0,
    directories_first=False,
):
    from ..api.client import DsmClient, Session

    class Capture:
        values = None

        def post(self, values):
            self.values = values
            return {"success": True, "data": {"hits": [], "total": 0}}

    if not query.text.strip() and not query.criteria():
        raise ConfigurationError(
            "Prepare a search term or search filter for the comparison."
        )
    capture = Capture()
    client = DsmClient(capture, session=Session("not-a-real-session", time.time() + 60))
    client.search(
        query.keyword(query.text),
        mode=query.mode,
        criteria=query.criteria(),
        size=size,
        offset=offset,
        query_id=query_id,
        query_serial=serial,
        orig_keyword=query.text,
        directories_first=directories_first,
    )
    return {k: decode(v) for k, v in capture.values.items() if not SECRET.search(k)}


def has_redacted(value):
    if isinstance(value, str):
        return any(
            marker in value.casefold()
            for marker in (
                *REDACTION_MARKS,
                *REDACTION_MARKS.values(),
                "[redacted]",
                "<redacted>",
            )
        )
    if isinstance(value, dict):
        return any(has_redacted(item) for item in value.values())
    if isinstance(value, list):
        return any(has_redacted(item) for item in value)
    return False


def compare_native(reference, own, *, counts=None, current_versions=None):
    safe_native = parameters(reference.params)
    safe_own = parameters(own)
    rows = []
    names = list(PARAMETERS) + sorted(
        set(reference.params) - set(PARAMETERS) - {"api", "method", "version"}
    )
    for name in names:
        native = reference.params.get(name)
        application = decode(own.get(name))
        missing = name not in reference.params or name not in own
        rows.append(
            dict(
                parameter=key_name(name),
                native=safe_native.get(name, "Not present"),
                application=safe_own.get(name, "Not present"),
                state=(
                    "Not comparable"
                    if missing or has_redacted(native)
                    else (
                        "Same"
                        if json.dumps(native, sort_keys=True, ensure_ascii=False)
                        == json.dumps(application, sort_keys=True, ensure_ascii=False)
                        else "Different"
                    )
                ),
                meaning=MEANINGS.get(
                    name, "Meaning unknown; do not take it over automatically."
                ),
                known=name in PARAMETERS,
            )
        )
    versions = current_versions or {}
    mismatch = any(
        reference.reference.get(k)
        and versions.get(k)
        and reference.reference[k] != versions[k]
        for k in ("dsm_version", "package_version")
    )
    return dict(
        reference_fingerprint=reference.fingerprint,
        reference=reference.reference,
        parameters=rows,
        application_counts=counts or {},
        versions_match=not mismatch,
        verification=(
            "Needs a new check after the version change"
            if mismatch
            else "Comparison of parameters; no proof that the filter works"
        ),
        completeness="Not confirmed. The total of the API and the native file category are not the same.",
        native_schema=schema(reference.params),
        application_schema=schema(own),
    )
