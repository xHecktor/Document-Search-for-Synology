import json
import threading
import time
import unittest
from document_search.api.client import DsmClient, Session
from document_search.config.settings import Config
from document_search.drive.api import FILES_API, LABELS_API
from document_search.errors import TransportError
from document_search.search.nas_query import NasQuery
from document_search.search.service import DocumentService
from tests.fakes import MemoryStore
from tests.test_drive_api import item


class Backend:
    def __init__(self):
        self.calls = []
        self.available = True
        self.error = None
    def post(self, values):
        self.calls.append(values.copy())
        if values["api"] == "SYNO.API.Info":
            return dict(success=True, data={FILES_API: dict(path="entry.cgi", minVersion=1, maxVersion=2)} if self.available else {})
        if values["api"] == LABELS_API:
            return dict(success=True, data=dict(items=[dict(label_id="label-a", name="Beispiel", color="#123456", position=0)]))
        if self.error:
            if isinstance(self.error, Exception):
                raise self.error
            return dict(success=False, error=dict(code=self.error))
        return dict(success=True, data=dict(items=[item(1, labels=["label-a"])], total=1))


class DriveServiceTests(unittest.TestCase):
    def setUp(self):
        self.backend = Backend()
        self.service = DocumentService(Config(dsm_url="https://nas.example.invalid", username="synthetic"), store=MemoryStore(), client_factory=lambda session: DsmClient(self.backend, session=session))
        self.service.vault().save_session(Session("synthetic", time.time() + 600, True))
        self.event = threading.Event()
    def tearDown(self):
        self.service.close()

    def test_empty_label_query_uses_one_files_query_without_location_or_finder(self):
        query = NasQuery(labels=("label-a",))
        for _ in range(2):
            available, result, warnings = self.service.drive_search(query, self.event)
            self.assertTrue(available)
            self.assertTrue(result.complete)
            self.assertEqual(len(result.hits), 1)
        calls = self.backend.calls
        self.assertEqual(sum(c["api"] == "SYNO.API.Info" for c in calls), 1)
        self.assertEqual(sum(c["api"] == LABELS_API for c in calls), 1)
        searches = [c for c in calls if c["api"] == FILES_API]
        self.assertEqual(len(searches), 2)
        for values in searches:
            self.assertNotIn("location", values)
            self.assertEqual(json.loads(values["labels"]), ["label-a"])
            self.assertNotIn("keyword", values)
        self.assertFalse(any("Finder" in c["api"] or "Auth" in c["api"] for c in calls))

    def test_missing_label_is_explicit_and_never_looks_like_empty_success(self):
        available, result, _ = self.service.drive_search(NasQuery(labels=("removed",)), self.event)
        self.assertFalse(result.complete)
        self.assertEqual(result.reason, "Kennzeichnung nicht mehr vorhanden")
        self.assertFalse(any(c["api"] == FILES_API for c in self.backend.calls))

    def test_unavailable_or_denied_is_cached_without_second_login(self):
        for absent in (True, False):
            self.backend.available = not absent
            self.backend.error = 105
            self.service._drive_capability = None
            self.backend.calls.clear()
            for _ in range(2):
                available, _, _ = self.service.drive_search(NasQuery(text="Beispiel"), self.event)
                self.assertFalse(available)
            self.assertEqual(sum(c["api"] == "SYNO.API.Info" for c in self.backend.calls), 1)
            self.assertFalse(any("Auth" in c["api"] for c in self.backend.calls))

    def test_optional_drive_network_failure_keeps_existing_connection_evidence(self):
        self.service.sessions().state = "connected"
        self.backend.error = TransportError("Zeitüberschreitung", kind="timeout")
        available, result, _ = self.service.drive_search(NasQuery(text="Beispiel"), self.event)
        self.assertTrue(available)
        self.assertFalse(result.complete)
        self.assertEqual(self.service.sessions().state, "connected")
