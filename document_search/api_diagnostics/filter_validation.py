"""Paired, bounded live filter checks. Raw witnesses exist only in worker memory."""

from datetime import datetime, timedelta
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import hashlib
import hmac
from itertools import product
from operator import ge, gt, le, lt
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
from ..api.client import INDICATE_API
from ..search.criteria import FIELDS, encode, operators_for
from ..search.synology import evidence as syntax_evidence, ORIGINAL
from ..search.synology_data import CHOICES, SOURCE_SHA256, SELECTORS
from .native import decode, has_redacted

SIDES = ("positive", "negative")
# Shared with the UI's local fast path.
from ..search.local_match import metadata, matches

# Historical validator: new equality complements have independent Spyder
# evidence, not this legacy pair()/matches() implementation's semantics.
TEST_MATRIX = {field: tuple(op for op in operators_for(field) if op not in {"is_not", "not_between"}) for field in FIELDS}
from .values import CONFIRMED, CONTRADICTORY as CONFLICT, NOT_CONFIRMED, NOT_VERIFIABLE as UNKNOWN, UNKNOWN_VERSION
# Result proof without a reference comparison (key of the developer report).
NOT_VERIFIED = "not_verified"
REASONS = {
    "matching_anchor_returned": "Matching positive reference hit found",
    "anchor_not_in_bounded_page": "Positive reference hit not found in bounded response",
    "known_anchor_excluded_complete_page": "Reference hit excluded in complete counter-check",
    "negative_page_not_proven_complete": "Counter-check not provably complete",
    "metadata_or_identity_counterexample": "Returned metadata or identity contradict the condition",
    "missing_metadata_or_partial_response": "Metadata missing, changed, or the response is incomplete",
    "transient_error": "Temporary DSM or network error",
    "api_or_protocol_error": "API error or protocol response that cannot be evaluated",
    "not_started": "Check not started yet",

    "no_reference_files_identified": "No reference files clearly identified by NAS path",
    "reference_identification_error": "File assignment cancelled because of an API or connection error",
    "paired_metadata_identity_evidence": "Positive and negative evidence from metadata and identities",
    "see_side_evidence": "See single values in the evidence",
    "no_suitable_known_metadata": "No suitable existing metadata",
    "group_deselected": "Test group deselected",
    "no_selected_fields": "No test group selected",
    "request_budget": "Request limit reached",
    "time_budget": "Time limit reached",
    "cancelled": "Cancelled",
    "paused_repeated_transient_errors": "Paused: repeated DSM or network errors",
    "session_expired": "Session expired; no automatic sign-in",
    "no_existing_session": "No existing DSM session",
    "baseline_unavailable": "Base search not readable",
    "baseline_timeout": "Base search without an answer within the time limit",
    "baseline_partial": "Base search incomplete",
    "catalog_unavailable": "API catalog not readable",
    "not_executed": "Not run",
    "interrupted_pair": "Check pair interrupted",
    "not_in_open_list": "Not in the list of open combinations",
    "or_group_confirmed": "OR returns both anchors, AND none",
    "or_group_anchor_missing": "OR result complete but without an anchor",
    "or_group_and_contains_anchor": "AND-like term returns an anchor",
    "or_group_incomplete": "Result not provably complete",
    "no_discriminating_anchor_pair": "No anchor pair that meets only A or only B",
    "or_group_single_condition_failed": "A single condition does not return its own anchor",
    "matching_anchor_missing_complete_response": "Complete response without the matching anchor",
    "photo_order_numeric": "Limits separate numerically, not as text",
    "photo_order_text": "Limits separate as text, not numerically",
    "photo_order_ambiguous": "No result clearly matches number or text",
    "no_discriminating_bound": "No limit where number and text separate differently",
    "photo_probe_incomplete": "Result not provably complete",
    "category_confirmed": "Category returns the matching file, not the other one",
    "category_anchor_missing": "Complete response without the matching file",
    "category_foreign_returned": "File outside the category returned",
    "category_incomplete": "Result not provably complete",
    "no_category_anchor": "No file of this category with a known extension",
}

