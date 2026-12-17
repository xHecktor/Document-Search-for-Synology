"""Paired, bounded live filter checks. Raw witnesses exist only in worker memory."""

from datetime import datetime, timedelta
from dataclasses import replace
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
import json
import re
import secrets
import time

from ..errors import (
    ApiError,
    ConfigurationError,
    SearchError,
    SessionExpired,
    TransportError,
    UserCancelled,
)
from ..search.criteria import FIELDS, encode, operators_for
from ..search.synology import evidence as syntax_evidence, ORIGINAL
from ..search.synology_data import CHOICES, SOURCE_SHA256, SELECTORS
from .native import decode, has_redacted

# Shared with the UI's local fast path (brief 0.12.0, 3.6).
from ..search.local_match import metadata, matches

# Historical validator: new equality complements have independent Spyder
# evidence, not this legacy pair()/matches() implementation's semantics.
TEST_MATRIX = {field: tuple(op for op in operators_for(field) if op not in {"is_not", "not_between"}) for field in FIELDS}
CONFIRMED = "Bestätigt"
CONFLICT = "Widersprüchlich"
UNKNOWN = "Nicht überprüfbar"
# Result proof without a reference comparison (key of the developer report).
NOT_VERIFIED = "not_verified"
REASONS = {
    "matching_anchor_returned": "Passender positiver Referenztreffer gefunden",
    "anchor_not_in_bounded_page": "Positiver Referenztreffer in begrenzter Antwort nicht gefunden",
    "known_anchor_excluded_complete_page": "Referenztreffer bei vollständiger Gegenprobe ausgeschlossen",
    "negative_page_not_proven_complete": "Gegenprobe nicht nachweislich vollständig",
    "metadata_or_identity_counterexample": "Gelieferte Metadaten oder Identität widersprechen der Bedingung",
    "missing_metadata_or_partial_response": "Metadaten fehlen, haben sich geändert oder die Antwort ist unvollständig",
    "transient_error": "Vorübergehender DSM- oder Netzwerkfehler",
    "api_or_protocol_error": "API-Fehler oder nicht auswertbare Protokollantwort",
    "not_started": "Prüfung noch nicht gestartet",

    "no_reference_files_identified": "Keine Referenzdateien eindeutig anhand des NAS-Pfads identifiziert",
    "reference_identification_error": "Dateizuordnung wegen API-/Verbindungsfehler abgebrochen",
    "paired_metadata_identity_evidence": "Positiv-/Negativnachweis anhand Metadaten und Identitäten",
    "see_side_evidence": "Siehe Einzelwerte im Nachweis",
    "no_suitable_known_metadata": "Keine geeigneten vorhandenen Metadaten",
    "group_deselected": "Testgruppe abgewählt",
    "no_selected_fields": "Keine Testgruppe ausgewählt",
    "request_budget": "Anfragelimit erreicht",
    "time_budget": "Zeitlimit erreicht",
    "cancelled": "Abgebrochen",
    "paused_repeated_transient_errors": "Pausiert: wiederholte DSM-/Netzwerkfehler",
    "session_expired": "Sitzung abgelaufen; keine automatische Anmeldung",
    "no_existing_session": "Keine vorhandene DSM-Sitzung",
    "baseline_unavailable": "Ausgangssuche nicht lesbar",
    "baseline_timeout": "Ausgangssuche ohne Antwort im Zeitlimit",
    "baseline_partial": "Ausgangssuche unvollständig",
    "catalog_unavailable": "API-Katalog nicht lesbar",
    "not_executed": "Nicht ausgeführt",
    "interrupted_pair": "Prüfpaar unterbrochen",
    "not_in_open_list": "Nicht in der Liste offener Kombinationen",
    "or_group_confirmed": "ODER liefert beide Anker, UND keinen",
    "or_group_anchor_missing": "ODER-Ergebnis vollständig, aber ohne einen Anker",
    "or_group_and_contains_anchor": "UND-ähnlicher Begriff liefert einen Anker",
    "or_group_incomplete": "Ergebnis nicht nachweislich vollständig",
    "no_discriminating_anchor_pair": "Kein Ankerpaar, das nur A oder nur B erfüllt",
    "or_group_single_condition_failed": "Einzelbedingung liefert ihren Anker schon allein nicht",
    "matching_anchor_missing_complete_response": "Vollständige Antwort ohne den passenden Anker",
    "photo_order_numeric": "Grenzwerte trennen numerisch, nicht als Text",
    "photo_order_text": "Grenzwerte trennen als Text, nicht numerisch",
    "photo_order_ambiguous": "Kein Ergebnis passt eindeutig zu Zahl oder Text",
    "no_discriminating_bound": "Kein Grenzwert, an dem Zahl und Text verschieden trennen",
    "photo_probe_incomplete": "Ergebnis nicht nachweislich vollständig",
    "category_confirmed": "Kategorie liefert die passende Datei, nicht die fremde",
    "category_anchor_missing": "Vollständige Antwort ohne die passende Datei",
    "category_foreign_returned": "Datei außerhalb der Kategorie geliefert",
    "category_incomplete": "Ergebnis nicht nachweislich vollständig",
    "no_category_anchor": "Keine Datei dieser Kategorie mit bekannter Endung",
}

# Candidate encodings for "enthält nicht" (1.2.0). A field clause holding only
# a negation returned no hits live; Lucene answers pure negative queries empty.
# These variants add a positive part. Only measured, never used by the app yet.
NOT_VARIANTS = (
    ("bang", "!{value}"),
    ("wildcard_and_not", "* && !{value}"),
    ("wildcard_space_not", "(* !{value})"),
    ("required_wildcard_minus", "+* -{value}"),
)

# Field pairs for the OR group check (brief 0.12.0, phase 0): text/text,
# date/text and size/extension. Each side uses a live-confirmed own operator.
OR_GROUP_TYPES = (
    (
        "text_text",
        tuple((f, "contains") for f, (label, kind) in FIELDS.items() if kind == "text"),
        tuple((f, "contains") for f, (label, kind) in FIELDS.items() if kind == "text"),
    ),
    (
        "date_text",
        (("SYNOMDContentModificationDate", "exact"), ("SYNOMDFSCreationDate", "exact")),
        tuple((f, "contains") for f, (label, kind) in FIELDS.items() if kind == "text"),
    ),
    (
        "size_extension",
        (("SYNOMDFSSize", "range"),),
        (("SYNOMDExtension", "exact"),),
    ),
)
OR_GROUP_ANCHOR_LIMIT = 40

