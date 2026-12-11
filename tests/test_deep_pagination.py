import json
import threading
import unittest
from document_search.api.client import DsmClient, Session
from document_search.api_diagnostics.runner import DiagnosticRunner
from document_search.search.service import DocumentService
from document_search.config.settings import Config
from tests.fakes import MemoryStore
from tests.test_api_diagnostics import Backend
from tests.test_client import hit


class DeepBackend(Backend):
    def post(self, values):
        if values["api"] == "SYNO.Finder.FileIndexing.Search":
            self.requests.append(dict(values))
            offset, size = json.loads(values["from"]), json.loads(values["size"])
            rows = [
                hit(f"synthetic-{index}.pdf", f"/home/Drive/synthetic-{index}.pdf")
                for index in range(offset, min(offset + size, 1202))
            ]
            return {"success": True, "data": {"hits": rows, "total": 5267}}
        return super().post(values)


class DeepPaginationTests(unittest.TestCase):
    def test_short_page_at_1200_and_empty_page_at_1202_preserve_total_and_context(self):
        backend = DeepBackend()
        config = Config(dsm_url="https://nas.example.invalid", username="synthetic")
        service = DocumentService(
            config,
            store=MemoryStore(),
            client_factory=lambda session: DsmClient(backend, session=session),
        )
        service.vault().save_session(Session("synthetic-test-session", 1))
        report = DiagnosticRunner(service, threading.Event(), keyword="synthetic").run(
            ("pagination_deep",)
        )
        summary = report["pagination_deep_summary"]
        observations = report["pagination_deep"]
        self.assertEqual(summary["first_short_page"], 1200)
        self.assertEqual(summary["first_empty_page"], 1202)
        self.assertTrue(all(row["dsm_total"] == 5267 for row in observations))
        self.assertEqual(len({row["query_id"] for row in observations}), 1)
        self.assertEqual(
            [row["query_serial"] for row in observations],
            list(range(len(observations))),
        )
        self.assertEqual(observations[-1]["distinct_seen"], 1202)
        self.assertLessEqual(len(observations), 18)
        self.assertEqual(summary["completeness"], "unbestätigt")
