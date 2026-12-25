"""The single read checks of the diagnosis: which answers prove what."""
import threading
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from document_search.api_diagnostics.runner import DiagnosticRunner
from document_search.errors import ApiError, SessionExpired, TransportError


def hit(name="report.pdf", **values):
    return NS(**{**dict(name=name, share_path="/docs/" + name, nas_path="/volume1/docs/" + name, is_dir=False, size=5, extension="pdf",
                        doc_id="1", relevance=2.0), **values})


def page(*hits, **values):
    return NS(**{**dict(hits=list(hits), total=len(hits), server_has_error=False, unavailable_count=0, next_offset=None), **values})


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.answers = []
        vault = NS(session=lambda: None, device=lambda: None)
        self.client = NS(transport=NS(), renew_session=None, highlight=lambda *a: self.calls.append("highlight"), locations=lambda: self.calls.append("locations"),
                         directory=lambda: self.calls.append("directory"), indexed_folders=lambda: self.calls.append("folders"),
                         thumbnail=lambda h: b"image", indicate=lambda k: NS(to_dict=lambda: {"file": 1}))
        self.service = NS(config=NS(dsm_url="https://nas.example.invalid", username="example"), vault=lambda: vault,
                          client=lambda session: self.client, sessions=lambda: NS(last_auth_result=None))
        self.runner = DiagnosticRunner(self.service, threading.Event(), keyword="report")
        self.runner.search = self.search

    def search(self, **options):
        self.calls.append((self.runner.keyword, options))
        return self.answers.pop(0), []

    def status(self, key, *answers, base=None):
        self.runner.base, self.runner.raw = base or page(hit()), [{}]
        self.answers = list(answers)
        return self.runner.test(key)


class SingleCheckTests(RunnerCase):
    def test_checks_without_search(self):
        with patch("document_search.api_diagnostics.runner.socket.getaddrinfo", side_effect=[[1], []]):
            self.assertEqual([self.status("dns")[0], self.status("dns")[0]], ["passed", "failed"])
        self.assertEqual([self.status(key)[0] for key in ("shares", "directory", "folders")], ["passed"] * 3)
        self.assertEqual(self.calls, ["locations", "directory", "folders"])
        self.assertEqual(self.status("index_status")[0], "inconclusive")
        self.assertEqual(self.status("device"), ("observed", "No device trust saved."))
        self.assertEqual(self.status("other"), ("inconclusive", "No allowed check."))

    def test_versions_are_read_independently(self):
        self.runner.catalog = {"SYNO.DSM.Info": {}, "SYNO.Core.Package": {}}
        packages = {"packages": [1, {"id": "x"}, {"id": "SynoFinder", "version": "1.5"}]}
        with patch.object(self.runner, "call", side_effect=[ApiError(105), packages]):
            self.assertEqual(self.status("versions")[0], "observed")
        self.assertEqual((self.runner.report["dsm_version"], self.runner.report["package_version"]), ("unknown", "1.5"))
        self.runner.catalog = {}
        self.assertEqual(self.status("versions")[0], "observed")

    def test_no_hits_leave_every_search_check_open(self):
        self.runner.base, self.runner.raw = page(), []
        self.assertEqual({self.runner.test(key)[1] for key in ("name", "sort", "metadata", "other")},
                         {"No suitable search hits for positive and negative comparison cases."})

    def test_native_counts(self):
        self.assertEqual(self.status("indicate"), ("inconclusive", "Indicate not available in the current API catalog."))
        self.runner.catalog = {"SYNO.Finder.FileIndexing.Indicate": {}}
        self.assertEqual(self.status("indicate")[0], "observed")
        self.assertEqual(self.runner.report["native_counts"], {"indicate": {"file": 1}, "search_total": 1, "loaded_sample": 1})
        self.assertEqual(self.status("keyword")[0], "observed")

    def test_file_name(self):
        cases = [
            ((page(hit()), page()), "passed", "Known file name found again; contradicting counter-attempt empty."),
            ((page(), page()), "inconclusive", "Known file name witness missing in bounded sample."),
            ((page(hit()), page(hit())), "failed", "Contradicting file name condition returned hits."),
            ((page(hit("other.pdf")), page()), "inconclusive", "File names can be tokenized; exact semantics not proven."),
            ((page(hit()), page(total=1)), "inconclusive", "Empty counter-check without proof of completeness."),
        ]
        for answers, status, message in cases:
            with self.subTest(message=message):
                self.assertEqual(self.status("name", *answers), (status, message))
                self.assertEqual(self.runner.keyword, "report")
        self.assertEqual(self.calls[0][1], {"mode": "name"})
        self.assertIn("&& !", self.calls[1][0])
        self.assertEqual(self.status("name", base=page(hit(is_dir=True)))[1], "No file name as positive witness.")

    def test_content_and_files(self):
        self.assertEqual(self.status("content", page(hit()))[0], "observed")
        self.assertEqual(self.calls[-1], "highlight")
        self.assertEqual(self.status("content", page(hit(doc_id="")))[0], "inconclusive")
        for found, status in ((page(hit()), "passed"), (page(hit(is_dir=True)), "failed"), (page(), "inconclusive")):
            self.assertEqual(self.status("files", found)[0], status)

    def test_syntax_checks_restore_the_keyword(self):
        with patch("document_search.api_diagnostics.runner.uuid.uuid4", return_value=NS(hex="0" * 32)):
            for key in ("phrase", "wildcard", "syntax", "exclusion"):
                self.assertEqual(self.status(key, page())[0], "inconclusive")
                self.assertEqual(self.runner.keyword, "report")
        nonce = "sdsnomatch" + "0" * 32
        self.assertEqual([call[0] for call in self.calls][:2] + [self.calls[3][0]], ['"report"', "report*", '("report") && !' + nonce])
        self.assertIn(nonce, self.calls[2][0])

    def test_combined_criteria(self):
        cases = [
            ((page(hit()), page()), "passed"), ((page(), page()), "inconclusive"), ((page(hit()), page(total=2)), "inconclusive"),
            ((page(hit()), page(hit())), "failed"), ((page(hit(size=6)), page()), "failed"), ((page(hit(extension="txt")), page()), "failed"),
        ]
        for answers, status in cases:
            self.assertEqual(self.status("combined", *answers)[0], status)
        self.assertEqual([c["field"] for c in self.calls[1][1]["criteria"]], ["SYNOMDIsDir", "SYNOMDFSSize", "SYNOMDExtension", "SYNOMDIsDir"])
        self.assertEqual(self.status("combined", base=page(hit(size=None)))[1], "No file, size or extension witness for combined criteria.")

    def test_sorting(self):
        low, high = hit(relevance=1.0), hit(relevance=2.0)
        self.assertEqual(self.status("sort", page(low, high), page(high, low))[0], "passed")
        self.assertEqual(self.status("sort", page(high, low), page(high, low))[0], "failed")
        for answers in ((page(low), page(high, low)), (page(low, low), page(low, low)), (page(low, hit(relevance=None)), page(high, low))):
            self.assertEqual(self.status("sort", *answers)[0], "inconclusive")
        self.assertEqual([c[1] for c in self.calls[:2]], [{"sort_direction": "asc"}, {"sort_direction": "desc"}])

    def test_metadata_highlight_and_thumbnail(self):
        with patch.object(self.runner, "call") as call:
            self.assertEqual(self.status("metadata")[0], "observed")
        self.assertEqual(call.call_args.args[2]["path"], ["/docs/report.pdf"])
        self.assertEqual(self.status("highlight")[0], "observed")
        self.assertEqual(self.status("highlight", base=page(hit(nas_path="")))[0], "inconclusive")
        self.assertEqual(self.status("thumbnail"), ("inconclusive", "No image hit as preview test case."))
        self.runner.wire.records.append({})
        with patch("document_search.preview.reader.image_preview") as preview:
            self.assertEqual(self.status("thumbnail", base=page(hit(extension="JPG")))[0], "observed")
        self.assertEqual((preview.call_args.args[0], self.runner.wire.records), (b"image", [{"binary_validated": True}]))


