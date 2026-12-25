"""Bounded observable transport with a non-bypassable method allowlist."""

import time
import json
from .catalog import ALLOWED
from .privacy import clean, schema, parameters
from ..errors import ConfigurationError, UserCancelled, TransportError


def _transient(record):
    return record.get("dsm_code") == 1600 or record.get("transport_error") == "transient"


def _success(value):
    return value.get("success") if type(value.get("success")) is bool else None


def _error_code(value):
    error = value.get("error")
    return error["code"] if isinstance(error, dict) and type(error.get("code")) is int else None


def _note_binary(record, value):
    """Record the size, or the cleaned content if the NAS answered with JSON instead."""
    record["response"] = {"binary_bytes": len(value)}
    record["schema"] = {"type": "binary"}
    if not value.lstrip().startswith(b"{"):
        return
    try:
        payload = json.loads(value.decode("utf-8"))
    except (ValueError, UnicodeError):
        return
    record["response"] = clean(payload)
    record["schema"] = schema(payload)
    record["dsm_success"] = _success(payload)
    record["dsm_code"] = _error_code(payload)


def _note_answer(record, value):
    record["dsm_success"] = _success(value)
    record["dsm_code"] = _error_code(value)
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

    def _check_allowed(self, values):
        if (values.get("api"), values.get("method")) not in ALLOWED:
            raise ConfigurationError(
                "Diagnosis refuses a method that is not allowed."
            )
        if self.catalog is None:
            return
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
                "API, path or version not available in the current catalog."
            )

    def _check_budget(self):
        if self.cancelled.is_set():
            self.stop_reason = "cancelled"
            raise UserCancelled()
        if not self.stop_reason:
            if len(self.records) >= 2 and all(map(_transient, self.records[-2:])):
                self.stop_reason = "paused_repeated_transient_errors"
            elif len(self.records) >= self.maximum:
                self.stop_reason = "request_budget"
            elif time.monotonic() >= self.deadline:
                self.stop_reason = "time_budget"
        if self.stop_reason:
            raise ConfigurationError(
                "Diagnosis budget reached; remaining checks not run."
            )

    def _call(self, values, binary=False):
        guard = getattr(self, "before_request", None)
        if guard:
            guard()
        self._check_allowed(values)
        self._check_budget()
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
                _note_binary(record, value)
            else:
                self.last_response = value
                _note_answer(record, value)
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
                self.transient_failures = self.transient_failures + 1 if _transient(record) else 0
                if self.transient_failures >= 2:
                    self.stop_reason = "paused_repeated_transient_errors"

    def post(self, values):
        return self._call(values)

    def post_binary(self, values, **kwargs):
        return self._call(values, True)
