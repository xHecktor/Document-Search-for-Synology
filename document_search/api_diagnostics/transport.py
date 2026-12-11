"""Bounded observable transport with a non-bypassable method allowlist."""

import time
import json
from .catalog import ALLOWED
from .privacy import clean, schema, parameters
from ..errors import ConfigurationError, UserCancelled, TransportError


class ObservedTransport:
    def __init__(
        self,
        inner,
        cancelled,
        *,
        max_requests=180,
        seconds=300,
        capture=None,
        secrets=(),
    ):
        self.inner, self.cancelled = inner, cancelled
        self.maximum, self.deadline = max_requests, time.monotonic() + seconds
        self.records = []
        self.capture, self.secrets = capture, secrets
        self.last_response = None
        self.catalog = None
        self.stop_reason = None
        self.transient_failures = 0

    def _call(self, values, binary=False):
        guard = getattr(self, "before_request", None)
        if guard:
            guard()
        if (values.get("api"), values.get("method")) not in ALLOWED:
            raise ConfigurationError(
                "Diagnose verweigert eine nicht freigegebene Methode."
            )
        if self.catalog is not None:
            info = self.catalog.get(values["api"])
            if (
                not info
                or not info.get("path")
                or not str(values.get("version", "")).isdigit()
                or not info["minVersion"]
                <= int(values["version"])
                <= info["maxVersion"]
            ):
                raise ConfigurationError(
                    "API, Pfad oder Version im aktuellen Katalog nicht verfügbar."
                )
        if self.cancelled.is_set():
            self.stop_reason = "cancelled"
            raise UserCancelled()
        if not self.stop_reason and len(self.records) >= 2 and all(r.get("dsm_code") == 1600 or r.get("transport_error") == "transient" for r in self.records[-2:]):
            self.stop_reason = "paused_repeated_transient_errors"
        if not self.stop_reason and len(self.records) >= self.maximum:
            self.stop_reason = "request_budget"
        if not self.stop_reason and time.monotonic() >= self.deadline:
            self.stop_reason = "time_budget"
        if self.stop_reason:
            raise ConfigurationError(
                "Diagnosebudget erreicht; übrige Prüfungen nicht ausgeführt."
            )
        start = time.monotonic()
        record = {
            "api": values["api"],
            "method": values["method"],
            "api_version": values.get("version"),
            "parameters": parameters(values),
            "authenticated_request": "_sid" in values,
            "http_status": None,
            "dsm_success": None,
            "dsm_code": None,
        }
        self.last_response = None
        original_timeout = getattr(self.inner, "timeout", None)
        if type(original_timeout) in (int, float) and original_timeout > 0:
            self.inner.timeout = min(
                original_timeout, max(0.001, self.deadline - start)
            )
        try:
            value = (
                self.inner.post_binary(values) if binary else self.inner.post(values)
            )
            if binary:
                record["response"] = {"binary_bytes": len(value)}
                record["schema"] = {"type": "binary"}
                if value.lstrip().startswith(b"{"):
                    try:
                        payload = json.loads(value.decode("utf-8"))
                    except (ValueError, UnicodeError):
                        payload = None
                    if isinstance(payload, dict):
                        record["response"] = clean(payload)
                        record["schema"] = schema(payload)
                        record["dsm_success"] = (
                            payload.get("success")
                            if type(payload.get("success")) is bool
                            else None
                        )
                        error = payload.get("error")
                        if isinstance(error, dict) and type(error.get("code")) is int:
                            record["dsm_code"] = error["code"]
            else:
                self.last_response = value
                record["dsm_success"] = (
                    value.get("success") if type(value.get("success")) is bool else None
                )
                error = value.get("error")
                record["dsm_code"] = (
                    error.get("code")
                    if isinstance(error, dict) and type(error.get("code")) is int
                    else None
                )
                data = value.get("data", {})
                if isinstance(data, dict):
                    record["hits"] = (
                        len(data["hits"])
                        if isinstance(data.get("hits"), list)
                        else None
                    )
                    record["dsm_total"] = (
                        data.get("total") if type(data.get("total")) is int else None
                    )
                record["response"] = clean(value)
                record["schema"] = schema(value)
                if self.capture:
                    self.capture.save(
                        {"request": values, "response": value}, self.secrets
                    )
            return value
        except TransportError as error:
            record["transport_error"] = (
                "transient" if error.retryable else "non_transient"
            )
            raise
        finally:
            if type(original_timeout) in (int, float) and original_timeout > 0:
                self.inner.timeout = original_timeout
            record["http_status"] = getattr(self.inner, "last_http_status", None)
            record["tls_verified"] = getattr(self.inner, "last_tls_verified", None)
            record["duration_ms"] = round((time.monotonic() - start) * 1000)
            self.records.append(record)
            if values["api"] != "SYNO.API.Info":
                transient = record.get("dsm_code") == 1600 or record.get("transport_error") == "transient"
                self.transient_failures = self.transient_failures + 1 if transient else 0
                if self.transient_failures >= 2:
                    self.stop_reason = "paused_repeated_transient_errors"

    def post(self, values):
        return self._call(values)

    def post_binary(self, values, **kwargs):
        return self._call(values, True)