class RunTests(RunnerCase):
    def record(self, **values):
        self.runner.wire.records.append(dict(api="SYNO.DSM.Info", method="getinfo", **values))

    def run_with(self, action, selected=("versions",)):
        self.runner.catalog = {"SYNO.DSM.Info": {"authentication": "unchecked", "permission": "unchecked"}}
        with patch.object(self.runner, "test", side_effect=action):
            return self.runner.run(selected)

    def method(self):
        return next(m for m in self.runner.report["methods"] if (m["api"], m["method"]) == ("SYNO.DSM.Info", "getinfo"))

    def test_errors_become_states(self):
        for error, status, text in ((SessionExpired(), "failed", "no sign-in triggered"), (ApiError(105), "failed", "error code 105"),
                                    (TransportError("x"), "inconclusive", "budget reached"), (KeyError("x"), "inconclusive", "not comparable")):
            self.setUp()
            report = self.run_with(error)
            self.assertEqual(report["tests"][0]["status"], status)
            self.assertIn(text, report["tests"][0]["message"])
            self.assertEqual(len(report["tests"]), 1 if isinstance(error, SessionExpired) else 2)
        self.assertEqual(report["stop_reason"], None)

    def test_method_states_follow_the_answers(self):
        for values, permission, status in (
                (dict(dsm_success=True, authenticated_request=True), "allowed", "experimentally_confirmed"),
                (dict(dsm_success=False, dsm_code=105), "denied", "failed"), (dict(dsm_success=False, dsm_code=103), "failed", "not_supported"),
                (dict(dsm_success=None, binary_validated=True), "allowed", "experimentally_confirmed")):
            self.setUp()

            def action(key, values=values):
                if key == "versions":
                    self.record(**values)
                return "passed", "x"
            report = self.run_with(action)
            self.assertEqual((self.runner.catalog["SYNO.DSM.Info"]["permission"], self.method()["status"]), (permission, status))
            self.assertEqual(report["request_count"], 1)
        self.setUp()
        before = self.method()["status"]
        self.run_with(lambda key: self.record(dsm_success=None) or ("passed", "x"))
        self.assertEqual((self.runner.catalog["SYNO.DSM.Info"]["permission"], self.method()["status"]), ("unchecked", before))

    def test_unusable_hits_leave_the_checks_of_a_single_file_open(self):
        self.runner.base, self.runner.raw = page(), [{}]
        for key in ("metadata", "highlight", "thumbnail"):
            with patch.object(self.runner, "discover", return_value=("passed", "x")):
                test = self.runner.run((key,))["tests"][-1]
            self.assertEqual((test["status"], test["message"]), ("inconclusive", "Response or local test case not comparable; no effect claimed."))

    def test_cancelling_before_a_check_stops_the_run(self):
        self.runner.cancelled.set()
        report = self.run_with(None)
        self.assertEqual((report["tests"], report["stop_reason"], report["cancelled"]), ([], "cancelled", True))


if __name__ == "__main__":
    unittest.main()
