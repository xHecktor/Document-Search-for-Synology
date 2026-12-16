import copy
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from document_search.api.client import DsmClient, Session
from document_search.api_diagnostics.catalog import ALLOWED
from document_search.api_diagnostics.privacy import clean, schema
from document_search.api_diagnostics.runner import DiagnosticRunner, TESTS
from document_search.api_diagnostics.store import DiagnosticStore, compare, export
from document_search.api_diagnostics.transport import ObservedTransport
from document_search.api_diagnostics.session_trial import evidence, trial
from document_search.config.settings import Config
from document_search.search.criteria import FIELDS
from document_search.search.service import DocumentService
from document_search.errors import ConfigurationError, SessionExpired, UserCancelled
from tests.fakes import MemoryStore
from tests.test_client import hit

CATALOG = {
    api: {
        "path": "entry.cgi",
        "minVersion": 1,
        "maxVersion": (
            7 if api == "SYNO.API.Auth" else 2 if api == "SYNO.FileStation.List" else 1
        ),
        "requestFormat": "JSON" if api.startswith("SYNO.Finder") else "FORM",
    }
    for api in {a for a, m in ALLOWED}
    | {"SYNO.API.Auth", "SYNO.Unknown.ReadOnlyLookingName"}
}
CATALOG.pop("SYNO.Finder.FileIndexing.Indicate", None)