# Candidate encodings for "does not contain" (1.2.0). A field clause holding only
# a negation returned no hits live; Lucene answers pure negative queries empty.
# These variants add a positive part. Only measured, never used by the app yet.
NOT_VARIANTS = (
    ("bang", "!{value}"),
    ("wildcard_and_not", "* && !{value}"),
    ("wildcard_space_not", "(* !{value})"),
    ("required_wildcard_minus", "+* -{value}"),
)

# Field pairs for the OR group check: text/text,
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
# Encodings for "contains" on the exposure time; "/" may start a regex in Lucene.
EXPOSURE_CONTAINS_VARIANTS = (
    ("token", "{token}"),
    ("fraction_raw", "{fraction}"),
    ("fraction_escaped", "{fraction_escaped}"),
    ("fraction_phrase", '"{fraction}"'),
    ("fraction_prefix", "{fraction_escaped}*"),
    ("token_wildcard", "*{token}*"),
)


# Possible orders of the NAS: what is compared and whether the bound itself belongs to the result.
PHOTO_ORDERS = {
    "number_inclusive": ("number", True),
    "number_exclusive": ("number", False),
    "text_inclusive": ("text", True),
    "text_exclusive": ("text", False),
}


class StopValidation(Exception):
    def __init__(self, reason):
        self.reason = reason


def identity(row):
    # Use the same logical identity throughout a run; never persist this value.
    value = row.get("SYNOMDSharePath")
    return value if isinstance(value, str) and value.startswith("/") else None


def _absent(absent):
    """A text no file holds; new for each pair unless the run has its own."""
    return absent or "sdsnomatch" + secrets.token_hex(10)


def _longest_token(source):
    # Whole tokens as the index sees them: "SYNOCAM_Alpha" stays one word.
    words = [
        w.strip(".-")
        for w in re.findall(r"[^\s,;:/()\[\]{}\"'|&!+]+", source)
        if re.search(r"[^\W_]", w.strip(".-"))
    ]
    if not words:
        raise ValueError
    return max(words, key=len)


def _date_values(operator, value):
    day = datetime.fromtimestamp(float(value)).date()
    later, earlier = day + timedelta(days=1), day - timedelta(days=1)
    if operator == "range":
        return (day, day), (later, later)
    return (day, ""), (earlier if operator == "atmost" else later, "")


def _number_values(operator, value):
    if not isinstance(value, Decimal):
        raise ValueError
    shifted = value / 2 if operator == "atmost" else value + 1
    if shifted < 0 or shifted > Decimal("1e18"):
        raise ValueError
    known, other = format(value, "f"), format(shifted, "f")
    return ((known, known), (other, other)) if operator == "range" else ((known, ""), (other, ""))


def _text_values(operator, source, absent):
    known, other = (source, ""), (_absent(absent), "")
    return (other, known) if operator == "not" else (known, other)


def pair(field, operator, value, absent=None):
    """Build both sides from known metadata; never invent a missing-value negative."""
    kind = FIELDS[field][1]
    if operator.startswith("synology"):
        return native_pair(field, operator, value, absent)
    if field == "SYNOMDAperture" and isinstance(value, tuple):
        # The NAS stores "f/2.8"; own operators send the number (1.3.0).
        try:
            value = Decimal(value[0].strip().removeprefix("f/").replace(",", "."))
        except (InvalidOperation, AttributeError):
            raise ValueError from None
    if kind == "date":
        values = _date_values(operator, value)
    elif kind in ("number", "size", "identity", "duration"):
        values = _number_values(operator, value)
    else:
        source = _longest_token(value[0]) if kind == "text" and operator == "contains" else value[0]
        values = _text_values(operator, source, absent)
    return _proven_clauses(field, operator, value, values)


