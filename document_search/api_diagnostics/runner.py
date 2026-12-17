"""Small selectable live reads with honest capability and filter evidence."""

from datetime import datetime, timedelta
import hashlib
import json
import re
import socket
import time
import uuid
from urllib.parse import urlsplit
from .. import __version__
from ..api.client import DsmClient, _data, SEARCH_API
from ..errors import (
    ApiError,
    ConfigurationError,
    SearchError,
    SessionExpired,
    UserCancelled,
)
from ..search.criteria import FIELDS, encode
from .catalog import (ALLOWED, DOCUMENTED_TESTED, EXPERIMENTALLY_CONFIRMED, METHOD_FAILED, NOT_SUPPORTED,
                      methods)
from .privacy import API_NAME, CGI_PATH
from .values import UNKNOWN_VERSION
from .transport import ObservedTransport

BASIC = {
    "dns": "DNS resolution",
    "catalog": "API-Katalog / Auth-Versionen",
    "versions": "DSM-/Paketversion",
    "session": "Aktuelle SID / Neustart-Wiederverwendung",
    "device": "Saved device trust (no registration)",
    "keyword": "Keyword / result metadata",
    "indicate": "Native hit count / technical Search counter",
    "name": "File name only",
    "content": "Document content only",
    "files": "Dateien statt Ordnern",
    "syntax": "AND / OR / NOT",
    "exclusion": "Text exclusions",
    "phrase": "Exakte Phrase",
    "wildcard": "Platzhalter",
    "combined": "Kombinierte Suchfilter",
    "sort": "Relevanzsortierung",
    "shares": "FileStation-Freigaben",
    "directory": "Benutzer / Gruppen",
    "folders": "Indizierte Ordner",
    "metadata": "Additional file metadata",
    "highlight": "Highlight / Fundstellen",
    "thumbnail": "Bildvorschau / Thumbnail",
    "index_status": "Search index status (catalog only)",
    "pagination": "Paginierung (separater, begrenzter Lasttest)",
    "pagination_deep": "Tiefen-Paginierung (separater Lasttest)",
}
TESTS = {
    **BASIC,
    **{
        # Reports keep the field id, never a translated field name.
        "field:" + field: "Suchfilter: " + field
        for field in FIELDS
    },
}
QUICK = ("dns", "catalog", "versions", "session", "device")
FULL = tuple(key for key in TESTS if key not in {"pagination", "pagination_deep"})


def version_text(value, depth=0):
    if depth > 3:
        return UNKNOWN_VERSION
    if isinstance(value, str) and re.fullmatch(r"[0-9][0-9A-Za-z. _+-]{0,60}", value):
        return value
    if isinstance(value, dict):
        for key in ("version_string", "version", "productversion"):
            if isinstance(value.get(key), (str, dict)):
                candidate = version_text(value[key], depth + 1)
                if candidate != UNKNOWN_VERSION:
                    return candidate
        parts = [
            str(value[k])
            for k in ("major", "minor", "build", "buildnumber")
            if type(value.get(k)) is int
        ]
        if parts:
            return ".".join(parts)
    return UNKNOWN_VERSION


