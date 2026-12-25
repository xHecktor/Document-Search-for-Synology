"""Which browser requests the observer lets through, and what it records of answers."""
import json
import threading
import unittest
import urllib.parse
from types import SimpleNamespace as NS

from document_search.api_diagnostics.browser_observation import BrowserObservation, ReviewedRead
from document_search.errors import ConfigurationError

ORIGIN = "https://nas.example.invalid"
READ = ReviewedRead("SYNO.FileStation.List", "getinfo", "documented", ("data", "files"), "path", "share_path")


class Request:
    def __init__(self, **values):
        vars(self).update(values)


class Core:
    @staticmethod
    def same_origin(url, origin):
        return url.startswith(origin + "/")

    @staticmethod
    def api_calls(url, body):
        if "compound" in url:
            return [{"api": "SYNO.DSM.Info", "method": "getinfo"}, {"api": 1}]
        if "broken" in url:
            raise ValueError
        return [dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))]


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.observer = BrowserObservation(Core, ORIGIN, threading.Event(), approvals=[READ])

    def route(self, url, method="GET", body=None, kind="xhr"):
        done = []
        request = Request(url=url if "://" in url else ORIGIN + url, method=method, post_data=body, resource_type=kind)
        self.observer.route(NS(request=request, abort=lambda: done.append("abort"), continue_=lambda: done.append("continue")))
        self.assertEqual(len(done), 1)
        self.last = request
        return done[0]

    def api(self, api, method, path="/webapi/entry.cgi", verb="GET", **values):
        return self.route(path + "?" + urllib.parse.urlencode(dict(api=api, method=method, **values)), verb)

    def answer(self, value, *, length=None, raw=None):
        raw = json.dumps(value).encode() if raw is None else raw
        headers = {} if length == "" else {"content-length": str(len(raw) if length is None else length)}
        self.observer.response(NS(request=self.last, headers=headers, body=lambda: raw))
        return self.observer.report["results"][-1]

    def test_only_static_files_and_start_pages_of_the_nas_load(self):
        for url, kind, expected in (("/webman/a.js", "script", "continue"), ("/webman/a.js?v=1.2", "script", "continue"), ("/webman/a.js?x=1", "script", "abort"),
                                    ("/webman/a.js", "xhr", "abort"), ("/other/a.js", "script", "abort"), ("/webman/a.exe", "script", "abort"),
                                    ("/", "document", "continue"), ("/webman/index.cgi", "document", "continue"), ("/?x=1", "document", "abort"),
                                    ("https://other.example.invalid/", "document", "abort")):
            with self.subTest(url=url, kind=kind):
                self.assertEqual(self.route(url, kind=kind), expected)
        self.assertEqual(self.route("/webman/a.js", "POST", kind="script"), "abort")
        self.assertEqual((self.observer.attempts, self.observer.report["results"]), (0, []))

    def test_only_approved_reads_run(self):
        self.assertEqual(self.api("SYNO.FileStation.List", "getinfo", _sid="x"), "continue")
        self.assertEqual(self.api("SYNO.DSM.Info", "getinfo"), "abort")
        self.assertEqual(self.api("SYNO.FileStation.List", "getinfo", "/webapi/other.cgi"), "abort")
        self.assertEqual(self.api("SYNO.FileStation.List", "getinfo", verb="PUT"), "abort")
        rows = self.observer.report["results"]
        self.assertEqual([(r["id"], r["status"], r["reason"]) for r in rows], [("drive_shared-1", "incomplete", "observed_read")]
                         + [(f"drive_shared-{n}", "not_tested", "unknown_method") for n in (2, 3, 4)])
        self.assertNotIn("_sid", str(rows))
        self.assertEqual((self.observer.report["request_count"], self.observer.attempts), (1, 4))

    def test_unreadable_and_combined_requests_are_refused(self):
        self.assertEqual(self.api("SYNO.FileStation.List", "getinfo", compound="x"), "abort")
        self.assertEqual([r["api"] for r in self.observer.report["results"]], ["SYNO.DSM.Info"])
        self.assertEqual(self.api("SYNO.FileStation.List", "getinfo", broken="x"), "abort")
        self.assertEqual(self.api("x y", "getinfo"), "abort")
        self.assertEqual(self.route("/webapi/entry.cgi?api=a&api=b"), "abort")
        self.assertEqual(self.route("/webapi/entry.cgi", "POST", "[1]"), "abort")
        self.assertEqual(self.route("/webapi/entry.cgi", "POST", '{"api": "SYNO.DSM.Info", "method": "getinfo"}'), "abort")
        self.assertEqual(len(self.observer.report["results"]), 2)

    def test_sign_in_needs_permission_and_never_registers_the_device(self):
        login = ("SYNO.API.Auth", "login", "/webapi/auth.cgi", "POST")
        self.assertEqual(self.api(*login), "abort")
        self.observer.allow_login = True
        self.assertEqual(self.api(*login), "continue")
        self.assertEqual(self.api(*login, enable_device_token="yes"), "abort")
        self.assertEqual(self.api(*login, device_name="x"), "abort")
        self.assertEqual((self.observer.report["results"], self.observer.report["request_count"]), ([], 1))

    def test_the_budget_ends_the_observation(self):
        self.observer.maximum = 1
        self.api("SYNO.DSM.Info", "getinfo")
        self.assertEqual(self.route("/"), "abort")
        self.assertEqual(self.observer.report["stop_reason"], "request_budget")

    def read(self, value=None, **options):
        self.api("SYNO.FileStation.List", "getinfo")
        return self.answer(value, **options)

    def test_answers_are_reduced_to_schema_and_counts(self):
        row = self.read({"data": {"files": [{"path": "/docs/a"}, {"path": "/docs/a"}, {"path": 2}, {"path": None}, 3]}})
        self.assertEqual((row["identity_count"], row["response_schema"]["type"]), (2, "object"))
        self.assertNotIn("docs", str(row))
        for options in (dict(length=""), dict(length=-1), dict(length=2**21), dict(raw=b"x" * (2**20 + 1), length=1), dict(raw=b"{")):
            self.assertNotIn("response_schema", self.read(**options))
        self.assertNotIn("identity_count", self.read({"data": {}}))
        self.assertNotIn("identity_count", self.read({"data": {"files": [{"path": "/x"}] * 1001}}))
        self.answer({"error": {"code": 119}})
        self.assertFalse(self.observer.closed)

    def test_error_codes_end_the_observation(self):
        self.assertEqual(self.read({"error": {"code": 1600}})["api_error"], 1600)
        self.assertNotIn("api_error", self.read({"error": {"code": True}}))
        self.read({"error": {"code": 1600}})
        self.assertEqual((self.observer.closed, self.observer.report["stop_reason"]), (True, "paused_repeated_transient_errors"))
        self.setUp()
        self.read({"error": {"code": 119}})
        self.assertEqual((self.observer.closed, self.observer.report["stop_reason"], self.observer.report["error_codes"]), (True, "session_expired", [119]))

    def test_the_report_compares_sources_by_count_only(self):
        self.read({"data": {"files": [{"path": "/docs/a"}, {"path": "/docs/b"}]}})
        self.observer.source = "drive_owned"
        self.read({"data": {"files": [{"path": "/docs/a"}]}})
        report = self.observer.finish()
        self.assertEqual(report["results"][-1], dict(id="overlap-drive_shared-drive_owned", status="incomplete", identity_count=1))
        self.assertEqual((report["status"], report["stop_reason"]), ("incomplete", "observation_only"))
        self.assertEqual(self.route("/"), "abort")

    def test_approvals_need_evidence(self):
        for approval in (1, ReviewedRead("x y", "get", "x"), ReviewedRead("SYNO.DSM.Info", "a-b", "x"), ReviewedRead("SYNO.DSM.Info", "getinfo", "")):
            with self.assertRaisesRegex(ConfigurationError, "without proven semantics"):
                BrowserObservation(Core, ORIGIN, threading.Event(), approvals=[approval])
        with self.assertRaisesRegex(ConfigurationError, "shared namespace"):
            BrowserObservation(Core, ORIGIN, threading.Event(), approvals=[ReviewedRead("SYNO.DSM.Info", "getinfo", "x", ("data",))])
        with self.assertRaisesRegex(ConfigurationError, "budget"):
            BrowserObservation(Core, ORIGIN, threading.Event(), requests=0)


if __name__ == "__main__":
    unittest.main()
