"""Saved searches written by 0.11.2 load and send the identical NAS request.

One deliberate exception, recorded in the fixture: “does not contain” is sent as
"* && !wert" instead of "!wert". The old form returned no hits at all on the
NAS (checked on a real NAS); the saved condition itself is unchanged.
"""

import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest

from document_search.api.client import DsmClient, Session
from document_search.config.saved_searches import SavedSearches
from document_search.config.settings import Config
from document_search.search.nas_query import NasQuery
from document_search.search.service import DocumentService
from tests.fakes import MemoryStore
from tests.test_client import FakeTransport, page

FIXTURES = Path(__file__).resolve().parent / "fixtures"
EXPECTED = json.loads((FIXTURES / "requests-0112.json").read_text(encoding="utf-8"))


def request_for(query):
    """The request DocumentService sends for a NasQuery, as in the 0.11.2 recording."""
    transport = FakeTransport(page([]))
    service = DocumentService(
        Config.from_settings({"dsm_url": "https://nas.example.invalid", "username": "t"}),
        store=MemoryStore(),
        client_factory=lambda s: DsmClient(transport, session=s),
    )
    service.vault().save_session(Session("sid", time.time() + 600))
    service.search(
        query.text, query.mode, 0, threading.Event(), size=50, filters=query,
        query_id="q", query_serial=1,
    )
    request = transport.requests[0]
    return {key: request[key] for key in EXPECTED[next(iter(EXPECTED))]}


def documents():
    folder = Path(tempfile.mkdtemp())
    store = SavedSearches(folder / "saved-searches.json")
    shutil.copy(FIXTURES / "saved-searches-0112.json", store.path)
    try:
        return store.documents()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class SavedRequestTests(unittest.TestCase):
    def test_every_saved_search_sends_the_recorded_request(self):
        loaded = documents()
        self.assertEqual(set(loaded), set(EXPECTED))
        for name, entry in loaded.items():
            with self.subTest(name=name):
                query = NasQuery.from_dict(entry["nas_query"])
                self.assertEqual(request_for(query), EXPECTED[name])

    def test_old_syntax_and_content_fields_survive(self):
        loaded = documents()
        self.assertEqual(loaded["Boolean alt"]["nas_query"]["syntax"], "boolean")
        content = NasQuery.from_dict(loaded["Inhalt"]["nas_query"])
        items = content.summary_items()
        self.assertTrue(any(i.key == "content_all" and not i.editable for i in items))
        self.assertEqual(NasQuery().syntax, "simple")


if __name__ == "__main__":
    unittest.main()