class Backend:
    def __init__(self):
        self.requests = []
        self.last_http_status = 200
        self.last_tls_verified = True
        self.ignored = False
        self.leak = False
        self.row = hit(
            "private-person-document.pdf", "/home/private-person/document.pdf"
        )
        for field, (label, kind) in FIELDS.items():
            self.row[field] = (
                1700000000
                if kind == "date"
                else (
                    12345
                    if kind in ("number", "size", "identity", "duration")
                    else "pdf" if kind == "extensions" else "private-author"
                )
            )

    def post(self, values):
        self.requests.append(dict(values))
        api = values["api"]
        method = values["method"]
        if api == "SYNO.API.Info":
            return {
                "success": True,
                "data": copy.deepcopy(
                    CATALOG
                    if values["query"] == "all"
                    else {values["query"]: CATALOG[values["query"]]}
                ),
            }
        if api == "SYNO.DSM.Info":
            return {
                "success": True,
                "data": {
                    "version": {"major": 7, "minor": 3, "build": 12345},
                    "hostname": "private-host",
                },
            }
        if api == "SYNO.Core.Package":
            return {
                "success": True,
                "data": {"packages": [{"id": "SynoFinder", "version": "1.5.1-1234"}]},
            }
        if api == "SYNO.FileStation.List":
            return {
                "success": True,
                "data": {
                    "shares": [
                        {"name": "private-user-home", "path": "/home/private-user"}
                    ]
                },
            }
        if api.endswith(".Search"):
            selected = True
            for clause in json.loads(values["criteria_list"]):
                if self.ignored:
                    continue
                import re

                raw = str(self.row.get(clause["field"], ""))
                want = re.sub(r"\\(.)", r"\1", clause["value"])
                if want.startswith("["):
                    low, high = want.strip("[]").split(" TO ")
                    selected &= (low == "*" or float(raw) >= float(low)) and (
                        high == "*" or float(raw) <= float(high)
                    )
                elif want.startswith("!") or want.startswith("* && !"):
                    word = want.split("!", 1)[1]
                    selected &= word.strip('"').casefold() not in raw.casefold()
                else:
                    selected &= want.strip('"').strip("*").casefold() in raw.casefold()
            offset = json.loads(values["from"])
            rows = [copy.deepcopy(self.row)] if selected and offset == 0 else []
            result = {
                "success": True,
                "data": {
                    "hits": rows,
                    "total": 5267,
                    "has_error": False,
                    "unavail": [],
                },
            }
            if self.leak:
                result["data"].update(
                    sid="session-private",
                    did="device-private",
                    password="example-password-private",
                    otp_code="654321",
                    cookies="cookie-private",
                )
            return result
        raise AssertionError("Unexpected method")


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.backend = Backend()
        self.store = MemoryStore()
        self.config = Config.from_settings(
            {"dsm_url": "https://nas.example.invalid", "username": "private-user"}
        )
        self.service = DocumentService(
            self.config,
            store=self.store,
            client_factory=lambda s: DsmClient(self.backend, session=s),
        )
        self.service.vault().save_session(Session("session-private", 1))
        self.service.vault().save_device("device-name-private", "device-private")
        self.event = threading.Event()

    def runner(self, **kwargs):
        return DiagnosticRunner(
            self.service, self.event, keyword="private-query", **kwargs
        )

    def test_api_info_all_catalogues_unknown_apis_without_guessing_methods(self):
        result = self.runner().run(("catalog",))
        self.assertEqual(set(result["catalog"]), set(CATALOG))
        self.assertEqual(self.backend.requests[0]["query"], "all")
        self.assertEqual(len(self.backend.requests), 1)
        self.assertFalse(
            any(
                m["api"] == "SYNO.Unknown.ReadOnlyLookingName"
                for m in result["methods"]
            )
        )

    def test_every_28_metadata_property_has_selectable_test(self):
        # This success fixture supplies a consistent total. The legacy backend's
        # deliberately inflated total is tested separately as inconclusive.
        original = self.backend.post
        def consistent(values):
            response = original(values)
            if values["api"].endswith(".Search"):
                response["data"]["total"] = len(response["data"]["hits"])
            return response
        self.backend.post = consistent
        self.assertEqual(len(FIELDS), 28)
        self.assertTrue(all("field:" + name in TESTS for name in FIELDS))
        for name in FIELDS:
            with self.subTest(field=name):
                result = self.runner().run(("field:" + name,))
                test = result["tests"][-1]
                self.assertEqual(test["status"], "passed", test["message"])
                searches = [
                    r for r in self.backend.requests if r["api"].endswith(".Search")
                ]
                self.assertGreaterEqual(len(searches), 3)

    def test_missing_reference_identity_cannot_confirm_a_field(self):
        original = self.backend.post
        def consistent_without_identity(values):
            response = original(values)
            if values["api"].endswith(".Search"):
                response["data"]["total"] = len(response["data"]["hits"])
                for hit in response["data"]["hits"]:
                    hit.pop("SYNOMDPath",None)
                    hit.pop("SYNOMDSharePath",None)
            return response
        self.backend.post = consistent_without_identity
        result = self.runner().run(("field:SYNOMDFSSize",))
        self.assertEqual(result["tests"][-1]["status"],"inconclusive")

    def test_inflated_total_cannot_confirm_negative_absence(self):
        result = self.runner().run(("field:SYNOMDFSSize",))
        self.assertEqual(result["tests"][-1]["status"], "inconclusive")

    def test_success_true_is_not_filter_proof_when_server_ignores_criteria(self):
        self.backend.ignored = True
        result = self.runner().run(("field:SYNOMDFSSize",))
        self.assertEqual(result["tests"][-1]["status"], "failed")

    def test_missing_metadata_and_millisecond_dates_are_inconclusive(self):
        del self.backend.row["SYNOMDTitle"]
        self.backend.row["SYNOMDFSCreationDate"] = 1700000000000
        result = self.runner().run(("field:SYNOMDTitle", "field:SYNOMDFSCreationDate"))
        self.assertTrue(all(t["status"] == "inconclusive" for t in result["tests"][1:]))

    def test_read_allowlist_blocks_authentication_and_mutations_even_if_reported(self):
        wire = ObservedTransport(self.backend, self.event)
        for api, method in [
            ("SYNO.API.Auth", "login"),
            ("SYNO.FileStation.List", "delete"),
            ("SYNO.Core.System", "reboot"),
            ("SYNO.Unknown.ReadOnlyLookingName", "get"),
        ]:
            with self.assertRaises(ConfigurationError):
                wire.post({"api": api, "method": method, "version": "1"})
        self.assertFalse(self.backend.requests)

    def test_budget_and_cancellation_prevent_further_requests(self):
        result = self.runner(request_budget=1).run(("catalog", "session"))
        self.assertEqual(len(self.backend.requests), 1)
        self.assertEqual(result["tests"][-1]["status"], "inconclusive")
        self.event.set()
        result = self.runner().run(("catalog", "keyword"))
        self.assertTrue(result["cancelled"])
        self.assertEqual(result["tests"], [])

    def test_default_report_and_all_export_formats_contain_no_private_values(self):
        self.backend.leak = True
        result = self.runner().run(
            ("catalog", "versions", "device", "keyword", "field:SYNOMDTitle")
        )
        forbidden = [
            "private-person",
            "private-user",
            "private-host",
            "private-author",
            "private-query",
            "session-private",
            "device-private",
            "device-name-private",
            "example-password-private",
            "654321",
            "cookie-private",
        ]
        with tempfile.TemporaryDirectory() as directory:
            store = DiagnosticStore(Path(directory) / "history.sqlite")
            store.save(result)
            for kind, suffix in (("json", "json"), ("html", "html"), ("errors", "txt")):
                path = Path(directory) / ("report." + suffix)
                export(store.history()[0], path, kind)
                content = path.read_text(encoding='utf-8')
                for secret in forbidden:
                    self.assertNotIn(secret, content)
            raw = (Path(directory) / "history.sqlite").read_bytes()
            for secret in forbidden:
                self.assertNotIn(secret.encode(), raw)
        self.assertEqual(result["dsm_version"], "7.3.12345")
        self.assertEqual(result["package_version"], "1.5.1-1234")

    def test_pagination_preserves_original_total_and_records_empty_end(self):
        result = self.runner(page_budget=3).run(("pagination",))
        observations = result["pagination"]
        self.assertEqual({r["size"] for r in observations}, {10, 20, 50, 100})
        self.assertTrue(all(r["dsm_total"] == 5267 for r in observations))
        self.assertTrue(any(r["empty_before_reported_end"] for r in observations))
        self.assertLessEqual(len(self.backend.requests), 21)
        self.assertEqual(result["tests"][-1]["status"], "observed")

    def test_history_retention_and_schema_comparison(self):
        report = self.runner().run(("catalog",))
        with tempfile.TemporaryDirectory() as directory:
            store = DiagnosticStore(Path(directory) / "history.sqlite")
            for index in range(23):
                row = copy.deepcopy(report)
                row["id"] = str(index)
                row["timestamp"] = time.time() + index
                store.save(row)
            self.assertEqual(len(store.history()), 20)
            old = copy.deepcopy(report)
            old["id"] = "old"
            old["timestamp"] = time.time() - 31 * 86400
            store.save(old)
            self.assertEqual(len(store.history()), 20)
            store.clear()
            self.assertEqual(store.history(), [])
        changed = copy.deepcopy(report)
        changed["catalog"]["SYNO.API.Auth"]["maxVersion"] = 8
        changed["tests"][0]["schemas"] = [{"type": "new"}]
        difference = compare(report, changed)
        self.assertIn("SYNO.API.Auth", difference["api_versions_changed"])
        self.assertIn("catalog", difference["response_schemas_changed"])
        status_only = copy.deepcopy(report)
        status_only["catalog"]["SYNO.API.Auth"]["permission"] = "denied"
        self.assertFalse(compare(report, status_only)["api_versions_changed"])

    def test_schema_is_structural_and_stable_for_sample_order(self):
        self.assertEqual(
            schema([{"a": 1}, {"b": "private"}]), schema([{"b": "different"}, {"a": 2}])
        )
        self.assertNotIn(
            "personalname", json.dumps(schema({"personalname": "anything"}))
        )
        self.assertEqual(
            clean({"sid": "private", "data": {"SYNOMDFSName": "private"}})["sid"],
            "[entfernt]",
        )

    def test_read_diagnosis_does_not_auto_login_with_saved_password(self):
        self.service.vault().remember_password("example-password-private")
        self.service.vault().invalidate_session()
        result = self.runner().run(("catalog", "session"))
        self.assertEqual(result["tests"][-1]["status"], "failed")
        self.assertFalse(
            any(r["api"] == "SYNO.API.Auth" for r in self.backend.requests)
        )

    def test_invalid_success_scalar_cannot_leak_into_sanitized_record(self):
        from unittest.mock import Mock

        transport = Mock()
        transport.last_http_status = 200
        transport.last_tls_verified = True
        transport.post.return_value = {"success": "private-person-name", "data": {}}
        wire = ObservedTransport(transport, self.event)
        wire.post(
            {"api": "SYNO.API.Info", "method": "query", "version": "1", "query": "all"}
        )
        self.assertNotIn("private-person-name", json.dumps(wire.records))
        self.assertIsNone(wire.records[0]["dsm_success"])

    def test_thumbnail_requires_decodable_image_and_records_json_errors(self):
        self.backend.row["SYNOMDExtension"] = "png"
        image = (Path(__file__).parent / "fixtures" / "ocr_scan.png").read_bytes()
        with patch.object(self.backend, "post_binary", create=True, return_value=image):
            report = self.runner().run(("thumbnail",))
        method = next(
            m for m in report["methods"] if m["api"] == "SYNO.Finder.File.Thumbnail"
        )
        self.assertEqual(method["status"], "experimentally_confirmed")
        self.assertTrue(report["tests"][-1]["requests"][-1]["binary_validated"])
        with patch.object(
            self.backend,
            "post_binary",
            create=True,
            return_value=b'{"success":false,"error":{"code":105}}',
        ):
            report = self.runner().run(("thumbnail",))
        self.assertEqual(report["tests"][-1]["status"], "failed")
        self.assertEqual(report["tests"][-1]["requests"][-1]["dsm_code"], 105)

    def test_store_closes_every_connection_instead_of_waiting_for_gc(self):
        import sqlite3
        from unittest.mock import Mock

        original = sqlite3.connect
        connections = []

        def tracked(*args, **kwargs):
            connection = original(*args, **kwargs)
            wrapper = Mock(wraps=connection)
            wrapper.__enter__ = Mock(return_value=connection)
            wrapper.__exit__ = Mock(side_effect=connection.__exit__)
            connections.append(wrapper)
            return wrapper

        with tempfile.TemporaryDirectory() as folder:
            with patch(
                "document_search.api_diagnostics.store.sqlite3.connect",
                side_effect=tracked,
            ):
                store = DiagnosticStore(Path(folder) / "history.sqlite")
                store.save(self.runner().run(("catalog",)))
                store.history()
                store.clear()
            self.assertTrue(connections)
            for connection in connections:
                connection.close.assert_called_once()

    def test_pagination_budget_keeps_id_and_partial_data_in_report(self):
        report = self.runner(request_budget=3).run(("pagination",))
        self.assertEqual(report["tests"][-1]["id"], "pagination")
        self.assertEqual(report["tests"][-1]["status"], "inconclusive")
        self.assertTrue(report["pagination"])
        self.assertIn("pagination_controls", report)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "partial.json"
            export(report, path)
            stored = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(stored["pagination"], report["pagination"])
            self.assertEqual(
                stored["pagination_controls"], report["pagination_controls"]
            )

    def test_cancelled_active_pagination_is_reported_with_collected_observations(self):
        original = self.backend.post

        def cancel_after_first_search(values):
            response = original(values)
            if values["api"].endswith(".Search"):
                self.event.set()
            return response

        with patch.object(self.backend, "post", side_effect=cancel_after_first_search):
            report = self.runner().run(("pagination",))
        self.assertTrue(report["cancelled"])
        self.assertEqual(report["tests"][-1]["id"], "pagination")
        self.assertEqual(report["tests"][-1]["status"], "inconclusive")
        self.assertEqual(len(report["pagination"]), 1)
        self.assertEqual(report["pagination_controls"], [])


