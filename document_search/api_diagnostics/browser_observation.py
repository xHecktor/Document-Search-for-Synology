"""Conservative independent browser observation, without application semantics.

Uses the existing browser decoder. Reviewed methods are explicit program data;
neither imported reports nor JSON catalogs can grant network capabilities.
"""

from dataclasses import dataclass
import hashlib
import hmac
import json
import re
import secrets
import time
import urllib.parse

from .privacy import API_NAME, SECRET, schema
from .reports import INCOMPLETE, NOT_TESTED, new_report, validate_report
from ..errors import ConfigurationError

SOURCES = {"drive_shared", "drive_owned", "universal_search"}


@dataclass(frozen=True)
class ReviewedRead:
    api: str
    method: str
    evidence: str
    # Paths and identity fields must be established from reviewed live/source
    # evidence, not inferred from an API name. Empty means no identity claims.
    items_path: tuple = ()
    identity_field: str = ""
    identity_namespace: str = ""


class BrowserObservation:
    def __init__(self, core, origin, cancelled, *, approvals=(), requests=100, seconds=600):
        if type(requests) is not int or not 1 <= requests <= 1000 or type(seconds) is not int or not 1 <= seconds <= 1800:
            raise ConfigurationError("Beobachtungsbudget ungültig.")
        self.core, self.origin, self.cancelled = core, origin, cancelled
        self.maximum, self.deadline = requests, time.monotonic() + seconds
        self.started = time.monotonic()
        self.source = "drive_shared"
        self.allow_login = False
        self.approvals = {}
        for approval in approvals:
            if not isinstance(approval, ReviewedRead) or not isinstance(approval.api, str) or not API_NAME.fullmatch(approval.api) or not isinstance(approval.method, str) or not re.fullmatch(r"[A-Za-z_]{1,40}", approval.method) or not isinstance(approval.evidence, str) or not approval.evidence:
                raise ConfigurationError("Lesefreigabe ohne belegte Semantik abgewiesen.")
            if approval.items_path and (not approval.identity_field or not re.fullmatch(r"[a-z_]{1,50}", approval.identity_namespace)):
                raise ConfigurationError("Identitätsvergleich benötigt einen geprüften gemeinsamen Namensraum.")
            self.approvals[(approval.api, approval.method)] = approval
        self.pending = {}
        self.tokens = {source: set() for source in SOURCES}
        self.salt = secrets.token_bytes(32)
        self.report = new_report(application_name="synology_drive", check_type="source_observation", tool="drive-observer")
        self.report["run_evidence"] = dict(maximum_requests=requests, maximum_seconds=seconds)
        self.report["limitations"] = ["unknown_methods_blocked", "response_not_observed", "identity_tokens_per_run"]
        self.closed = False
        self.attempts = 0
        self.failures = 0

    def gate(self):
        reason = ("cancelled" if self.cancelled.is_set() else "time_budget" if time.monotonic() >= self.deadline else "request_budget" if self.attempts >= self.maximum else None)
        if reason:
            self.report["stop_reason"] = self.report["stop_reason"] or reason
        return not self.closed and reason is None

    @staticmethod
    def envelope(url, body):
        """Reject ambiguous duplicate routing before using the shared decoder."""
        def unique(pairs):
            result = {}
            for key, val in pairs:
                if key in result:
                    raise ValueError
                result[key] = val
            return result
        if body and len(body) > 1024*1024:
            raise ValueError
        values = unique(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query, keep_blank_values=True))
        if body:
            extra = json.loads(body, object_pairs_hook=unique) if body.lstrip().startswith(("{", "[")) else unique(urllib.parse.parse_qsl(body, keep_blank_values=True))
            if not isinstance(extra, dict) or values.keys() & extra.keys():
                raise ValueError
            values.update(extra)
        # The observer deliberately refuses RPC envelopes. The unchanged
        # Universal Search audit still supports its separately tested decoder.
        if values.get("api") == "SYNO.Entry.Request" or "compound" in values:
            raise ValueError
        return values

    def route(self, route):
        request = route.request
        if not self.gate():
            route.abort()
            return
        if not self.core.same_origin(request.url, self.origin):
            route.abort()  # never forward credentials or active API calls elsewhere
            return
        path = urllib.parse.urlsplit(request.url).path
        if "/webapi/" not in path:
            query = urllib.parse.parse_qsl(urllib.parse.urlsplit(request.url).query, keep_blank_values=True)
            cache_only = all(k in {"v", "version"} and re.fullmatch(r"[0-9._-]{1,32}", v) for k,v in query)
            static = path.startswith(("/webman/", "/web_images/", "/scripts/")) and path.endswith((".js", ".css", ".png", ".svg", ".ico", ".woff", ".woff2", ".html"))
            if request.method == "GET" and cache_only and request.resource_type in {"document", "script", "stylesheet", "image", "font"} and static:
                route.continue_()
            elif request.method == "GET" and not query and path in {"", "/", "/webman/", "/webman/index.cgi"}:
                route.continue_()
            else:
                route.abort()
            return
        self.attempts += 1
        try:
            values = self.envelope(request.url, request.post_data)
            calls = self.core.api_calls(request.url, request.post_data)
            if len(calls) != 1:
                raise ValueError
            api, method = values.get("api"), values.get("method")
            if not isinstance(api, str) or not API_NAME.fullmatch(api) or not isinstance(method, str) or not re.fullmatch(r"[A-Za-z_]{1,40}", method):
                raise ValueError
        except (ValueError, TypeError, RecursionError):
            # Observe only bounded, sanitized intent names from an RPC. The
            # entire envelope is still refused; no inner method is executed.
            try:
                for call in self.core.api_calls(request.url, request.post_data)[:32]:
                    self.record_intent(call)
            except (ValueError, TypeError, RecursionError):
                pass
            route.abort()
            return
        pair = api, method
        # A reviewed API name does not authorize an arbitrary CGI path or verb.
        # Other dispatchers require a separate source review in this standalone
        # observer; recording their intent does not grant execution rights.
        endpoints = {"/webapi/entry.cgi"}
        if pair == ("SYNO.API.Info", "query"):
            endpoints.add("/webapi/query.cgi")
        elif pair == ("SYNO.API.Auth", "login"):
            endpoints.add("/webapi/auth.cgi")
        if path not in endpoints or request.method not in {"GET", "POST"}:
            self.record_intent(values)
            route.abort()
            return
        # Only ordinary explicitly enabled login. No device registration or
        # foreign cookies/SIDs are loaded; values never enter the report.
        if pair == ("SYNO.API.Auth", "login"):
            consent = str(values.get("enable_device_token", "no")).lower() in {"no", "false", "0"}
            if self.allow_login and consent and not any(k in values for k in ("device_id", "device_name", "device_token")):
                self.report["request_count"] += 1
                route.continue_()
            else:
                route.abort()
            return
        row = self.record_intent(values)
        if row is None:
            route.abort()
            return
        if pair not in self.approvals:
            route.abort()
            return
        row["status"] = "incomplete"
        row["reason"] = "observed_read"
        self.pending[request] = (row, self.approvals[pair], self.source)
        self.report["request_count"] += 1
        route.continue_()

    def record_intent(self, values):
        api, method = values.get("api"), values.get("method")
        if len(self.report["results"]) >= self.maximum or not isinstance(api, str) or not API_NAME.fullmatch(api) or not isinstance(method, str) or not re.fullmatch(r"[A-Za-z_]{1,40}", method):
            return None
        row = dict(id=self.source + "-" + str(len(self.report["results"])+1), api=api, method=method,
                   status=NOT_TESTED, reason="unknown_method", parameter_schema=self.bounded_schema({k:v for k,v in values.items() if not SECRET.search(k)}))
        self.report["results"].append(row)
        return row

    def bounded_schema(self, value):
        result = schema(value)
        if len(json.dumps(result).encode()) > 512:
            if "schema_truncated" not in self.report["limitations"]:
                self.report["limitations"].append("schema_truncated")
            return {"type": result["type"]}
        return result

    def response(self, response):
        pending = self.pending.pop(response.request, None)
        if pending is None or self.closed:
            return
        row, approval, source = pending
        try:
            length = response.headers.get("content-length")
            if length is None or not 0 <= int(length) <= 1024*1024:
                return
            raw = response.body()
            if len(raw) > 1024*1024:
                return
            value = json.loads(raw)
            row["response_schema"] = self.bounded_schema(value)
            error = value.get("error", {}) if isinstance(value, dict) else {}
            if isinstance(error, dict) and type(error.get("code")) is int and 0 <= error["code"] <= 999999:
                row["api_error"] = error["code"]
                self.report["error_codes"].append(error["code"])
                if error["code"] in (106, 107, 119):
                    self.report["stop_reason"] = "session_expired"
                    self.closed = True
                self.failures = self.failures + 1 if error["code"] == 1600 else 0
                if self.failures >= 2:
                    self.report["stop_reason"] = "paused_repeated_transient_errors"
                    self.closed = True
            if not approval.items_path or not approval.identity_field:
                return
            items = value
            for key in approval.items_path:
                items = items[key]
            if isinstance(items, list) and len(items) <= 1000:
                for item in items:
                    identity = item.get(approval.identity_field) if isinstance(item, dict) else None
                    if type(identity) in (str, int):
                        self.tokens[source].add((approval.identity_namespace, hmac.new(self.salt, str(identity).encode(), hashlib.sha256).digest()))
                row["identity_count"] = len(self.tokens[source])
        except (ValueError, TypeError, KeyError, OverflowError):
            pass

    def finish(self):
        # The UI loop can stop on its cancellation event before gate() is
        # called again. Preserve that terminal reason even with no further API.
        self.gate()
        self.closed = True
        self.pending.clear()
        self.report["elapsed_seconds"] = round(time.monotonic()-self.started, 3)
        self.report["status"] = "incomplete" if self.report["request_count"] else "not_tested"
        self.report["stop_reason"] = self.report["stop_reason"] or "observation_only"
        for first, second in (("drive_shared", "drive_owned"), ("drive_shared", "universal_search")):
            namespaces = {ns for ns, token in self.tokens[first]} & {ns for ns, token in self.tokens[second]}
            if namespaces and len(self.report["results"]) < 2000:
                self.report["results"].append(dict(id="overlap-" + first + "-" + second, status=INCOMPLETE, identity_count=len(self.tokens[first] & self.tokens[second])))
        self.tokens.clear()
        return validate_report(self.report)
