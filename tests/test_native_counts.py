"""Synthetic acceptance responses, never represented as live NAS measurements."""

import json
import threading
import time
import unittest
from PySide6.QtWidgets import QApplication
from document_search.i18n import using_region
from document_search.api.client import DsmClient, Session, INDICATE_API
from document_search.search.counts import NativeCounts
from document_search.search.nas_query import NasQuery
from document_search.ui.results_status import SearchResultsStatus
from PySide6.QtWidgets import QLabel
from document_search.errors import ProtocolError
from tests.test_client import FakeTransport, page, hit


class NativeCountTests(unittest.TestCase):
    def test_original_indicate_parameters_use_complete_active_context(self):
        response = dict(
            success=True, data=dict(file=348, document=348, image=0, audio=0, video=0)
        )
        transport = FakeTransport(response)
        client = DsmClient(transport, session=Session("synthetic", time.time() + 60))
        criteria = [
            dict(field="SYNOMDExtension", value="pdf"),
            dict(field="SYNOMDFSSize", value="[100 TO *]"),
        ]
        counts = client.indicate("Urlaub", mode="name", criteria=criteria)
        request = transport.count_requests[0]
        self.assertEqual(request["api"], INDICATE_API)
        self.assertEqual(
            set(request),
            {
                "api",
                "version",
                "method",
                "_sid",
                "file_type",
                "keyword",
                "criteria_list",
                "search_weight_list",
            },
        )
        self.assertEqual(
            json.loads(request["file_type"]),
            ["file", "document", "audio", "image", "video"],
        )
        self.assertEqual(json.loads(request["criteria_list"]), criteria)
        self.assertEqual(json.loads(request["keyword"]), "Urlaub")
        self.assertEqual(counts.file, 348)
        self.assertEqual(counts.document, 348)

    def test_search_total_never_stops_before_an_observed_empty_page(self):
        transport = FakeTransport(
            page([hit()], 1), page([hit("Zwei.pdf", "/other.pdf")], 1), page([], 1)
        )
        client = DsmClient(transport, session=Session("synthetic", time.time() + 60))
        pages = list(client.pages("Urlaub", size=1, max_pages=5))
        self.assertEqual([len(p.hits) for p in pages], [1, 1, 0])
        self.assertEqual([p.total for p in pages], [1, 1, 1])
        self.assertEqual([json.loads(r["from"]) for r in transport.requests], [0, 1, 2])

    def test_count_values_are_strict_not_coerced_or_inferred_from_categories(self):
        for values in [
            dict(file=True, document=1, image=0, audio=0, video=0),
            dict(file=1),
            dict(file=-1, document=1, image=0, audio=0, video=0),
        ]:
            with self.subTest(values=values), self.assertRaises(ProtocolError):
                NativeCounts.parse(values)

    def test_confirmed_native_totals_match_the_two_user_provided_acceptance_cases(self):
        self.enterContext(using_region("de_DE"))
        app = QApplication.instance() or QApplication([])
        for technical, native, categories in [
            (5267, 1202, (467, 669, 0, 7)),
            (1527, 348, (348, 0, 0, 0)),
        ]:
            label = QLabel()
            widget = SearchResultsStatus(label)
            counts = NativeCounts(
                native, categories[0], categories[2], categories[1], categories[3]
            )
            widget.present(
                files=10,
                folders=0,
                visible=10,
                total=technical,
                loading=True,
                incomplete=False,
                mismatch=False,
                native_counts=counts,
                count_state="confirmed",
            )
            self.assertIn(
                "1.202 file(s)" if native == 1202 else "348 file(s)",
                widget.summary.text(),
            )
            self.assertNotIn("5.267", widget.summary.text())
            self.assertIn("5.267" if technical == 5267 else "1.527", widget.extra)
            widget.present(
                files=10,
                folders=0,
                visible=10,
                total=technical,
                loading=False,
                incomplete=False,
                mismatch=False,
                count_state="unavailable",
            )
            self.assertIn("unknown", widget.summary.text())
            widget.close()
            label.close()