# Photo special checks (1.3.0). Aperture and exposure are text on the NAS. The
# order check sends public Synology choice values as bounds and compares the
# returned package files with a numeric and a text expectation.
PHOTO_FIELDS = ("SYNOMDAperture", "SYNOMDExposureTimeString")
PHOTO_ORDER_OPERATORS = ("synology_less", "synology_greater")
PHOTO_ORDER_BOUNDS = 3
# Encodings for "enthält" on the exposure time; "/" may start a regex in Lucene.
EXPOSURE_CONTAINS_VARIANTS = (
    ("token", "{token}"),
    ("fraction_raw", "{fraction}"),
    ("fraction_escaped", "{fraction_escaped}"),
    ("fraction_phrase", '"{fraction}"'),
    ("fraction_prefix", "{fraction_escaped}*"),
    ("token_wildcard", "*{token}*"),
)


class StopValidation(Exception):
    def __init__(self, reason):
        self.reason = reason


def identity(row):
    # Use the same logical identity throughout a run; never persist this value.
    value = row.get("SYNOMDSharePath")
    return value if isinstance(value, str) and value.startswith("/") else None


def pair(field, operator, value, absent=None):
    """Build both sides from known metadata; never invent a missing-value negative."""
    kind = FIELDS[field][1]

    def condition(v, end=""):
        return dict(field=field, operator=operator, value=str(v), end=str(end))

    if operator.startswith("synology"):
        return native_pair(field, operator, value, absent)
    if field == "SYNOMDAperture" and isinstance(value, tuple):
        # The NAS stores "f/2.8"; own operators send the number (1.3.0).
        try:
            value = Decimal(value[0].strip().removeprefix("f/").replace(",", "."))
        except (InvalidOperation, AttributeError):
            raise ValueError from None
    if kind in ("number", "size", "identity", "duration") and not isinstance(
        value, Decimal
    ):
        raise ValueError
    if kind == "date":
        day = datetime.fromtimestamp(float(value)).date()
        later, earlier = day + timedelta(days=1), day - timedelta(days=1)
        positive = condition(day, day if operator == "range" else "")
        negative = condition(
            earlier if operator == "atmost" else later,
            later if operator == "range" else "",
        )
    elif kind in ("number", "size", "identity", "duration"):
        positive = condition(
            format(value, "f"), format(value, "f") if operator == "range" else ""
        )
        shifted = value / 2 if operator == "atmost" else value + 1
        if shifted < 0 or shifted > Decimal("1e18"):
            raise ValueError
        negative = condition(
            format(shifted, "f"), format(shifted, "f") if operator == "range" else ""
        )
    else:
        source = value[0]
        if kind == "text" and operator == "contains":
            # Whole tokens as the index sees them: "SYNOCAM_Alpha" stays one word.
            words = [
                w.strip(".-")
                for w in re.findall(r"[^\s,;:/()\[\]{}\"'|&!+]+", source)
                if re.search(r"[^\W_]", w.strip(".-"))
            ]
            if not words:
                raise ValueError
            source = max(words, key=len)
        absent = absent or "sdsnomatch" + secrets.token_hex(10)
        positive = condition(absent if operator == "not" else source)
        negative = condition(source if operator == "not" else absent)
    clauses = encode(positive), encode(negative)
    if not matches(clauses[0], value, kind) or matches(clauses[1], value, kind):
        raise ValueError
    return clauses


def native_pair(field, operator, value, absent):
    """Original syntax, with a known witness on each side of the comparison."""
    selector = SELECTORS[field]

    def condition(v, end=""):
        return dict(field=field, operator=operator, value=str(v), end=str(end))

    if selector == "twindate":
        instant = datetime.fromtimestamp(float(value)).astimezone()
        positive = condition(instant.isoformat(), instant.isoformat())
        later = (instant + timedelta(seconds=2)).isoformat()
        negative = condition(later, later)
    elif selector == "twincombo":
        # Missing/unsupported photographic metadata is not a negative witness.
        if isinstance(value, Decimal) and field == "SYNOMDAperture":
            source = next((v for v in CHOICES[field] if Decimal(v[2:]) == value), None)
        else:
            source = next(
                (
                    v
                    for v in CHOICES[field]
                    if isinstance(value, tuple) and v.strip('"') == value[0].strip('"')
                ),
                None,
            )
        if source is None:
            raise ValueError
        positive = condition(source)
        negative = None
        for alternative in CHOICES[field]:
            candidate = condition(alternative)
            if not matches(encode(candidate), value, FIELDS[field][1]):
                negative = candidate
                break
        if negative is None:
            raise ValueError
    elif isinstance(value, Decimal):
        positive = condition(format(value, "f"))
        shifted = value / 2 if operator == "synology_less" else value * 2 + 2
        if field == "SYNOMDStarRating":
            if str(value) not in CHOICES[field]:
                raise ValueError
            shifted = Decimal(1 if value != 1 else 2)
        negative = condition(format(shifted, "f"))
    else:
        source = value[0]
        positive = condition(
            "type:" + source
            if selector == "combofield" and field == "SYNOMDExtension"
            else source
        )
        negative = condition(
            ("type:" if field == "SYNOMDExtension" else "")
            + (absent or "sdsnomatch" + secrets.token_hex(10))
        )
    clauses = encode(positive), encode(negative)
    if not matches(clauses[0], value, FIELDS[field][1]) or matches(
        clauses[1], value, FIELDS[field][1]
    ):
        raise ValueError
    return clauses