class DiagnosticRunner:
    def __init__(
        self,
        service,
        cancelled,
        *,
        keyword="",
        capture=None,
        progress=None,
        page_budget=5,
        request_budget=180,
        seconds=300,
    ):
        if (
            not 1 <= page_budget <= 20
            or not 1 <= request_budget <= 1000
            or not 1 <= seconds <= 1800
        ):
            raise ConfigurationError("Invalid diagnosis budget.")
        self.service, self.cancelled = service, cancelled
        self.keyword = keyword.strip()[:1024]
        self.progress = progress or (lambda *args: None)
        self.page_budget = page_budget
        vault = service.vault()
        session = vault.session()
        device = vault.device()
        self.client = service.client(session)
        self.client.renew_session = None  # never authenticate during read diagnosis
        secrets = tuple(
            v
            for v in (
                session.sid if session else None,
                device["id"] if device else None,
            )
            if v
        )
        self.wire = ObservedTransport(
            self.client.transport,
            cancelled,
            max_requests=request_budget,
            seconds=seconds,
            capture=capture,
            secrets=secrets,
        )
        self.client.transport = self.wire
        self.catalog = {}
        self.base = None
        self.raw = []
        self.report = {
            "id": uuid.uuid4().hex,
            "report_format_version": 1,
            "timestamp": time.time(),
            "application_version": __version__,
            "scope": hashlib.sha256(
                (service.config.dsm_url + "\0" + service.config.username).encode()
            ).hexdigest(),
            "dsm_version": UNKNOWN_VERSION,
            "package_version": UNKNOWN_VERSION,
            "catalog": {},
            "methods": methods(),
            "tests": [],
            "budget": {
                "requests": request_budget,
                "seconds": seconds,
                "pagination_pages": page_budget,
            },
            "timezone": {
                "name": str(datetime.now().astimezone().tzinfo),
                "utc_offset_seconds": int(
                    datetime.now().astimezone().utcoffset().total_seconds()
                ),
            },
        }

    def call(self, api, method, values=None):
        spec = ALLOWED.get((api, method))
        if spec is None:
            raise ConfigurationError("Method not allowed for reading.")
        info = self.catalog.get(api)
        if info is None:
            raise ConfigurationError("API not available in the current catalog.")
        version = spec.version or info["maxVersion"]
        if not info["minVersion"] <= version <= info["maxVersion"]:
            raise ConfigurationError("Required API version not supported.")
        values = values or {}
        parameters = {
            k: (
                json.dumps(v, ensure_ascii=False)
                if info.get("requestFormat") == "JSON" or isinstance(v, (list, dict))
                else str(v).lower() if type(v) is bool else str(v)
            )
            for k, v in values.items()
        }
        parameters.update(api=api, method=method, version=str(version))
        if spec.authenticated:
            parameters["_sid"] = self.client._session().sid
        return _data(self.wire.post(parameters))

    def discover(self):
        data = _data(
            self.wire.post(
                dict(api="SYNO.API.Info", method="query", version="1", query="all")
            )
        )
        if len(data) > 10000:
            raise ConfigurationError(
                "API catalog too large; no complete evidence."
            )
        for name, info in data.items():
            if not API_NAME.fullmatch(name) or not isinstance(info, dict):
                continue
            low, high = info.get("minVersion"), info.get("maxVersion")
            path = info.get("path", "")
            if (
                type(low) is not int
                or type(high) is not int
                or not 1 <= low <= high <= 100
            ):
                continue
            safe_path = (
                path
                if isinstance(path, str)
                and CGI_PATH.fullmatch(path)
                and ".." not in path
                else None
            )
            self.catalog[name] = {
                "path": safe_path,
                "minVersion": low,
                "maxVersion": high,
                "requestFormat": (
                    info.get("requestFormat")
                    if info.get("requestFormat") in ("JSON", "FORM")
                    else UNKNOWN_VERSION
                ),
                "available": True,
                "authentication": "unchecked",
                "permission": "unchecked",
            }
        # Only same-origin validated CGI paths; no arbitrary URL or redirect.
        if hasattr(self.wire.inner, "base_url"):
            self.wire.inner.api_paths = {
                name: info["path"]
                for name, info in self.catalog.items()
                if info["path"]
            }
        self.wire.catalog = self.catalog
        self.report["catalog"] = self.catalog
        auth = self.catalog.get("SYNO.API.Auth", {})
        self.report["auth_v6_advertised"] = (
            auth.get("minVersion", 7) <= 6 <= auth.get("maxVersion", 0)
        )
        return (
            "passed",
            "Catalog recorded. API.Info reports no methods or parameters.",
        )

    def search(
        self,
        *,
        mode="all",
        criteria=(),
        offset=0,
        size=10,
        query_id=None,
        serial=0,
        **kwargs,
    ):
        if not self.keyword and not criteria:
            raise ConfigurationError(
                "Enter a known search term for search checks."
            )
        page = self.client.search(
            self.keyword,
            mode=mode,
            criteria=criteria,
            offset=offset,
            size=size,
            query_id=query_id or self.report["id"],
            query_serial=serial,
            **kwargs,
        )
        response = self.wire.last_response or {}
        raw = response.get("data", {}).get("hits", [])
        return page, raw

    def baseline(self):
        if self.base is None:
            self.base, self.raw = self.search(size=20)
        return self.base, self.raw

    def field(self, name):
        _, base = self.baseline()
        row = next(
            (
                hit
                for hit in base
                if isinstance(hit, dict) and hit.get(name) not in (None, "", [])
            ),
            None,
        )
        if row is None:
            return (
                "inconclusive",
                "Not checked conclusively: no suitable base metadata.",
            )
        value = row[name]
        if isinstance(value, list):
            value = next((v for v in value if isinstance(v, str)), None)
        kind = FIELDS[name][1]
        try:
            if kind == "date":
                number = float(value)
                day = datetime.fromtimestamp(number).date()
                positive = {
                    "field": name,
                    "operator": "exact",
                    "value": str(day),
                    "end": "",
                }
                negative = {
                    "field": name,
                    "operator": "atleast",
                    "value": str(day + timedelta(days=1)),
                    "end": "",
                }
                low = datetime.combine(day, datetime.min.time()).timestamp()
                high = datetime.combine(
                    day + timedelta(days=1), datetime.min.time()
                ).timestamp()
                pos_match = lambda v: low <= float(v) < high
                neg_match = lambda v: float(v) >= high
            elif kind in ("number", "size", "identity", "duration"):
                number = float(value)
                positive = {
                    "field": name,
                    "operator": "exact",
                    "value": str(value),
                    "end": "",
                }
                negative = {
                    "field": name,
                    "operator": "exact",
                    "value": str(int(number) + 1),
                    "end": "",
                }
                pos_match = lambda v: float(v) == number
                neg_match = lambda v: float(v) == int(number) + 1
            else:
                value = str(value).strip()
                positive = {
                    "field": name,
                    "operator": "exact",
                    "value": value,
                    "end": "",
                }
                if kind == "extensions":
                    negative = {
                        "field": name,
                        "operator": "exact",
                        "value": "sdsnomatch" + uuid.uuid4().hex[:12],
                        "end": "",
                    }
                    pos_match = lambda v: str(v).casefold().lstrip(
                        "."
                    ) == value.casefold().lstrip(".")
                    neg_match = (
                        lambda v: str(v).casefold().lstrip(".") == negative["value"]
                    )
                else:
                    negative = {
                        "field": name,
                        "operator": "not",
                        "value": value,
                        "end": "",
                    }
                    pos_match = lambda v: value.casefold() in str(v).casefold()
                    neg_match = lambda v: not pos_match(v)
            encoded_positive, encoded_negative = encode(positive), encode(negative)
        except (ValueError, TypeError, OverflowError, OSError, SearchError):
            return (
                "inconclusive",
                "Base metadata do not match the known units or data types.",
            )
        pos_page, pos = self.search(criteria=[encoded_positive])
        neg_page, neg = self.search(criteria=[encoded_negative])
        try:
            if any(name not in hit for hit in pos + neg):
                return (
                    "inconclusive",
                    "Response metadata missing; success=true does not prove a filter effect.",
                )
            if any(not pos_match(hit[name]) for hit in pos) or any(
                not neg_match(hit[name]) for hit in neg
            ):
                return (
                    "failed",
                    "Returned metadata contradict the transmitted search filter.",
                )
        except (ValueError, TypeError, OverflowError):
            return (
                "inconclusive",
                "Response contains metadata units that cannot be compared.",
            )
        identity = lambda hit: (hit.get("SYNOMDPath"), hit.get("SYNOMDSharePath"))
        valid_identity = lambda hit: any(isinstance(hit.get(key), str) and hit[key].startswith("/") for key in ("SYNOMDPath", "SYNOMDSharePath"))
        if not valid_identity(row) or any(not valid_identity(hit) for hit in neg):
            return "inconclusive", "Reliable reference or counter-check identity missing."
        witnessed = any(identity(h) == identity(row) for h in pos)
        if any(identity(h) == identity(row) for h in neg):
            return (
                "failed",
                "The known positive hit was returned despite an excluding counter-condition.",
            )
        if (
            not witnessed
            or len(neg) >= 10
            or neg_page.total != len(neg)
            or len({identity(h) for h in neg}) != len(neg)
            or pos_page.server_has_error
            or neg_page.server_has_error
            or pos_page.unavailable_count
            or neg_page.unavailable_count
        ):
            return (
                "inconclusive",
                "Known positive hit or error-free comparison base missing.",
            )
        return (
            "passed",
            "Positive hit and excluding counter-attempt confirmed by sample from returned metadata; no completeness guarantee.",
        )

    def validate_filters(
        self,
        *,
        fields=None,
        native_references=(),
        native_source_confirmed=False,
        combinations=None,
        or_groups=False,
    ):
        from .filter_validation import FilterValidator

        return FilterValidator(
            self,
            fields=fields,
            native_references=native_references,
            native_source_confirmed=native_source_confirmed,
            combinations=combinations,
            or_groups=or_groups,
        ).run()

    def pagination(self):
        observations = []
        controls = []
        # Retain completed observations even if a later request fails or hits a budget.
        self.report["pagination"] = observations
        self.report["pagination_controls"] = controls
        for size in (10, 20, 50, 100):
            query_id = uuid.uuid4().hex
            offset, identities = 0, set()
            for serial in range(self.page_budget):
                page, raw = self.search(
                    size=size, offset=offset, query_id=query_id, serial=serial
                )
                if serial == 0:
                    initial = {(h.nas_path, h.share_path) for h in page.hits}
                    initial_total = page.total
                old = len(identities)
                identities.update((h.nas_path, h.share_path) for h in page.hits)
                observations.append(
                    {
                        "size": size,
                        "offset": offset,
                        "serial": serial,
                        "hits": len(page.hits),
                        "distinct_seen": len(identities),
                        "duplicates": len(page.hits) - (len(identities) - old),
                        "dsm_total": page.total,
                        "has_error": page.server_has_error,
                        "unavailable": page.unavailable_count,
                        "query_context": "stable_per_size",
                        "empty_before_reported_end": not page.hits
                        and offset < page.total,
                    }
                )
                if not page.hits or page.next_offset is None:
                    break
                offset += len(page.hits)
            # Separate first-page controls for query serial and query ID.
            for context, identifier in (
                ("same_id_serial_reset", query_id),
                ("new_query_id", uuid.uuid4().hex),
            ):
                control, _ = self.search(size=size, query_id=identifier, serial=0)
                found = {(h.nas_path, h.share_path) for h in control.hits}
                controls.append(
                    {
                        "size": size,
                        "context": context,
                        "hits": len(control.hits),
                        "dsm_total": control.total,
                        "total_changed": control.total != initial_total,
                        "same_first_page_set": found == initial,
                        "overlap_first_page": len(found & initial),
                    }
                )
        self.report["pagination"] = observations
        self.report["pagination_controls"] = controls
        if any(row["has_error"] or row["unavailable"] for row in observations):
            return (
                "inconclusive",
                "DSM reported partial results; no completeness claimed.",
            )
        if any(row["empty_before_reported_end"] for row in observations):
            return (
                "observed",
                "Empty final group observed with a different DSM total; original number saved unchanged.",
            )
        return (
            "observed",
            "Bounded page, offset and query context comparisons done; no general proof of completeness.",
        )

    def pagination_deep(self):
        observations = []
        self.report["pagination_deep"] = observations
        self.report["pagination_deep_summary"] = dict(
            first_short_page=None,
            first_empty_page=None,
            completeness="unconfirmed",
            maximum_offset=1600,
        )
        summary = self.report["pagination_deep_summary"]
        identifier = uuid.uuid4().hex
        offset, identities = 0, set()
        # Independent of the shallow matrix budget: at most 18 reads, offsets
        # through 1600, at most 1700 received rows. The transport's time/request/cancellation guards apply.
        for serial in range(18):
            page, _ = self.search(
                size=100, offset=offset, query_id=identifier, serial=serial
            )
            old = len(identities)
            identities.update((hit.nas_path, hit.share_path) for hit in page.hits)
            duplicates = len(page.hits) - (len(identities) - old)
            observations.append(
                dict(
                    offset=offset,
                    size=100,
                    hits=len(page.hits),
                    dsm_total=page.total,
                    query_id=identifier,
                    query_serial=serial,
                    has_error=page.server_has_error,
                    unavailable=page.unavailable_count,
                    duplicates=duplicates,
                    distinct_seen=len(identities),
                )
            )
            if len(page.hits) < 100 and summary["first_short_page"] is None:
                summary["first_short_page"] = offset
            if not page.hits:
                summary["first_empty_page"] = offset
                break
            if duplicates == len(page.hits):
                summary["stopped_reason"] = "Wiederholte Seite ohne neue Treffer"
                break
            offset += len(page.hits)
            if offset > 1600:
                summary["stopped_reason"] = "Trefferbudget erreicht"
                break
            # A short page with a remaining reported total must be probed once
            # more. Never replace the server total with the number received.
            if page.next_offset is None and offset >= page.total:
                break
        return (
            "observed",
            "Bounded depth check finished; total unchanged, completeness not claimed.",
        )

    def test(self, key):
        if key == "catalog":
            return self.discover()
        if key == "dns":
            addresses = socket.getaddrinfo(
                urlsplit(self.service.config.dsm_url).hostname, None
            )
            return (
                (
                    "passed",
                    "Local name resolution successful; addresses are not saved.",
                )
                if addresses
                else ("failed", "No local DNS response.")
            )
        if key == "versions":
            # Either permission may be denied independently of the other.
            for api, method, params in (
                ("SYNO.DSM.Info", "getinfo", {}),
                (
                    "SYNO.Core.Package",
                    "list",
                    {"ignore_hidden": False, "additional": []},
                ),
            ):
                if api not in self.catalog:
                    continue
                try:
                    data = self.call(api, method, params)
                except UserCancelled:
                    raise
                except SearchError:
                    continue
                if api == "SYNO.DSM.Info":
                    self.report["dsm_version"] = version_text(data)
                else:
                    for package in data.get("packages", []):
                        if (
                            isinstance(package, dict)
                            and package.get("id") == "SynoFinder"
                        ):
                            self.report["package_version"] = version_text(
                                package.get("version")
                            )
            return (
                "observed",
                "Versions taken only from readable fields; unknown values stay unknown.",
            )
        if key == "session":
            self.call("SYNO.FileStation.List", "list_share", {"offset": 0, "limit": 1})
            return (
                "passed",
                "Saved SID is accepted by the known reading FileStation call; no guaranteed expiry time.",
            )
        if key == "device":
            self.report["last_explicit_authentication"] = (
                self.service.sessions().last_auth_result
            )
            return "observed", (
                "Device trust present; validity needs a separate confirmed sign-in."
                if self.service.vault().device()
                else "No device trust saved."
            )
        if key.startswith("field:"):
            return self.field(key[6:])
        if key == "pagination":
            return self.pagination()
        if key == "pagination_deep":
            return self.pagination_deep()
        if key in ("shares", "directory", "folders"):
            {
                "shares": self.client.locations,
                "directory": self.client.directory,
                "folders": self.client.indexed_folders,
            }[key]()
            return (
                "passed",
                "Known reading API call successful; no further permissions derived.",
            )
        if key == "index_status":
            return (
                "inconclusive",
                "No proven reading status method in the allow list; reported API names alone are no evidence.",
            )
        page, raw = self.baseline()
        if not raw:
            return (
                "inconclusive",
                "No suitable search hits for positive and negative comparison cases.",
            )
        if key == "indicate":
            from ..api.client import INDICATE_API

            if INDICATE_API not in self.catalog:
                return (
                    "inconclusive",
                    "Indicate not available in the current API catalog.",
                )
            counts = self.client.indicate(self.keyword)
            self.report["native_counts"] = dict(
                indicate=counts.to_dict(),
                search_total=page.total,
                loaded_sample=len(raw),
            )
            return (
                "observed",
                "Native categories and technical Search.total recorded separately; no completeness derived from the counter.",
            )
        if key == "keyword":
            return (
                "observed",
                "Keyword search and response schema recorded; hit content not verified automatically.",
            )
        if key == "name":
            original = self.keyword
            witness = next((h for h in page.hits if not h.is_dir and h.name), None)
            if witness is None:
                return "inconclusive", "No file name as positive witness."
            from ..search.query import literal

            try:
                self.keyword = literal(witness.name, phrase=True)
                positive, _ = self.search(mode="name")
                self.keyword = (
                    literal(witness.name, phrase=True)
                    + " && !"
                    + literal(witness.name, phrase=True)
                )
                negative, _ = self.search(mode="name")
            finally:
                self.keyword = original
            if negative.hits:
                return (
                    "failed",
                    "Contradicting file name condition returned hits.",
                )
            if any(h.name.casefold() != witness.name.casefold() for h in positive.hits):
                return (
                    "inconclusive",
                    "File names can be tokenized; exact semantics not proven.",
                )
            if negative.total != 0 or negative.server_has_error or negative.unavailable_count:
                return "inconclusive", "Empty counter-check without proof of completeness."
            found = any(h.share_path == witness.share_path for h in positive.hits)
            return (
                (
                    "passed",
                    "Known file name found again; contradicting counter-attempt empty.",
                )
                if found
                else (
                    "inconclusive",
                    "Known file name witness missing in bounded sample.",
                )
            )
        if key == "content":
            found, _ = self.search(mode="content")
            witness = next((h for h in found.hits if h.doc_id and not h.is_dir), None)
            if witness is None:
                return "inconclusive", "No content witness for the highlight counter-check."
            fragments = self.client.highlight(witness, self.keyword)
            return (
                "observed",
                "Content search and highlight response recorded; without independently known document content no proof of effect.",
            )
        if key == "files":
            result, _ = self.search(criteria=[{"field": "SYNOMDIsDir", "value": "n"}])
            return (
                ("failed", "Ordner trotz Dateibedingung geliefert.")
                if any(h.is_dir for h in result.hits)
                else (
                    ("passed", "Sample contains only files.")
                    if result.hits
                    else ("inconclusive", "No positive file sample.")
                )
            )
        if key in ("phrase", "wildcard", "syntax", "exclusion"):
            from ..search.query import compile_query, literal

            original = self.keyword
            nonce = "sdsnomatch" + uuid.uuid4().hex
            expressions = {
                "phrase": literal(original, phrase=True),
                "wildcard": literal(original.split()[0]) + "*",
                "syntax": compile_query(
                    "("
                    + literal(original, phrase=True)
                    + " OR "
                    + nonce
                    + ") AND NOT "
                    + nonce
                ),
                "exclusion": "(" + literal(original, phrase=True) + ") && !" + nonce,
            }
            try:
                self.keyword = expressions[key]
                self.search()
            finally:
                self.keyword = original
            return (
                "inconclusive",
                "Syntax accepted or rejected recorded; without known positive and negative content witnesses no semantic proof.",
            )
        if key == "combined":
            witness = next(
                (
                    h
                    for h in page.hits
                    if not h.is_dir and h.size is not None and h.extension
                ),
                None,
            )
            if witness is None:
                return (
                    "inconclusive",
                    "No file, size or extension witness for combined criteria.",
                )
            conditions = [
                {"field": "SYNOMDIsDir", "value": "n"},
                encode(
                    {
                        "field": "SYNOMDFSSize",
                        "operator": "exact",
                        "value": str(witness.size),
                        "end": "",
                    }
                ),
                encode(
                    {
                        "field": "SYNOMDExtension",
                        "operator": "exact",
                        "value": witness.extension,
                        "end": "",
                    }
                ),
            ]
            positive, _ = self.search(criteria=conditions)
            negative, _ = self.search(
                criteria=conditions + [{"field": "SYNOMDIsDir", "value": "y"}]
            )
            if negative.hits or any(
                h.is_dir
                or h.size != witness.size
                or h.extension.casefold() != witness.extension.casefold()
                for h in positive.hits
            ):
                return (
                    "failed",
                    "Combined criteria or contradicting counter-attempt were not met.",
                )
            if negative.total != 0 or negative.server_has_error or negative.unavailable_count:
                return "inconclusive", "Empty combined counter-check without proof of completeness."
            if not any(h.share_path == witness.share_path for h in positive.hits):
                return (
                    "inconclusive",
                    "Known positive witness missing in bounded combined query.",
                )
            return (
                "passed",
                "File, byte size and extension confirmed together from metadata; contradicting counter-attempt empty.",
            )
        if key == "sort":
            a, _ = self.search(sort_direction="asc")
            b, _ = self.search(sort_direction="desc")
            scores_a = [h.relevance for h in a.hits]
            scores_b = [h.relevance for h in b.hits]
            if (
                len(scores_a) < 2
                or len(scores_b) < 2
                or None in scores_a + scores_b
                or len(set(scores_a + scores_b)) < 2
            ):
                return (
                    "inconclusive",
                    "No comparable varying relevance values for proof of sorting.",
                )
            ok = scores_a == sorted(scores_a) and scores_b == sorted(
                scores_b, reverse=True
            )
            return (
                "passed" if ok else "failed",
                "Sorting compared by the returned numeric relevance values.",
            )
        hit = page.hits[0]
        if key == "metadata":
            self.call(
                "SYNO.FileStation.List",
                "getinfo",
                {
                    "path": [hit.share_path],
                    "additional": ["size", "owner", "time", "type"],
                },
            )
            return "observed", "Datei-Metadaten lesbar; Schema bereinigt erfasst."
        if key == "highlight":
            hit = next(
                (h for h in page.hits if h.doc_id and h.nas_path and not h.is_dir), None
            )
            if not hit:
                return (
                    "inconclusive",
                    "No readable document hit with physical path and doc_id.",
                )
            fragments = self.client.highlight(hit, self.keyword)
            return (
                "observed",
                "Highlight response read; content is not saved.",
            )
        if key == "thumbnail":
            hit = next(
                (
                    h
                    for h in page.hits
                    if h.extension.casefold()
                    in ("jpg", "jpeg", "png", "webp", "tif", "tiff", "gif")
                ),
                None,
            )
            if not hit:
                return "inconclusive", "No image hit as preview test case."
            from ..preview.reader import image_preview

            image_preview(self.client.thumbnail(hit), self.cancelled)
            self.wire.records[-1]["binary_validated"] = True
            return (
                "observed",
                "Thumbnail decoded as image; image data are not saved.",
            )
        return "inconclusive", "No allowed check."

    def run(self, selected):
        selected = tuple(dict.fromkeys(selected))
        if any(key not in TESTS for key in selected):
            raise ConfigurationError("Unknown diagnosis test ID.")
        if "pagination_deep" in selected:
            self.report["pagination_deep"] = []
        if "pagination" in selected:
            self.report["pagination"] = []
            self.report["pagination_controls"] = []
        if "catalog" not in selected:
            selected = ("catalog",) + selected
        self.report["selected_tests"] = list(dict.fromkeys(self.report.get("selected_tests", []) + list(selected)))
        run_started = time.monotonic()
        for index, key in enumerate(selected):
            if self.cancelled.is_set():
                self.report["cancelled"] = True
                break
            start = time.monotonic()
            before = len(self.wire.records)
            try:
                status, message = self.test(key)
            except UserCancelled:
                self.report["cancelled"] = True
                if key not in {"pagination", "pagination_deep"}:
                    break
                status, message = (
                    "inconclusive",
                    "Pagination cancelled; observations so far are kept, completeness not confirmed.",
                )
            except SessionExpired:
                self.wire.stop_reason = "session_expired"
                status, message = (
                    "failed",
                    "DSM rejected the session; no sign-in triggered by the diagnosis.",
                )
            except ApiError as error:
                status, message = (
                    "failed",
                    f"DSM error code {error.code}; no effect claimed.",
                )
            except SearchError:
                status, message = (
                    "inconclusive",
                    "Precondition missing, budget reached or API not available; no effect claimed.",
                )
            except (OSError, ValueError, TypeError, KeyError, IndexError):
                status, message = (
                    "inconclusive",
                    "Response or local test case not comparable; no effect claimed.",
                )
            records = self.wire.records[before:]
            self.report["tests"].append(
                {
                    "id": key,
                    "label": TESTS[key],
                    "timestamp": time.time(),
                    "application_version": __version__,
                    "status": status,
                    "message": message,
                    "duration_ms": round((time.monotonic() - start) * 1000),
                    "requests": records,
                    "schemas": [r["schema"] for r in records if "schema" in r],
                    "plausibility": (
                        "metadata_witness"
                        if status == "passed" and key.startswith("field:")
                        else "read_or_partial_evidence"
                    ),
                }
            )
            for record in records:
                info = self.catalog.get(record["api"])
                accepted = (
                    record.get("dsm_success") is True
                    or record.get("binary_validated") is True
                )
                if info is not None and (
                    record.get("dsm_success") is not None or accepted
                ):
                    info["authentication"] = (
                        "checked with SID (source: see method catalog)"
                        if record.get("authenticated_request")
                        else "checked without SID"
                    )
                    info["permission"] = (
                        "allowed"
                        if accepted
                        else "denied" if record.get("dsm_code") == 105 else "failed"
                    )
                if record.get("dsm_success") is None and not accepted:
                    continue
                for method in self.report["methods"]:
                    if (method["api"], method["method"]) == (
                        record["api"],
                        record["method"],
                    ):
                        method["status"] = (
                            (DOCUMENTED_TESTED if ALLOWED[(method["api"], method["method"])].documented
                             else EXPERIMENTALLY_CONFIRMED)
                            if accepted
                            else NOT_SUPPORTED if record.get("dsm_code") in (102, 103, 104) else METHOD_FAILED
                        )
                        method["evidence"] = "Call accepted; filter effect: see the single test"
            self.progress(index + 1, len(selected), key, status)
            if self.wire.stop_reason:
                break
        self.report["elapsed_seconds"] = self.report.get("elapsed_seconds", 0) + time.monotonic() - run_started
        self.report["stop_reason"] = "cancelled" if self.cancelled.is_set() else self.wire.stop_reason
        self.report["cancelled"] = self.cancelled.is_set()
        self.report["request_count"] = len(self.wire.records)
        return self.report
