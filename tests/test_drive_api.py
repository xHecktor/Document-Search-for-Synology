import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest
from document_search.api.client import DsmClient
from document_search.auth.session import Session
from document_search.drive.api import DriveApi, encode_search, to_hit
from document_search.errors import ConfigurationError, TransportError, UserCancelled


def item(identity, **values):
    return dict(file_id=str(identity), name="Beispiel ä.pdf", display_path="/shared-with-me/Beispiel ä.pdf", type="file", size=200, **values)


class Fake:
    def __init__(self, pages):
        self.pages, self.calls = iter(pages), []

    def post(self, values):
        self.calls.append(values.copy())
        value = next(self.pages)
        if isinstance(value, Exception):
            raise value
        return dict(success=True, data=value)


def api(pages):
    return DriveApi(DsmClient(Fake(pages), session=Session("synthetic", 1000, True)))


class DriveApiTests(unittest.TestCase):
    def test_page_total_is_not_a_total_and_values_are_json(self):
        drive = api([dict(items=[item(1), item(2)], total=2), dict(items=[item(3)], total=1)])
        result = drive.search_pages(dict(keyword="ä & #", limit=2, min_size=100, labels=["2", "3"]))
        self.assertTrue(result.complete)
        self.assertEqual(len(result.hits), 3)
        self.assertEqual([json.loads(c["offset"]) for c in drive.client.transport.calls], [0, 2])
        for call in drive.client.transport.calls:
            self.assertEqual(json.loads(call["filter"]), dict(include_transient=True))
            self.assertEqual(json.loads(call["keyword"]), "ä & #")
            self.assertEqual(json.loads(call["min_size"]), 100)
            self.assertEqual(json.loads(call["labels"]), ["2", "3"])

    def test_empty_page_and_later_timeout(self):
        for second, complete in ((dict(items=[], total=5000), True), (TransportError("Zeitüberschreitung", kind="timeout"), False)):
            drive = api([dict(items=[item(1)]), second])
            result = drive.search_pages(dict(limit=1))
            self.assertEqual(result.complete, complete)
            self.assertEqual(len(result.hits), 1)
            self.assertEqual(bool(result.reason), not complete)

    def test_limit_cancel_and_repeated_page_are_incomplete(self):
        drive = api([dict(items=[item(1)])])
        self.assertFalse(drive.search_pages(dict(limit=1), max_hits=1).complete)
        drive = api([dict(items=[item(1)]), dict(items=[item(1)])])
        self.assertIn("wiederholt", drive.search_pages(dict(limit=1)).reason)
        drive = api([])
        drive.cancelled.set()
        self.assertEqual(drive.search_pages({}).reason, "abgebrochen")

    def test_hit_identity_owner_labels_and_folder_size(self):
        value = item("unique", owner=dict(name="Beispielnutzer"), labels=["7"], modified_time=100)
        hit = to_hit(value)
        self.assertEqual((hit.source, hit.doc_id, hit.match_source), ("drive", "drive:unique", "drive"))
        self.assertEqual(hit.labels, ("7",))
        self.assertEqual(dict(hit.metadata)["Besitzer"], "Beispielnutzer")
        value.update(type="dir", size=0)
        self.assertIsNone(to_hit(value).size)
        with self.assertRaises(ConfigurationError):
            encode_search(dict(filter=dict(min_size=1)))

    def test_labels_sorted_and_no_location_when_explicitly_omitted(self):
        drive = api([dict(items=[dict(label_id="b", name="B", position=2, color="#FF0000"), dict(label_id="a", name="A", position=1, color="invalid")])])
        self.assertEqual([r["label_id"] for r in drive.labels()], ["a", "b"])
        self.assertNotIn("location", encode_search(dict(location=None, labels=["a"])))

    def test_download_publishes_only_complete_and_cleans_partial(self):
        for mode in ("ok", "limit", "cancel", "network"):
            drive = api([])
            def stream(values, **kwargs):
                self.assertEqual(json.loads(values["files"]), ["id:example"])
                yield b"abc"
                if mode == "cancel":
                    drive.cancelled.set()
                if mode == "network":
                    raise TransportError("Unterbrochen")
                yield b"def"
            drive.client.transport.stream = stream
            with tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / "example.pdf"
                if mode == "ok":
                    self.assertEqual(drive.download("example", target, max_bytes=6).read_bytes(), b"abcdef")
                else:
                    with self.assertRaises((ConfigurationError, UserCancelled, TransportError)):
                        drive.download("example", target, max_bytes=4 if mode == "limit" else 6)
                    self.assertFalse(target.exists())
                self.assertFalse(target.with_name(target.name + ".part").exists())

    def test_request_budget_scopes_restore_and_keep_partial_pages(self):
        drive = api([dict(items=[item(1)]), dict(items=[]), dict(items=[])])
        with drive.request_budget(2):
            with drive.request_budget(1):
                result = drive.search_pages(dict(limit=1))
                self.assertEqual(len(result.hits), 1)
                self.assertFalse(result.complete)
                self.assertIn("Request limit", result.reason)
            self.assertTrue(drive.search_pages({}).complete)
            self.assertFalse(drive.search_pages({}).complete)
        self.assertTrue(drive.search_pages({}).complete)
        self.assertEqual(drive.request_count, 3)
        self.assertEqual(len(drive.client.transport.calls), 3)
        for invalid in (0, -1, True, 1.5):
            with self.subTest(maximum=invalid), self.assertRaises(ConfigurationError):
                with drive.request_budget(invalid):
                    pass

    def test_session_retry_consumes_request_budget(self):
        from document_search.errors import SessionExpired
        from unittest.mock import Mock
        drive = api([SessionExpired("Sitzung abgelaufen"), dict(items=[])])
        drive.client.renew_session = Mock(return_value=Session("renewed", 1000, True))
        with drive.request_budget(1):
            result = drive.search_pages({})
        self.assertFalse(result.complete)
        self.assertIn("Request limit", result.reason)
        self.assertEqual(len(drive.client.transport.calls), 1)
        self.assertEqual(drive.request_count, 1)