class SessionTrialTests(unittest.TestCase):
    def test_only_comparable_uncontaminated_different_logins_authorize_keepalive(self):
        now = time.time()
        control = {
            "mode": "idle",
            "outcome": "expired",
            "dsm_code": 106,
            "duration_minutes": 15,
            "elapsed_seconds": 900,
            "configured_timeout_minutes": 15,
            "dsm_version": "7.3",
            "timestamp": now,
            "uncontaminated": True,
            "process_id": "synthetic",
            "auth_generation": 1,
        }
        treatment = {
            **control,
            "mode": "periodic",
            "outcome": "valid",
            "probes": 3,
            "auth_generation": 2,
        }
        rows = [{"scope": "scope", "session_trial": r} for r in (control, treatment)]
        self.assertIsNotNone(evidence(rows, "scope"))
        for change in (
            {"uncontaminated": False},
            {"dsm_version": "7.4"},
            {"auth_generation": 1},
            {"elapsed_seconds": 60},
            {"outcome": "network_or_permission_unknown"},
        ):
            with self.subTest(change=change):
                self.assertIsNone(
                    evidence(
                        [
                            rows[0],
                            {
                                "scope": "scope",
                                "session_trial": {**treatment, **change},
                            },
                        ],
                        "scope",
                    )
                )
        self.assertIsNone(evidence(rows, "other-scope"))
