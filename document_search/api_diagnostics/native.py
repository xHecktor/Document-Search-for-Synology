"""Bounded local request import and comparison. Never replays imported requests."""

import json
import hashlib
import re
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit
from .privacy import SECRET, parameters, schema, key_name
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
    "keyword": "Suchausdruck aus dem Projektaufruf; Wortzerlegung nicht installationsübergreifend verifiziert.",
    "orig_keyword": "Ursprünglicher Suchtext; genaue Wirkung ungeklärt.",
    "criteria_list": "Feld-/Wertbedingungen. Vorhandensein belegt keine Filterwirkung.",
    "from": "Angeforderter Offset; tatsächliche Seiten vergleichen.",
    "size": "Angeforderte Seitengröße; tatsächliche Lieferung vergleichen.",
    "query_id": "Suchkontext; im Bericht anonymisiert.",
    "query_serial": "Seriennummer im Suchkontext; Wirkung durch Vergleich prüfen.",
    "search_weight_list": "Gewichtete Suchfelder gemäß bisherigem Projektaufruf.",
    "sorter_field": "Angeforderte Sortierspalte.",
    "sorter_direction": "Angeforderte Sortierrichtung.",
    "sorter_show_directory_first": "Angeforderte Ordnerpriorität.",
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
            raise ConfigurationError("Import auf 8 MiB begrenzt.")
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
                    "HAR muss genau eine Finder-Suchanfrage enthalten. Vorher lokal auf die gewünschte Anfrage reduzieren."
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
            "Keine gültige lokale Finder-JSON-/HAR-Referenz. Keine importierten Inhalte ausgeführt."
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
            "Zum Vergleich einen Suchbegriff oder Suchfilter vorbereiten."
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
                "[anonymisiert]",
                "[entfernt]",
                "[suchbegriff]",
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
                native=safe_native.get(name, "Nicht vorhanden"),
                application=safe_own.get(name, "Nicht vorhanden"),
                state=(
                    "Nicht vergleichbar"
                    if missing or has_redacted(native)
                    else (
                        "Gleich"
                        if json.dumps(native, sort_keys=True, ensure_ascii=False)
                        == json.dumps(application, sort_keys=True, ensure_ascii=False)
                        else "Abweichend"
                    )
                ),
                meaning=MEANINGS.get(
                    name, "Bedeutung unbekannt; nicht automatisch übernehmen."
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
            "Überprüfungsbedürftig nach Versionswechsel"
            if mismatch
            else "Parametervergleich; kein Nachweis der Filterwirkung"
        ),
        completeness="Unbestätigt. API-total und native Dateikategorie nicht gleichsetzen.",
        native_schema=schema(reference.params),
        application_schema=schema(own),
    )