def _proven_clauses(field, operator, value, values):
    """Encode (value, end) of both sides; ValueError unless only the positive one matches ``value``."""
    positive, negative = (
        encode(dict(field=field, operator=operator, value=str(v), end=str(end)))
        for v, end in values
    )
    kind = FIELDS[field][1]
    if not matches(positive, value, kind) or matches(negative, value, kind):
        raise ValueError
    return positive, negative


def _choice_values(field, operator, value):
    """The original choice for the known value and the first one that does not match it."""
    if isinstance(value, Decimal) and field == "SYNOMDAperture":
        known = (v for v in CHOICES[field] if Decimal(v[2:]) == value)
    else:
        known = (v for v in CHOICES[field] if isinstance(value, tuple) and v.strip('"') == value[0].strip('"'))
    # Missing/unsupported photographic metadata is not a negative witness.
    source = next(known, None)
    if source is None:
        raise ValueError
    for alternative in CHOICES[field]:
        candidate = encode(dict(field=field, operator=operator, value=alternative, end=""))
        if not matches(candidate, value, FIELDS[field][1]):
            return (source, ""), (alternative, "")
    raise ValueError


def _native_number_values(field, operator, value):
    if field == "SYNOMDStarRating":
        if str(value) not in CHOICES[field]:
            raise ValueError
        shifted = Decimal(1 if value != 1 else 2)
    else:
        shifted = value / 2 if operator == "synology_less" else value * 2 + 2
    return (format(value, "f"), ""), (format(shifted, "f"), "")


def native_pair(field, operator, value, absent):
    """Original syntax, with a known witness on each side of the comparison."""
    selector = SELECTORS[field]
    if selector == "twindate":
        instant = datetime.fromtimestamp(float(value)).astimezone()
        known, later = instant.isoformat(), (instant + timedelta(seconds=2)).isoformat()
        values = (known, known), (later, later)
    elif selector == "twincombo":
        values = _choice_values(field, operator, value)
    elif isinstance(value, Decimal):
        values = _native_number_values(field, operator, value)
    else:
        extension = "type:" if field == "SYNOMDExtension" else ""
        known = (extension if selector == "combofield" else "") + value[0]
        values = (known, ""), (extension + _absent(absent), "")
    return _proven_clauses(field, operator, value, values)


def _transient(error):
    return (isinstance(error, ApiError) and error.code == 1600) or (
        isinstance(error, TransportError) and error.retryable
    )


def _criteria_key(criteria):
    return json.dumps(criteria, sort_keys=True, ensure_ascii=False)


def _identities(raw):
    return {identity(h) for h in raw if isinstance(h, dict)}


def _partial(page):
    return bool(page.server_has_error or page.unavailable_count)


def _photo_number(text):
    text = text.strip().strip('"').strip().removesuffix("sec.").strip()
    return Fraction(text.removeprefix("f/").replace(",", "."))


def _photo_text(text):
    return text.strip().strip('"').strip().casefold()


def _expected_files(usable, bound, operator, compared, inclusive):
    """Files (key: number and text) that a NAS with this order returns for the bound."""
    index, target = (0, _photo_number(bound)) if compared == "number" else (1, _photo_text(bound))
    if operator == "synology_less":
        within = le if inclusive else lt
    else:
        within = ge if inclusive else gt
    return {key for key, values in usable.items() if within(values[index], target)}