class FilterValidator:
    def __init__(
        self,
        runner,
        *,
        fields=None,
        native_references=(),
        native_source_confirmed=False,
        pagination_pages=1,
        combinations=None,
        or_groups=False,
    ):
        if type(pagination_pages) is not int or not 1 <= pagination_pages <= 20:
            raise ConfigurationError("Ungültiges Seitenlimit.")
        self.mode = "all"
        self.pagination_pages = pagination_pages
        self.query_evidence = {}
        self.count_failures = 0
        self.indicate_unavailable = False
        self.runner = runner
        runner.wire.before_request = self.gate
        self.fields = tuple(FIELDS if fields is None else dict.fromkeys(fields))
        if any(field not in FIELDS for field in self.fields):
            raise ConfigurationError("Unbekanntes NAS-Testfeld.")
        # Optional: only these (field, operator) pairs, e.g. the open ones.
        self.combinations = (
            None if combinations is None else {tuple(c) for c in combinations}
        )
        if self.combinations is not None and any(
            len(c) != 2 or c[1] not in TEST_MATRIX.get(c[0], ())
            for c in self.combinations
        ):
            raise ConfigurationError("Unbekannte Feld-/Operator-Kombination.")
        if type(or_groups) is not bool:
            raise ConfigurationError("Ungültige ODER-Gruppen-Auswahl.")
        self.or_groups = or_groups
        self.references = tuple(native_references)
        self.native_source_confirmed = native_source_confirmed
        self.salt = secrets.token_bytes(32)
        self.absent = "sdsnomatch" + secrets.token_hex(10)
        self.cache = {}
        self.page_states = {}
        self.error_cache = {}
        self.failures = 0
        self.stop_reason = None
        self.baseline_index = None
        self.baseline_count = 0
        self.rows = []
        # Round robin: first cover every field, then the remaining operators.
        for index in range(max(map(len, TEST_MATRIX.values()))):
            for field, operators in TEST_MATRIX.items():
                if index < len(operators):
                    self.rows.append(
                        dict(
                            field=field,
                            label=field,
                            operator=operators[index],
                            operator_family=(
                                "original_synology"
                                if operators[index].startswith("synology")
                                else "application_extension"
                            ),
                            selected=self.chosen(field, operators[index]),
                            attempted=False,
                            status=UNKNOWN,
                            reason=(
                                "not_started"
                                if self.chosen(field, operators[index])
                                else "group_deselected"
                                if field not in self.fields
                                else "not_in_open_list"
                            ),
                            positive=None,
                            negative=None,
                            test_file=None,
                            criteria={},
                            native_syntax="Nicht bestätigt",
                            native_evidence={},
                            syntax_status=syntax_evidence(
                                operators[index], field=field
                            ),
                            original_source_sha256=(
                                SOURCE_SHA256
                                if syntax_evidence(operators[index], field=field)
                                == ORIGINAL
                                else None
                            ),
                            duration_ms=0,
                        )
                    )

        self.rows.sort(key=lambda row: not row["operator"].startswith("synology"))

    def chosen(self, field, operator):
        return field in self.fields and (
            self.combinations is None or (field, operator) in self.combinations
        )

    def token(self, value):
        return hmac.new(
            self.salt, str(value).encode("utf-8"), hashlib.sha256
        ).hexdigest()[:20]

    def gate(self):
        if self.runner.cancelled.is_set():
            raise StopValidation("cancelled")
        terminal = getattr(self.runner.wire, "stop_reason", None)
        if terminal:
            raise StopValidation(terminal)
        if len(self.runner.wire.records) >= 2 and all(
            r.get("dsm_code") == 1600 or r.get("transport_error") == "transient"
            for r in self.runner.wire.records[-2:]
        ):
            raise StopValidation("paused_repeated_transient_errors")
        if self.stop_reason:
            raise StopValidation(self.stop_reason)
        if len(self.runner.wire.records) >= self.runner.wire.maximum:
            raise StopValidation("request_budget")
        if time.monotonic() >= self.runner.wire.deadline:
            raise StopValidation("time_budget")

    def query(self, criteria=(), *, require_end=None):
        self.gate()
        key = json.dumps(criteria, sort_keys=True, ensure_ascii=False)
        if key in self.cache and (not require_end or self.query_evidence[key].get("observed_end")
                                 or not self.can_extend(key)):
            return self.cache[key], True
        if len(self.runner.wire.records) >= self.runner.wire.maximum:
            raise StopValidation("request_budget")
        page, raw, request_index = self.fetch_pages(criteria, key, require_end=require_end)
        compact = self.compact(
            raw,
            (
                set(FIELDS)
                if not criteria
                else {
                    item["field"]
                    for c in criteria
                    for item in c.get("compound", (c,))
                }
            ),
        )
        page = replace(page, hits=())
        self.cache[key] = (page, compact, request_index)
        self.failures = 0
        return self.cache[key], False

    def compact(self, raw, fields):
        compact = []
        for hit in raw:
            path = identity(hit)
            evidence = {
                "SYNOMDSharePath": "/witness/" + self.token(path) if path else None,
                "SYNOMDIsDir": hit.get("SYNOMDIsDir"),
                "readable": hit.get("readable", True),
            }
            for field in fields:
                value = hit.get(field)
                values = value if isinstance(value, list) else [value]
                if len(values) <= 20 and all(
                    type(v) in (str, int, float) and len(str(v)) <= 512 for v in values
                ):
                    evidence[field] = value
            compact.append(evidence)
        return compact

    def can_extend(self, key):
        state = self.page_states.get(key)
        if not state or state["partial"] or state["observed_end"]:
            return False
        # The one-page default permits one end probe for a SHORT page only.
        limit = max(self.pagination_pages, 2 if 0 < len(state["rows"]) < 100 else 1)
        return len(state["totals"]) < limit

    def fetch_pages(self, criteria, key, *, require_end=None):
        """Shared bounded end proof; cached first pages can be extended in place.

        require_end=False is a positive witness lookup; True requests exclusion
        evidence. None preserves the ambiguity probe for other diagnostic users.
        Raw identities stay in this worker's memory and never enter reports.
        """
        from ..api.client import INDICATE_API

        clauses = [{"field": "SYNOMDIsDir", "value": "n"}, *criteria]
        state = self.page_states.get(key)
        if state is None:
            query_id = secrets.token_hex(16)
            page, raw = self.runner.search(criteria=clauses, mode=self.mode,
                                           size=100, query_id=query_id)
            state = dict(page=page, rows=list(raw), totals=[page.total],
                         query_id=query_id, request_index=len(self.runner.wire.records)-1,
                         partial=bool(page.server_has_error or page.unavailable_count),
                         observed_end=not raw and not page.server_has_error and not page.unavailable_count,
                         counts=None, count_error=None, duplicate=False)
            self.page_states[key] = state
            self.measure_pages(key, state)
            if INDICATE_API in self.runner.catalog and not self.indicate_unavailable:
                try:
                    state["counts"] = self.runner.client.indicate(
                        self.runner.keyword, mode=self.mode, criteria=clauses).to_dict()
                    self.count_failures = 0
                except SessionExpired:
                    raise
                except SearchError as error:
                    state["count_error"] = getattr(error, "code", None) or "unavailable"
                    transient = (isinstance(error, ApiError) and error.code == 1600) or (
                        isinstance(error, TransportError) and error.retryable)
                    self.count_failures = self.count_failures + 1 if transient else 0
                    if self.count_failures >= 2:
                        self.stop_reason = "paused_repeated_transient_errors"
                    if getattr(error, "code", None) in (102, 103, 104):
                        self.indicate_unavailable = True
        page = state["page"]
        short = 0 < len(state["rows"]) < 100
        probe = short and (require_end is True or
                          (require_end is None and page.total != len(state["rows"])))
        limit = max(self.pagination_pages, 2 if probe else 1)
        try:
            while len(state["totals"]) < limit and not state["observed_end"] and not state["partial"]:
                self.gate()
                next_page, batch = self.runner.search(
                    criteria=clauses, mode=self.mode, size=100,
                    offset=len(state["rows"]), query_id=state["query_id"],
                    serial=len(state["totals"]))
                state["totals"].append(next_page.total)
                state["partial"] |= bool(next_page.server_has_error or next_page.unavailable_count)
                if not batch:
                    state["observed_end"] = not state["partial"]
                    break
                old_ids = {identity(h) for h in state["rows"] if isinstance(h, dict)}
                ids = [identity(h) if isinstance(h, dict) else None for h in batch]
                state["duplicate"] |= len(set(ids)) != len(ids) or any(i in old_ids for i in ids)
                state["rows"].extend(batch)
                if state["duplicate"] or not all(ids):
                    state["partial"] = True
        finally:
            self.measure_pages(key, state)
        e = self.query_evidence[key]
        return replace(page, server_has_error=bool(state["partial"] or e["duplicate_page"]
                       or not e["identities_valid"] or e["totals_changed"])), state["rows"], state["request_index"]

    def measure_pages(self, key, state):
        ids = [identity(h) if isinstance(h, dict) else None for h in state["rows"]]
        unique = len(set(ids) - {None})
        valid = all(ids)
        duplicate = bool(state["duplicate"] or unique != len(ids))
        changed = len(set(state["totals"])) > 1
        counts = state["counts"]
        agrees = counts["file"] == unique if counts is not None else None
        complete = bool(state["observed_end"] and not state["partial"] and not duplicate
                        and not changed and valid and unique == len(ids)
                        and (agrees if counts is not None else all(t == unique for t in state["totals"])))
        self.query_evidence[key] = dict(search_totals=list(state["totals"]), indicate=counts,
            indicate_error=state["count_error"], observed_end=state["observed_end"], complete=complete,
            unique_hits=unique, duplicate_page=duplicate, partial=bool(state["partial"]),
            totals_changed=changed, identities_valid=valid, pages=len(state["totals"]),
            native_count_agrees=agrees)

    def prepare(self):
        pass

    def baseline_witnesses(self):
        (page, raw, self.baseline_index), _cached = self.query()
        self.baseline_count = len(raw)
        if page.server_has_error or page.unavailable_count:
            raise StopValidation("baseline_partial")
        return [
            h
            for h in raw
            if isinstance(h, dict)
            and identity(h)
            and h.get("SYNOMDIsDir") in (False, 0, "n", "false", "0")
            and h.get("readable", True) in (True, 1, "true", "y")
        ]

    def reuse_row(self, row):
        return False

    def sanitized_clause(self, clause):
        value = clause["value"]
        marker = "<WERT:" + self.token(value) + ">"
        if value.startswith("["):
            low, high = value[1:-1].split(" TO ")
            expression = f"[{'*' if low == '*' else marker+'-VON'} TO {'*' if high == '*' else marker+'-BIS'}]"
        else:
            negation = value.startswith("!") or value.startswith("* && !")
            wildcard = not negation and value.startswith("*") and value.endswith("*")
            expression = ("* && !" if value.startswith("* && !") else "!" if negation else "") + (
                f'"{marker}"' if '"' in value else f"*{marker}*" if wildcard else marker
            )
        return dict(
            field=clause["field"],
            value=expression,
            units={
                "date": "epoch_seconds_local_calendar_day",
                "size": "bytes",
                "duration": "seconds",
            }.get(FIELDS[clause["field"]][1], FIELDS[clause["field"]][1]),
        )

    def native(self, clauses):
        evidence = {}
        versions = self.runner.report
        for side, clause in zip(("positive", "negative"), clauses):
            matches_native = []
            for ref in self.references:
                if (
                    not self.native_source_confirmed
                    or decode(ref.params.get("version", 1)) != 1
                ):
                    continue
                if any(
                    not versions.get(key)
                    or versions[key] == "unbekannt"
                    or ref.reference.get(key) != versions[key]
                    for key in ("dsm_version", "package_version")
                ):
                    continue
                native = ref.params.get("criteria_list")
                if not isinstance(native, list) or has_redacted(native):
                    continue
                if any(item == clause for item in native):
                    matches_native.append(ref.fingerprint)
            evidence[side] = matches_native
        return evidence

    def side(self, field, clause, anchor, *, positive):
        error_key = json.dumps(clause, sort_keys=True, ensure_ascii=False)
        self.gate()
        if error_key in self.error_cache:
            return dict(self.error_cache[error_key], cached=True)
        before = len(self.runner.wire.records)
        try:
            (page, raw, request_index), cached = self.query((clause,), require_end=not positive)
            parsed = []
            observations = []
            invalid = 0
            anchor_seen = False
            anchor_stable = False
            exclusion = clause["value"].startswith(("!", "* && !"))
            absent = 0
            for hit in raw:
                if not isinstance(hit, dict) or not identity(hit):
                    invalid += 1
                    continue
                anchor_seen |= identity(hit) == identity(anchor)
                try:
                    actual = metadata(hit, field)
                    if identity(hit) == identity(anchor):
                        anchor_stable = actual == metadata(anchor, field)
                    matched = matches(clause, actual, FIELDS[field][1])
                    parsed.append(matched)
                    observations.append(
                        dict(
                            identity=self.token(identity(hit)),
                            value_token=self.token(actual),
                            matches=matched,
                            is_anchor=identity(hit) == identity(anchor),
                        )
                    )
                except (
                    ValueError,
                    InvalidOperation,
                    OverflowError,
                    OSError,
                    ZeroDivisionError,
                ):
                    # An exclusion also returns files without any value in the
                    # field (live 18.10.2026); that is its meaning, not doubt.
                    if exclusion and hit.get(field) in (None, "", []):
                        absent += 1
                    else:
                        invalid += 1
            query_key = json.dumps((clause,), sort_keys=True, ensure_ascii=False)
            measurement = self.query_evidence.get(query_key, {})
            complete = bool(measurement.get("complete"))
            # A returned known nonmatching anchor is always a counterexample,
            # including when its metadata has disappeared from this response.
            if False in parsed:
                passed, reason = False, "metadata_or_identity_counterexample"
            elif (
                invalid
                or (anchor_seen and not anchor_stable)
                or page.server_has_error
                or page.unavailable_count
            ):
                passed, reason = None, "missing_metadata_or_partial_response"
            elif positive:
                # A complete answer without the known matching file is a
                # counterexample, not a page limit (live 17.10.2026: "enthält
                # nicht" returned 0 hits although matching files exist).
                passed, reason = (
                    (True, "matching_anchor_returned")
                    if anchor_seen
                    else (False, "matching_anchor_missing_complete_response")
                    if complete
                    else (None, "anchor_not_in_bounded_page")
                )
            else:
                passed, reason = (
                    (True, "known_anchor_excluded_complete_page")
                    if complete
                    else (None, "negative_page_not_proven_complete")
                )
            record = self.runner.wire.records[request_index]
            return dict(
                passed=passed,
                reason=reason,
                anchor_returned=anchor_seen,
                anchor_unchanged=anchor_stable,
                metadata_observations=observations,
                hits=len(raw),
                total=page.total,
                checked_values=len(parsed),
                missing_values=invalid,
                absent_values=absent,
                response_complete=complete,
                count_evidence=measurement,
                duration_ms=sum(r["duration_ms"] for r in self.runner.wire.records[before:]),
                request_count=len(self.runner.wire.records) - before,
                api_error=None,
                request_index=request_index,
                cached=cached,
                identities=[
                    self.token(identity(h))
                    for h in raw
                    if isinstance(h, dict) and identity(h)
                ],
            )
        except (StopValidation, UserCancelled) as error:
            reason = getattr(error, "reason", "cancelled")
            self.stop_reason = reason
            key = json.dumps((clause,), sort_keys=True, ensure_ascii=False)
            counts = self.query_evidence.get(key, {})
            return dict(passed=None, reason=reason, response_complete=False,
                        count_evidence=counts, total=(counts.get("search_totals") or [0])[0],
                        hits=counts.get("unique_hits", 0), api_error=None,
                        request_count=len(self.runner.wire.records)-before,
                        duration_ms=sum(r["duration_ms"] for r in self.runner.wire.records[before:]))
        except SessionExpired as error:
            self.stop_reason = "session_expired"
            return dict(passed=None, reason="session_expired", api_error=error.code,
                        response_complete=False, count_evidence=self.query_evidence.get(json.dumps((clause,), sort_keys=True, ensure_ascii=False), {}))
        except (SearchError, ValueError, OSError, TypeError) as error:
            transient = (isinstance(error, ApiError) and error.code == 1600) or (
                isinstance(error, TransportError) and error.retryable
            )
            self.failures = self.failures + 1 if transient else 0
            if self.failures >= 2:
                self.stop_reason = "paused_repeated_transient_errors"
            # Never export arbitrary exception/server text.
            records = self.runner.wire.records[before:]
            result = dict(
                passed=None,
                reason="transient_error" if transient else "api_or_protocol_error",
                api_error=getattr(error, "code", None),
                duration_ms=sum(r["duration_ms"] for r in records),
                request_index=before if records else None,
                cached=False,
                response_complete=False,
                count_evidence=self.query_evidence.get(json.dumps((clause,), sort_keys=True, ensure_ascii=False), {}),
            )
            self.error_cache[error_key] = result
            return result

    def or_group(self, name, firsts, seconds, anchors):
        """One OR group A || B with anchors a (only A) and b (only B).

        Expectation: the compound result contains a and b; the AND variant
        (two separate criteria) contains neither. Only counts and tokens leave
        this method, never values or paths.
        """
        row = dict(id="or_group:" + name, type=name, status=UNKNOWN)

        def value(hit, field):
            try:
                return metadata(hit, field)
            except (ValueError, InvalidOperation, OverflowError, OSError):
                return None

        chosen = None
        candidates = anchors[:OR_GROUP_ANCHOR_LIMIT]
        for (field_a, op_a) in firsts:
            for (field_b, op_b) in seconds:
                if field_a == field_b or chosen:
                    continue
                for a in candidates:
                    va = value(a, field_a)
                    if va is None or chosen:
                        continue
                    try:
                        clause_a = pair(field_a, op_a, va, self.absent)[0]
                    except (ConfigurationError, ValueError, InvalidOperation):
                        continue
                    for b in candidates:
                        if identity(b) == identity(a):
                            continue
                        vb, va_b, vb_a = (
                            value(b, field_b),
                            value(b, field_a),
                            value(a, field_b),
                        )
                        if None in (vb, va_b, vb_a):
                            continue
                        try:
                            clause_b = pair(field_b, op_b, vb, self.absent)[0]
                            discriminating = not matches(
                                clause_a, va_b, FIELDS[field_a][1]
                            ) and not matches(clause_b, vb_a, FIELDS[field_b][1])
                        except (ConfigurationError, ValueError, InvalidOperation):
                            continue
                        if discriminating:
                            chosen = (field_a, op_a, clause_a, a), (
                                field_b,
                                op_b,
                                clause_b,
                                b,
                            )
                            break
        if chosen is None:
            row["reason"] = "no_discriminating_anchor_pair"
            return row
        (field_a, op_a, clause_a, a), (field_b, op_b, clause_b, b) = chosen
        row.update(
            fields=[field_a, field_b],
            operators=[op_a, op_b],
            criteria=[self.sanitized_clause(clause_a), self.sanitized_clause(clause_b)],
            anchors=[self.token(identity(a)), self.token(identity(b))],
        )
        wanted = {identity(a), identity(b)}
        results = {}
        for side, criteria, own in (
            ("a_alone", (clause_a,), identity(a)),
            ("b_alone", (clause_b,), identity(b)),
        ):
            (page, raw, request_index), cached = self.query(criteria)
            key = json.dumps(criteria, sort_keys=True, ensure_ascii=False)
            results[side] = dict(
                partial=bool(page.server_has_error or page.unavailable_count),
                own_anchor_returned=own in {identity(h) for h in raw if isinstance(h, dict)},
                hits=len(raw),
                complete=bool(self.query_evidence.get(key, {}).get("complete")),
                request_index=request_index,
            )
        for side, criteria in (
            ("or", ({"compound": [clause_a, clause_b]},)),
            ("and", (clause_a, clause_b)),
        ):
            (page, raw, request_index), cached = self.query(criteria)
            key = json.dumps(criteria, sort_keys=True, ensure_ascii=False)
            found = wanted & {identity(h) for h in raw if isinstance(h, dict)}
            results[side] = dict(
                a_returned=identity(a) in found,
                b_returned=identity(b) in found,
                anchors_returned=len(found),
                hits=len(raw),
                complete=bool(self.query_evidence.get(key, {}).get("complete")),
                partial=bool(page.server_has_error or page.unavailable_count),
                request_index=request_index,
                cached=cached,
            )
        row.update(results)
        single_failed = any(
            not results[side]["own_anchor_returned"] and results[side]["complete"]
            for side in ("a_alone", "b_alone")
        )
        if single_failed and results["or"]["anchors_returned"] < 2:
            # The OR cannot return what a single condition never finds.
            row.update(status=UNKNOWN, reason="or_group_single_condition_failed")
        elif results["and"]["anchors_returned"]:
            row.update(status=CONFLICT, reason="or_group_and_contains_anchor")
        elif results["or"]["anchors_returned"] == 2 and results["and"]["complete"] and not any(r.get("partial") for r in results.values()):
            row.update(status=CONFIRMED, reason="or_group_confirmed")
        elif results["or"]["anchors_returned"] < 2 and results["or"]["complete"]:
            row.update(status=CONFLICT, reason="or_group_anchor_missing")
        else:
            row["reason"] = "or_group_incomplete"
        return row

    def not_variants(self, anchors):
        """Which encoding of "enthält nicht" returns a matching file (1.2.0)."""
        from ..search.query import literal

        rows = self.runner.report.setdefault("not_variants", [])
        choice = None
        for field, (label, kind) in FIELDS.items():
            if kind != "text" or choice:
                continue
            for hit in anchors:
                try:
                    value = metadata(hit, field)
                    clause = pair(field, "contains", value, self.absent)[0]
                except (ConfigurationError, ValueError, InvalidOperation):
                    continue
                choice = field, hit, clause["value"]
                break
        if choice is None:
            rows.append(dict(status=UNKNOWN, reason="no_suitable_known_metadata"))
            return
        field, anchor, word = choice
        for name, template in NOT_VARIANTS:
            self.gate()
            row = dict(id="not_variant:" + name, field=field, variant=name, template=template)
            for side, inner in (("positive", literal(self.absent)), ("negative", word)):
                clause = {"field": field, "value": template.format(value=inner)}
                try:
                    (page, raw, request_index), cached = self.query((clause,))
                except (SearchError, ValueError) as error:
                    row[side] = dict(api_error=getattr(error, "code", None) or "rejected")
                    continue
                key = json.dumps((clause,), sort_keys=True, ensure_ascii=False)
                row[side] = dict(
                    anchor_returned=identity(anchor)
                    in {identity(h) for h in raw if isinstance(h, dict)},
                    hits=len(raw),
                    partial=bool(page.server_has_error or page.unavailable_count),
                    complete=bool(self.query_evidence.get(key, {}).get("complete")),
                    request_index=request_index,
                )
            positive, negative = row.get("positive", {}), row.get("negative", {})
            if positive.get("anchor_returned") and not positive.get("partial") and negative.get("complete") and not negative.get("anchor_returned"):
                row["status"] = CONFIRMED
            elif positive.get("complete") and positive.get("anchor_returned") is False:
                row["status"] = CONFLICT
            else:
                row["status"] = UNKNOWN
            rows.append(row)

    def photo_values(self, anchors, field):
        """Identity and plain text value of anchors that carry the field."""
        values = {}
        for hit in anchors:
            try:
                value = metadata(hit, field)
            except (ValueError, InvalidOperation, OverflowError, OSError):
                continue
            if isinstance(value, tuple) and len(value) == 1:
                values[identity(hit)] = value[0]
        return values

    def photo_probe_query(self, clause):
        """Returned identities and completeness for one clause; never values."""
        try:
            (page, raw, request_index), cached = self.query((clause,))
        except UserCancelled:
            raise StopValidation("cancelled") from None
        except SessionExpired:
            self.stop_reason = "session_expired"
            raise StopValidation("session_expired") from None
        key = json.dumps((clause,), sort_keys=True, ensure_ascii=False)
        measured = self.query_evidence.get(key, {})
        complete = (
            bool(measured.get("complete"))
            if self.pagination_pages > 1 or measured.get("indicate") is not None
            else not page.server_has_error
            and not page.unavailable_count
            and len(raw) < 100
            and page.total == len(raw)
        )
        returned = {identity(h) for h in raw if isinstance(h, dict) and identity(h)}
        return returned, complete, request_index

    def photo_order(self, anchors):
        """Do "kleiner"/"größer" separate by number or by text? (1.3.0)"""
        from fractions import Fraction

        def number(text):
            text = text.strip().strip('"').strip().removesuffix("sec.").strip()
            return Fraction(text.removeprefix("f/").replace(",", "."))

        def plain(text):
            return text.strip().strip('"').strip().casefold()

        rows = []
        for field in PHOTO_FIELDS:
            values = self.photo_values(anchors, field)
            usable = {}
            for key, value in values.items():
                try:
                    usable[key] = (number(value), plain(value))
                except (ValueError, ZeroDivisionError):
                    continue
            for operator in PHOTO_ORDER_OPERATORS:
                if not self.chosen(field, operator):
                    continue
                self.gate()
                row = dict(
                    id="photo_order:" + field + ":" + operator,
                    field=field,
                    operator=operator,
                    valued_files=len(usable),
                    bounds=[],
                    status=UNKNOWN,
                )

                def expected(bound, numeric, inclusive):
                    target = number(bound) if numeric else plain(bound)
                    chosen = set()
                    for key, (n, t) in usable.items():
                        v = n if numeric else t
                        if operator == "synology_less":
                            hit = v <= target if inclusive else v < target
                        else:
                            hit = v >= target if inclusive else v > target
                        if hit:
                            chosen.add(key)
                    return chosen

                hypotheses = (
                    ("number_inclusive", True, True),
                    ("number_exclusive", True, False),
                    ("text_inclusive", False, True),
                    ("text_exclusive", False, False),
                )
                discriminating = []
                for bound in CHOICES[field]:
                    sets = {name: expected(bound, n, i) for name, n, i in hypotheses}
                    numeric = (sets["number_inclusive"], sets["number_exclusive"])
                    text = (sets["text_inclusive"], sets["text_exclusive"])
                    if not set(map(frozenset, numeric)) & set(map(frozenset, text)):
                        discriminating.append((bound, sets))
                if not discriminating:
                    row["reason"] = "no_discriminating_bound"
                    rows.append(row)
                    continue
                consistent = {name for name, n, i in hypotheses}
                incomplete = False
                for bound, sets in discriminating[:PHOTO_ORDER_BOUNDS]:
                    clause = encode(
                        dict(field=field, operator=operator, value=bound, end="")
                    )
                    try:
                        returned, complete, request_index = self.photo_probe_query(
                            clause
                        )
                    except (SearchError, ValueError) as error:
                        row["bounds"].append(
                            dict(bound=bound, api_error=getattr(error, "code", None) or "rejected")
                        )
                        incomplete = True
                        continue
                    in_package = returned & set(usable)
                    fits = sorted(name for name, chosen in sets.items() if chosen == in_package)
                    row["bounds"].append(
                        dict(
                            bound=bound,
                            expected={name: len(chosen) for name, chosen in sets.items()},
                            returned_valued=len(in_package),
                            returned_other=len(returned - set(usable)),
                            complete=complete,
                            fits=fits,
                            request_index=request_index,
                        )
                    )
                    if complete:
                        consistent &= set(fits)
                    else:
                        incomplete = True
                numeric = {c for c in consistent if c.startswith("number")}
                text = {c for c in consistent if c.startswith("text")}
                row["consistent"] = sorted(consistent)
                if incomplete and not consistent:
                    row["reason"] = "photo_probe_incomplete"
                elif numeric and not text and not incomplete:
                    row.update(status=CONFIRMED, reason="photo_order_numeric")
                elif text and not numeric and not incomplete:
                    row.update(status=CONFLICT, reason="photo_order_text")
                else:
                    row["reason"] = (
                        "photo_probe_incomplete" if incomplete else "photo_order_ambiguous"
                    )
                rows.append(row)
        return rows

    def exposure_contains(self, anchors):
        """Which encoding finds part of an exposure time like "1/125"? (1.3.0)"""
        from ..search.query import literal

        field = "SYNOMDExposureTimeString"
        rows = []
        if not self.chosen(field, "contains"):
            return rows
        values = self.photo_values(anchors, field)
        # Prefer a fraction: the "/" is the suspected cause.
        ordered = sorted(values.items(), key=lambda item: "/" not in item[1])
        choice = None
        for key, value in ordered:
            text = value.strip().strip('"').strip()
            fraction = re.search(r"\d+/\d+", text) or re.search(r"\d+", text)
            if fraction:
                choice = key, text, fraction.group(0)
                break
        if choice is None:
            rows.append(dict(id="exposure_contains", status=UNKNOWN, reason="no_suitable_known_metadata"))
            return rows
        anchor, text, fraction = choice
        token = max(re.findall(r"\d+", fraction), key=len)

        def filled(template, part, whole):
            return template.format(
                token=literal(part),
                fraction=whole,
                fraction_escaped=literal(whole).replace("/", "\\/"),
            )

        for name, template in EXPOSURE_CONTAINS_VARIANTS:
            self.gate()
            row = dict(
                id="exposure_contains:" + name,
                field=field,
                variant=name,
                template=template,
                anchor_has_fraction="/" in fraction,
            )
            for side, part, whole in (
                ("positive", token, fraction),
                ("negative", self.absent, self.absent),
            ):
                clause = {"field": field, "value": filled(template, part, whole)}
                try:
                    returned, complete, request_index = self.photo_probe_query(clause)
                except (SearchError, ValueError) as error:
                    row[side] = dict(api_error=getattr(error, "code", None) or "rejected")
                    continue
                unexpected = sum(
                    1
                    for key in returned & set(values)
                    if side == "negative" or fraction not in values[key]
                )
                row[side] = dict(
                    anchor_returned=anchor in returned,
                    hits=len(returned),
                    valued_without_part=unexpected,
                    complete=complete,
                    request_index=request_index,
                )
            positive, negative = row.get("positive", {}), row.get("negative", {})
            if (
                positive.get("anchor_returned")
                and negative.get("complete")
                and not negative.get("anchor_returned")
            ):
                row["status"] = CONFIRMED
            elif positive.get("complete") and positive.get("anchor_returned") is False:
                row["status"] = CONFLICT
            else:
                row["status"] = UNKNOWN
            rows.append(row)
        return rows

    def category_checks(self, anchors):
        """Each Synology category as value of "Dateityp" (round 2, 3.5 and 6).

        Until 0.12.0 the filter test sent only one ending (type:pdf) for the
        Synology operator. Here every category gets a positive file (ending in
        Synology's list) and a negative file (ending outside), both from the
        same run; only counts and tokens leave this method.
        """
        from ..search.synology_data import CATEGORIES as NATIVE

        def ending(hit):
            try:
                value = metadata(hit, "SYNOMDExtension")
            except (ValueError, InvalidOperation):
                return None
            return value[0] if value else None

        rows = []
        for category, endings in NATIVE.items():
            self.gate()
            members = set(endings)
            inside = next((h for h in anchors if ending(h) in members), None)
            outside = next(
                (h for h in anchors if ending(h) and ending(h) not in members), None
            )
            row = dict(id="category:" + category, category=category, endings=len(endings))
            if inside is None or outside is None:
                row.update(status=UNKNOWN, reason="no_category_anchor")
                rows.append(row)
                continue
            clause = encode(
                dict(field="SYNOMDExtension", operator="synology", value=category, end="")
            )
            returned, complete, request_index = self.photo_probe_query(clause)
            row.update(
                inside_returned=identity(inside) in returned,
                outside_returned=identity(outside) in returned,
                hits=len(returned),
                complete=complete,
                request_index=request_index,
                anchors=[self.token(identity(inside)), self.token(identity(outside))],
            )
            if row["outside_returned"]:
                row.update(status=CONFLICT, reason="category_foreign_returned")
            elif row["inside_returned"] and complete:
                row.update(status=CONFIRMED, reason="category_confirmed")
            elif complete:
                row.update(status=CONFLICT, reason="category_anchor_missing")
            else:
                row.update(status=UNKNOWN, reason="category_incomplete")
            rows.append(row)
        for row in rows:
            row["explanation"] = REASONS.get(row["reason"], row["reason"])
        self.runner.report["category_checks"] = rows
        return rows

    def run_photo_probes(self, anchors):
        report = self.runner.report.setdefault(
            "photo_probes", dict(order=[], exposure_contains=[])
        )
        self.runner.progress(0, 0, "photo_probes", "{}")
        report["order"].extend(self.photo_order(anchors))
        report["exposure_contains"].extend(self.exposure_contains(anchors))
        for row in report["order"] + report["exposure_contains"]:
            if row.get("reason"):
                if not row.get("reused_from"):
                    row["duration_ms"] = sum((row.get(side) or {}).get("duration_ms", 0) for side in ("positive", "negative"))
                row["explanation"] = REASONS.get(row["reason"], row["reason"])

    def wants_photo_probes(self):
        return any(
            self.chosen(field, operator)
            for field in PHOTO_FIELDS
            for operator in PHOTO_ORDER_OPERATORS
        ) or self.chosen("SYNOMDExposureTimeString", "contains")

    def run_or_groups(self, anchors):
        rows = self.runner.report.setdefault("or_group_validation", [])
        for name, firsts, seconds in OR_GROUP_TYPES:
            self.gate()
            self.runner.progress(0, 0, "or_group:" + name, "{}")
            row = self.or_group(name, firsts, seconds, anchors)
            row["explanation"] = REASONS.get(row.get("reason"), row.get("reason"))
            rows.append(row)

    def progress(self, index, field):
        counts = {
            "passed": sum(r["status"] == CONFIRMED for r in self.rows),
            "failed": sum(r["status"] == CONFLICT for r in self.rows),
            "inconclusive": sum(
                r["selected"]
                and r["reason"] != "not_started"
                and r["status"] == UNKNOWN
                for r in self.rows
            ),
        }
        self.runner.progress(
            index,
            sum(r["selected"] for r in self.rows),
            "filter:" + field,
            json.dumps(counts),
        )

    def run(self):
        runner = self.runner
        started = time.monotonic()
        selected_rows = [row for row in self.rows if row["selected"]]
        try:
            self.gate()
            if not self.fields or not (selected_rows or self.or_groups):
                raise StopValidation("no_selected_fields")
            if not runner.client.session:
                raise StopValidation("no_existing_session")
            runner.run(("catalog", "versions"))
            self.gate()
            if not runner.catalog:
                raise StopValidation("catalog_unavailable")
            self.prepare()
            try:
                anchors = self.baseline_witnesses()
            except UserCancelled:
                raise StopValidation("cancelled") from None
            except SearchError as error:
                timed_out = (
                    isinstance(error, TransportError)
                    and getattr(error, "kind", None) == "timeout"
                )
                raise StopValidation(
                    "baseline_timeout" if timed_out else "baseline_unavailable"
                ) from None
            for index, row in enumerate(selected_rows):
                self.gate()
                if self.reuse_row(row):
                    self.progress(index + 1, row["field"])
                    continue
                row["attempted"] = True
                field, operator = row["field"], row["operator"]
                self.progress(index, field)
                chosen = None
                for hit in anchors:
                    try:
                        clauses = pair(
                            field, operator, metadata(hit, field), self.absent
                        )
                        chosen = hit, clauses
                        break
                    except (
                        ConfigurationError,
                        ValueError,
                        InvalidOperation,
                        OverflowError,
                        OSError,
                    ):
                        continue
                if chosen is None:
                    row["reason"] = "no_suitable_known_metadata"
                    self.progress(index + 1, field)
                    continue
                anchor, clauses = chosen
                row["test_file"] = self.token(identity(anchor))
                row["baseline_value_token"] = self.token(metadata(anchor, field))
                row["criteria"] = {
                    side: self.sanitized_clause(clause)
                    for side, clause in zip(("positive", "negative"), clauses)
                }
                evidence = self.native(clauses)
                row["native_evidence"] = evidence
                if all(evidence.values()):
                    row["native_syntax"] = CONFIRMED
                start = time.monotonic()
                row["positive"] = self.side(field, clauses[0], anchor, positive=True)
                row["negative"] = self.side(field, clauses[1], anchor, positive=False)
                outcomes = [row[side]["passed"] for side in ("positive", "negative")]
                row["status"] = (
                    CONFLICT
                    if False in outcomes
                    else CONFIRMED if all(v is True for v in outcomes) else UNKNOWN
                )
                row["reason"] = (
                    "paired_metadata_identity_evidence"
                    if row["status"] == CONFIRMED
                    else "see_side_evidence"
                )
                row["syntax_status"] = (
                    "Original-Synology-Syntax nachgewiesen"
                    if all(evidence.values())
                    else syntax_evidence(
                        operator, row["status"] == CONFIRMED, field=field
                    )
                )
                row["syntax_proof"] = dict(
                    status=row["syntax_status"],
                    source_sha256=row["original_source_sha256"],
                )
                row["effect_proof"] = dict(
                    status=row["status"],
                    positive=row["positive"]["passed"],
                    negative=row["negative"]["passed"],
                )
                row["result_proof"] = {
                    side: dict(
                        counts=(row[side] or {}).get("count_evidence", {}),
                        identities=(row[side] or {}).get(
                            "reference_identity_comparison", {}
                        ),
                    )
                    for side in ("positive", "negative")
                }
                row["duration_ms"] = round((time.monotonic() - start) * 1000)
                self.progress(index + 1, field)
            if self.wants_photo_probes():
                self.run_photo_probes(anchors)
            if self.chosen("SYNOMDExtension", "synology"):
                self.category_checks(anchors)
            if self.or_groups:
                self.run_or_groups(anchors)
                self.not_variants(anchors)
        except StopValidation as stop:
            self.stop_reason = stop.reason
        except UserCancelled:
            self.stop_reason = "cancelled"
        finally:
            for row in self.rows:
                if row["selected"] and row["reason"] == "not_started":
                    row["reason"] = self.stop_reason or "not_executed"
                if any(
                    (row[side] or {}).get("passed") is False
                    for side in ("positive", "negative")
                ):
                    row["status"] = CONFLICT
                if row["positive"] and row["negative"] is None:
                    row["reason"] = self.stop_reason or "interrupted_pair"
                row.setdefault(
                    "syntax_proof",
                    dict(
                        status=row["syntax_status"],
                        source_sha256=row["original_source_sha256"],
                    ),
                )
                row.setdefault("effect_proof", dict(status=row["status"]))
                row.setdefault("result_proof", dict(status=NOT_VERIFIED))
                if not row.get("reused_from"):
                    row["duration_ms"] = sum((row.get(side) or {}).get("duration_ms", 0) for side in ("positive", "negative"))
                row["explanation"] = REASONS.get(row["reason"], row["reason"])
                if row["selected"]:
                    runner.report["tests"].append(
                        dict(
                            id="filter:" + row["field"] + ":" + row["operator"],
                            label=" / ".join((row["label"], row["operator"])),
                            status={
                                CONFIRMED: "passed",
                                CONFLICT: "failed",
                                UNKNOWN: "inconclusive",
                            }[row["status"]],
                            message=row["explanation"],
                            duration_ms=row["duration_ms"],
                            plausibility="paired_metadata_identity",
                            requests=[],
                            schemas=[],
                        )
                    )
            counts = {
                status: sum(r["status"] == status and r["selected"] for r in self.rows)
                for status in (CONFIRMED, CONFLICT, UNKNOWN)
            }
            runner.report["filter_validation"] = dict(
                format_version=1,
                rows=self.rows,
                summary=counts,
                baseline_request_index=self.baseline_index,
                baseline_sample_count=self.baseline_count,
                total_fields=len(FIELDS),
                selected_fields=len(self.fields),
                operator_combinations=len(self.rows),
                selected_combinations=len(selected_rows),
                only_listed_combinations=self.combinations is not None,
                or_groups=runner.report.get("or_group_validation", []),
                not_variants=runner.report.get("not_variants", []),
                photo_probes=runner.report.get("photo_probes", {}),
                category_checks=runner.report.get("category_checks", []),
                stop_reason=self.stop_reason,
                paused=self.stop_reason == "paused_repeated_transient_errors",
                attempted_combinations=sum(r["attempted"] for r in self.rows),
                completed_combinations=sum(
                    r["reason"] == "no_suitable_known_metadata"
                    or (r["positive"] is not None and r["negative"] is not None)
                    for r in self.rows
                ),
                maximum_seconds=runner.report["budget"]["seconds"],
                duration_ms=round((time.monotonic() - started) * 1000),
                request_count=len(runner.wire.records),
                maximum_requests=runner.wire.maximum,
                requests=runner.wire.records,
                parallelism=1,
                native_references=len(self.references),
                native_source_confirmed=bool(self.native_source_confirmed),
                evidence_scope="Bounded samples; no global proof for all documents. Native syntax requires both captured expressions and matching observed versions.",
                correction_candidates=[
                    dict(
                        field=r["field"],
                        operator=r["operator"],
                        operator_family=r["operator_family"],
                        test_file=r["test_file"],
                        syntax_proof=r.get("syntax_proof"),
                        effect_proof=r.get("effect_proof"),
                        result_proof=r.get("result_proof"),
                        reason=r["reason"],
                        criteria=r["criteria"],
                        positive=r["positive"],
                        negative=r["negative"],
                        native_syntax=r["native_syntax"],
                    )
                    for r in self.rows
                    if r["status"] == CONFLICT
                ],
            )
            runner.report["cancelled"] = self.stop_reason == "cancelled"
            runner.report["request_count"] = len(runner.wire.records)
        return runner.report
