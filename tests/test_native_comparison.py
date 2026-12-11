import json
import tempfile
import unittest
from pathlib import Path
from document_search.api_diagnostics.native import (
    import_native,
    application_parameters,
    compare_native,
)
from document_search.search.nas_query import NasQuery
from document_search.errors import ConfigurationError


class NativeComparisonTests(unittest.TestCase):
    def test_synthetic_request_comparison_preserves_equality_but_removes_private_values(
        self,
    ):
        query = NasQuery(
            text="private-search",
            extra_criteria=(
                dict(
                    field="SYNOMDComposer",
                    operator="contains",
                    value="Private Name",
                    end="",
                ),
            ),
        )
        own = application_parameters(query)
        request = dict(
            own,
            _sid="secret-sid",
            device_id="secret-device",
            my_private_document="private-path",
        )
        request["size"] = 50
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "native.json"
            path.write_text(
                json.dumps(
                    {
                        "parameters": request,
                        "reference": {
                            "category": "all_files",
                            "files": 1202,
                            "api_total": 5267,
                            "dsm_version": "90080",
                            "package_version": "1.9.0-0900",
                        },
                    }
                ), encoding='utf-8'
            )
            reference = import_native(path)
            self.assertNotIn("_sid", reference.params)
            report = compare_native(
                reference, own, counts={"received": 1202, "api_total": 5267}
            )
        states = {row["parameter"]: row["state"] for row in report["parameters"]}
        self.assertEqual(states["criteria_list"], "Gleich")
        self.assertEqual(states["size"], "Abweichend")
        text = json.dumps(report)
        for secret in (
            "private-search",
            "Private Name",
            "secret-sid",
            "secret-device",
            "private-path",
            "my_private_document",
        ):
            self.assertNotIn(secret, text)
        self.assertEqual(report["reference"]["files"], 1202)
        self.assertIn("Unbestätigt", report["completeness"])

    def test_local_har_is_not_replayed_and_credentials_are_removed(self):
        payload = {
            "log": {
                "entries": [
                    {
                        "request": {
                            "url": "https://private.example.invalid/webapi/entry.cgi?_sid=secret",
                            "postData": {
                                "mimeType": "application/x-www-form-urlencoded",
                                "text": "api=SYNO.Finder.FileIndexing.Search&method=search&version=1&keyword=%22synthetic%22&passwd=secret",
                            },
                        }
                    }
                ]
            }
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "local.har"
            path.write_text(json.dumps(payload), encoding='utf-8')
            reference = import_native(path)
        self.assertEqual(reference.params["keyword"], "synthetic")
        self.assertNotIn("passwd", reference.params)
        self.assertNotIn("_sid", reference.params)
        self.assertNotIn("secret", repr(reference))

    def test_invalid_inputs_and_version_change_never_become_filter_proof(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "reference.json"
            for data in (
                "{",
                json.dumps({"api": "SYNO.FileStation.Delete", "method": "delete"}),
                json.dumps({"version": "private-secret"}),
            ):
                path.write_text(data, encoding='utf-8')
                with self.assertRaises(ConfigurationError):
                    import_native(path)
            path.write_text(
                json.dumps(
                    {"keyword": "synthetic", "reference": {"package_version": "1.8.0"}}
                ), encoding='utf-8'
            )
            reference = import_native(path)
            report = compare_native(
                reference,
                application_parameters(NasQuery(text="synthetic")),
                current_versions={"package_version": "1.9.0"},
            )
            self.assertFalse(report["versions_match"])
            self.assertIn("Überprüfungsbedürftig", report["verification"])
            with self.assertRaises(ConfigurationError):
                import_native(Path(folder) / "missing.json")