def _discriminating_bounds(field, operator, usable):
    """Bounds where every numeric order expects other files than every order by text."""
    found = []
    for bound in CHOICES[field]:
        expected = {name: _expected_files(usable, bound, operator, *order) for name, order in PHOTO_ORDERS.items()}
        by_number = [files for name, files in expected.items() if PHOTO_ORDERS[name][0] == "number"]
        by_text = [files for name, files in expected.items() if PHOTO_ORDERS[name][0] == "text"]
        if not any(files in by_text for files in by_number):
            found.append((bound, expected))
    return found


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
            raise ConfigurationError("Invalid page limit.")
        self.mode = "all"
        self.pagination_pages = pagination_pages
        self.query_evidence = {}
        self.count_failures = 0
        self.indicate_unavailable = False
        self.runner = runner
        runner.wire.before_request = self.gate
        self.fields = tuple(FIELDS if fields is None else dict.fromkeys(fields))
        if any(field not in FIELDS for field in self.fields):
            raise ConfigurationError("Unknown NAS test field.")
        # Optional: only these (field, operator) pairs, e.g. the open ones.
        self.combinations = (
            None if combinations is None else {tuple(c) for c in combinations}
        )
        if self.combinations is not None and any(
            len(c) != 2 or c[1] not in TEST_MATRIX.get(c[0], ())
            for c in self.combinations
        ):
            raise ConfigurationError("Unknown field and operator combination.")
        if type(or_groups) is not bool:
            raise ConfigurationError("Invalid OR group selection.")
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
                            native_syntax=NOT_CONFIRMED,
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
        key = _criteria_key(criteria)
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
            # An entry that is no object counts as a file without any value.
            hit = hit if isinstance(hit, dict) else {}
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
        clauses = [{"field": "SYNOMDIsDir", "value": "n"}, *criteria]
        state = self.page_states.get(key)
        if state is None:
            state = self._first_page(clauses, key)
        page = state["page"]
        short = 0 < len(state["rows"]) < 100
        probe = short and (require_end is True or
                          (require_end is None and page.total != len(state["rows"])))
        limit = max(self.pagination_pages, 2 if probe else 1)
        try:
            while len(state["totals"]) < limit and not state["observed_end"] and not state["partial"]:
                self._next_page(clauses, state)
        finally:
            self.measure_pages(key, state)
        e = self.query_evidence[key]
        return replace(page, server_has_error=bool(state["partial"] or e["duplicate_page"]
                       or not e["identities_valid"] or e["totals_changed"])), state["rows"], state["request_index"]

    def _first_page(self, clauses, key):
        query_id = secrets.token_hex(16)
        page, raw = self.runner.search(criteria=clauses, mode=self.mode,
                                       size=100, query_id=query_id)
        state = dict(page=page, rows=list(raw), totals=[page.total],
                     query_id=query_id, request_index=len(self.runner.wire.records)-1,
                     partial=_partial(page), observed_end=not raw and not _partial(page),
                     counts=None, count_error=None, duplicate=False)
        self.page_states[key] = state
        self.measure_pages(key, state)
        if INDICATE_API in self.runner.catalog and not self.indicate_unavailable:
            self._count_natively(clauses, state)
        return state

    def _count_natively(self, clauses, state):
        """Ask the NAS for its own count; an error is noted and never ends the check."""
        try:
            state["counts"] = self.runner.client.indicate(
                self.runner.keyword, mode=self.mode, criteria=clauses).to_dict()
            self.count_failures = 0
        except SessionExpired:
            raise
        except SearchError as error:
            code = getattr(error, "code", None)
            state["count_error"] = code or "unavailable"
            self.count_failures = self.count_failures + 1 if _transient(error) else 0
            if self.count_failures >= 2:
                self.stop_reason = "paused_repeated_transient_errors"
            if code in (102, 103, 104):
                self.indicate_unavailable = True

    def _next_page(self, clauses, state):
        self.gate()
        page, batch = self.runner.search(
            criteria=clauses, mode=self.mode, size=100,
            offset=len(state["rows"]), query_id=state["query_id"],
            serial=len(state["totals"]))
        state["totals"].append(page.total)
        state["partial"] |= _partial(page)
        if not batch:
            state["observed_end"] = not state["partial"]
            return
        old_ids = _identities(state["rows"])
        ids = [identity(h) if isinstance(h, dict) else None for h in batch]
        state["duplicate"] |= len(set(ids)) != len(ids) or any(i in old_ids for i in ids)
        state["rows"].extend(batch)
        if state["duplicate"] or not all(ids):
            state["partial"] = True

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
        marker = "<VALUE:" + self.token(value) + ">"
        if value.startswith("["):
            low, high = value[1:-1].split(" TO ")
            expression = f"[{'*' if low == '*' else marker+'-FROM'} TO {'*' if high == '*' else marker+'-TO'}]"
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
                    or versions[key] == UNKNOWN_VERSION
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

    def _observe(self, field, clause, anchor, raw):
        """Compare each returned file with the condition and look for the known file."""
        seen = dict(matches=[], observations=[], invalid=0, absent=0, anchor=False, anchor_stable=False)
        exclusion = clause["value"].startswith(("!", "* && !"))
        for hit in raw:
            if not isinstance(hit, dict) or not identity(hit):
                seen["invalid"] += 1
                continue
            is_anchor = identity(hit) == identity(anchor)
            seen["anchor"] |= is_anchor
            try:
                actual = metadata(hit, field)
                if is_anchor:
                    seen["anchor_stable"] = actual == metadata(anchor, field)
                matched = matches(clause, actual, FIELDS[field][1])
                seen["matches"].append(matched)
                seen["observations"].append(
                    dict(
                        identity=self.token(identity(hit)),
                        value_token=self.token(actual),
                        matches=matched,
                        is_anchor=is_anchor,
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
                    seen["absent"] += 1
                else:
                    seen["invalid"] += 1
        return seen

    @staticmethod
    def _verdict(seen, page, complete, positive):
        """Whether one side is proven (True), contradicted (False) or open (None), and why."""
        # A returned known nonmatching anchor is always a counterexample,
        # including when its metadata has disappeared from this response.
        if False in seen["matches"]:
            return False, "metadata_or_identity_counterexample"
        if seen["invalid"] or (seen["anchor"] and not seen["anchor_stable"]) or _partial(page):
            return None, "missing_metadata_or_partial_response"
        if not positive:
            return (True, "known_anchor_excluded_complete_page") if complete else (None, "negative_page_not_proven_complete")
        if seen["anchor"]:
            return True, "matching_anchor_returned"
        # A complete answer without the known matching file is a
        # counterexample, not a page limit (measured live: "does not
        # contain" returned 0 hits although matching files exist).
        return (False, "matching_anchor_missing_complete_response") if complete else (None, "anchor_not_in_bounded_page")

    def side(self, field, clause, anchor, *, positive):
        error_key = _criteria_key(clause)
        query_key = _criteria_key((clause,))
        self.gate()
        if error_key in self.error_cache:
            return dict(self.error_cache[error_key], cached=True)
        before = len(self.runner.wire.records)

        def duration():
            return sum(r["duration_ms"] for r in self.runner.wire.records[before:])

        try:
            (page, raw, request_index), cached = self.query((clause,), require_end=not positive)
            seen = self._observe(field, clause, anchor, raw)
            measurement = self.query_evidence.get(query_key, {})
            complete = bool(measurement.get("complete"))
            passed, reason = self._verdict(seen, page, complete, positive)
            return dict(
                passed=passed,
                reason=reason,
                anchor_returned=seen["anchor"],
                anchor_unchanged=seen["anchor_stable"],
                metadata_observations=seen["observations"],
                hits=len(raw),
                total=page.total,
                checked_values=len(seen["matches"]),
                missing_values=seen["invalid"],
                absent_values=seen["absent"],
                response_complete=complete,
                count_evidence=measurement,
                duration_ms=duration(),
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
            self.stop_reason = getattr(error, "reason", "cancelled")
            counts = self.query_evidence.get(query_key, {})
            return dict(passed=None, reason=self.stop_reason, response_complete=False,
                        count_evidence=counts, total=(counts.get("search_totals") or [0])[0],
                        hits=counts.get("unique_hits", 0), api_error=None,
                        request_count=len(self.runner.wire.records)-before,
                        duration_ms=duration())
        except SessionExpired as error:
            self.stop_reason = "session_expired"
            return dict(passed=None, reason="session_expired", api_error=error.code,
                        response_complete=False, count_evidence=self.query_evidence.get(query_key, {}))
        except (SearchError, ValueError, OSError, TypeError) as error:
            transient = _transient(error)
            self.failures = self.failures + 1 if transient else 0
            if self.failures >= 2:
                self.stop_reason = "paused_repeated_transient_errors"
            # Never export arbitrary exception/server text.
            result = dict(
                passed=None,
                reason="transient_error" if transient else "api_or_protocol_error",
                api_error=getattr(error, "code", None),
                duration_ms=duration(),
                request_index=before if self.runner.wire.records[before:] else None,
                cached=False,
                response_complete=False,
                count_evidence=self.query_evidence.get(query_key, {}),
            )
            self.error_cache[error_key] = result
            return result

    @staticmethod
    def _known_value(hit, field):
        try:
            return metadata(hit, field)
        except (ValueError, InvalidOperation, OverflowError, OSError):
            return None

    def _known_condition(self, hit, field, operator):
        """Clause that matches the known value of a file, or None."""
        value = self._known_value(hit, field)
        try:
            return None if value is None else pair(field, operator, value, self.absent)[0]
        except (ConfigurationError, ValueError, InvalidOperation):
            return None

    def _excluded(self, hit, field, clause):
        """Whether the file has a known value that the clause does not match."""
        value = self._known_value(hit, field)
        try:
            return value is not None and not matches(clause, value, FIELDS[field][1])
        except (ConfigurationError, ValueError, InvalidOperation):
            return False

    def _discriminating_pair(self, firsts, seconds, anchors):
        """Two conditions and files a and b where a meets only the first and b only the second."""
        candidates = anchors[:OR_GROUP_ANCHOR_LIMIT]
        for (field_a, op_a), (field_b, op_b) in product(firsts, seconds):
            if field_a == field_b:
                continue
            conditions = [(b, self._known_condition(b, field_b, op_b)) for b in candidates]
            for a in candidates:
                clause_a = self._known_condition(a, field_a, op_a)
                if clause_a is None:
                    continue
                for b, clause_b in conditions:
                    if (clause_b is not None and identity(b) != identity(a)
                            and self._excluded(b, field_a, clause_a) and self._excluded(a, field_b, clause_b)):
                        return (field_a, op_a, clause_a, a), (field_b, op_b, clause_b, b)
        return None

    def _group_answers(self, first, second):
        """Results of A alone, B alone, A or B, and A and B, by the two known files."""
        (_, _, clause_a, a), (_, _, clause_b, b) = first, second

        def answer(criteria):
            (page, raw, request_index), cached = self.query(criteria)
            measured = dict(
                hits=len(raw),
                complete=bool(self.query_evidence.get(_criteria_key(criteria), {}).get("complete")),
                partial=_partial(page),
                request_index=request_index,
            )
            return _identities(raw), measured, cached

        results = {}
        for side, clause, own in (("a_alone", clause_a, a), ("b_alone", clause_b, b)):
            found, measured, _ = answer((clause,))
            results[side] = {"partial": measured["partial"], "own_anchor_returned": identity(own) in found} | measured
        for side, criteria in (("or", ({"compound": [clause_a, clause_b]},)), ("and", (clause_a, clause_b))):
            found, measured, cached = answer(criteria)
            returned = identity(a) in found, identity(b) in found
            results[side] = dict(a_returned=returned[0], b_returned=returned[1], anchors_returned=sum(returned), **measured, cached=cached)
        return results

    @staticmethod
    def _group_verdict(results):
        either, both = results["or"], results["and"]
        single_failed = any(
            not results[side]["own_anchor_returned"] and results[side]["complete"]
            for side in ("a_alone", "b_alone")
        )
        if single_failed and either["anchors_returned"] < 2:
            # The OR cannot return what a single condition never finds.
            return UNKNOWN, "or_group_single_condition_failed"
        if both["anchors_returned"]:
            return CONFLICT, "or_group_and_contains_anchor"
        if either["anchors_returned"] == 2 and both["complete"] and not any(r["partial"] for r in results.values()):
            return CONFIRMED, "or_group_confirmed"
        if either["anchors_returned"] < 2 and either["complete"]:
            return CONFLICT, "or_group_anchor_missing"
        return UNKNOWN, "or_group_incomplete"

    def or_group(self, name, firsts, seconds, anchors):
        """One OR group A || B with anchors a (only A) and b (only B).

        Expectation: the compound result contains a and b; the AND variant
        (two separate criteria) contains neither. Only counts and tokens leave
        this method, never values or paths.
        """
        row = dict(id="or_group:" + name, type=name, status=UNKNOWN)
        chosen = self._discriminating_pair(firsts, seconds, anchors)
        if chosen is None:
            row["reason"] = "no_discriminating_anchor_pair"
            return row
        row.update(
            fields=[field for field, _, _, _ in chosen],
            operators=[operator for _, operator, _, _ in chosen],
            criteria=[self.sanitized_clause(clause) for _, _, clause, _ in chosen],
            anchors=[self.token(identity(hit)) for _, _, _, hit in chosen],
        )
        results = self._group_answers(*chosen)
        row.update(results)
        row["status"], row["reason"] = self._group_verdict(results)
        return row

    def not_variants(self, anchors):
        """Which encoding of "does not contain" returns a matching file (1.2.0)."""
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
                key = _criteria_key((clause,))
                row[side] = dict(
                    anchor_returned=identity(anchor)
                    in _identities(raw),
                    hits=len(raw),
                    partial=_partial(page),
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
        key = _criteria_key((clause,))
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
        """Do "less than"/"greater than" separate by number or by text? (1.3.0)"""
        rows = []
        for field in PHOTO_FIELDS:
            usable = {}
            for key, value in self.photo_values(anchors, field).items():
                try:
                    usable[key] = (_photo_number(value), _photo_text(value))
                except (ValueError, ZeroDivisionError):
                    continue
            for operator in PHOTO_ORDER_OPERATORS:
                if self.chosen(field, operator):
                    self.gate()
                    rows.append(self._order_row(field, operator, usable))
        return rows

    def _order_row(self, field, operator, usable):
        """Compare the files returned for a few bounds with what each order would return."""
        row = dict(
            id="photo_order:" + field + ":" + operator,
            field=field,
            operator=operator,
            valued_files=len(usable),
            bounds=[],
            status=UNKNOWN,
        )
        discriminating = _discriminating_bounds(field, operator, usable)
        if not discriminating:
            row["reason"] = "no_discriminating_bound"
            return row
        consistent = set(PHOTO_ORDERS)
        incomplete = False
        for bound, expected in discriminating[:PHOTO_ORDER_BOUNDS]:
            clause = encode(
                dict(field=field, operator=operator, value=bound, end="")
            )
            try:
                returned, complete, request_index = self.photo_probe_query(clause)
            except (SearchError, ValueError) as error:
                row["bounds"].append(
                    dict(bound=bound, api_error=getattr(error, "code", None) or "rejected")
                )
                incomplete = True
                continue
            in_package = returned & set(usable)
            fits = sorted(name for name, files in expected.items() if files == in_package)
            row["bounds"].append(
                dict(
                    bound=bound,
                    expected={name: len(files) for name, files in expected.items()},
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
        row["consistent"] = sorted(consistent)
        orders = {PHOTO_ORDERS[name][0] for name in consistent}
        if incomplete:
            row["reason"] = "photo_probe_incomplete"
        elif orders == {"number"}:
            row.update(status=CONFIRMED, reason="photo_order_numeric")
        elif orders == {"text"}:
            row.update(status=CONFLICT, reason="photo_order_text")
        else:
            row["reason"] = "photo_order_ambiguous"
        return row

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
        """Each Synology category as value of "File type".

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

    def _prepared_anchors(self):
        """Read catalog and versions and return the known files; StopValidation if that fails."""
        runner = self.runner
        self.gate()
        if not self.fields or not (self.or_groups or any(row["selected"] for row in self.rows)):
            raise StopValidation("no_selected_fields")
        if not runner.client.session:
            raise StopValidation("no_existing_session")
        runner.run(("catalog", "versions"))
        self.gate()
        if not runner.catalog:
            raise StopValidation("catalog_unavailable")
        self.prepare()
        try:
            return self.baseline_witnesses()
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

    def _anchor_clauses(self, field, operator, anchors):
        """The first known file that allows both sides of the check, or None."""
        for hit in anchors:
            try:
                return hit, pair(field, operator, metadata(hit, field), self.absent)
            except (
                ConfigurationError,
                ValueError,
                InvalidOperation,
                OverflowError,
                OSError,
            ):
                continue
        return None

    def _check_row(self, row, anchors):
        """Run both sides of one field and operator and note the evidence in its row."""
        field, operator = row["field"], row["operator"]
        chosen = self._anchor_clauses(field, operator, anchors)
        if chosen is None:
            row["reason"] = "no_suitable_known_metadata"
            return
        anchor, clauses = chosen
        row["test_file"] = self.token(identity(anchor))
        row["baseline_value_token"] = self.token(metadata(anchor, field))
        row["criteria"] = {
            side: self.sanitized_clause(clause)
            for side, clause in zip(SIDES, clauses)
        }
        evidence = self.native(clauses)
        row["native_evidence"] = evidence
        native_syntax = all(evidence.values())
        if native_syntax:
            row["native_syntax"] = CONFIRMED
        start = time.monotonic()
        row["positive"] = self.side(field, clauses[0], anchor, positive=True)
        row["negative"] = self.side(field, clauses[1], anchor, positive=False)
        outcomes = [row[side]["passed"] for side in SIDES]
        row["status"] = (
            CONFLICT
            if False in outcomes
            else CONFIRMED if all(v is True for v in outcomes) else UNKNOWN
        )
        confirmed = row["status"] == CONFIRMED
        row["reason"] = "paired_metadata_identity_evidence" if confirmed else "see_side_evidence"
        row["syntax_status"] = ORIGINAL if native_syntax else syntax_evidence(operator, confirmed, field=field)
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
                counts=row[side].get("count_evidence", {}),
                identities=row[side].get("reference_identity_comparison", {}),
            )
            for side in SIDES
        }
        row["duration_ms"] = round((time.monotonic() - start) * 1000)

    def _complete_row(self, row):
        """Give every row, also one that was not reached, its reason, proofs and explanation."""
        if row["selected"] and row["reason"] == "not_started":
            row["reason"] = self.stop_reason or "not_executed"
        if any((row[side] or {}).get("passed") is False for side in SIDES):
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
            row["duration_ms"] = sum((row.get(side) or {}).get("duration_ms", 0) for side in SIDES)
        row["explanation"] = REASONS.get(row["reason"], row["reason"])

    def _write_report(self, started):
        runner = self.runner
        for row in self.rows:
            self._complete_row(row)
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
        runner.report["filter_validation"] = self._summary(started)
        runner.report["cancelled"] = self.stop_reason == "cancelled"
        runner.report["request_count"] = len(runner.wire.records)

    def _summary(self, started):
        runner = self.runner
        counts = {
            status: sum(r["status"] == status and r["selected"] for r in self.rows)
            for status in (CONFIRMED, CONFLICT, UNKNOWN)
        }
        return dict(
            format_version=1,
            rows=self.rows,
            summary=counts,
            baseline_request_index=self.baseline_index,
            baseline_sample_count=self.baseline_count,
            total_fields=len(FIELDS),
            selected_fields=len(self.fields),
            operator_combinations=len(self.rows),
            selected_combinations=sum(r["selected"] for r in self.rows),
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

    def run(self):
        started = time.monotonic()
        try:
            anchors = self._prepared_anchors()
            for index, row in enumerate([row for row in self.rows if row["selected"]]):
                self.gate()
                if not self.reuse_row(row):
                    row["attempted"] = True
                    self.progress(index, row["field"])
                    self._check_row(row, anchors)
                self.progress(index + 1, row["field"])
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
            self._write_report(started)
        return self.runner.report
