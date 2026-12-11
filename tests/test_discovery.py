import json
import os
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from document_search.drive.discovery import discover
from document_search.api.client import DsmClient, Session
from document_search.auth.credentials import CredentialVault
from tests.fakes import MemoryStore
from tests.test_client import FakeTransport
from document_search.errors import ProtocolError


class DiscoveryTests(unittest.TestCase):
    def test_folder_page_only_accepts_direct_real_directories_and_paginates(self):
        api = "SYNO.FileStation.List"
        transport = FakeTransport(
            {"success": True, "data": {api: {"minVersion": 1, "maxVersion": 2}}},
            {"success": True, "data": {"total": 10, "files": [
                dict(name="Drive", path="/home/Drive", isdir=True),
                dict(name="file.pdf", path="/home/file.pdf", isdir=False),
                dict(name="Other", path="/other/Other", isdir=True),
                dict(name="..", path="/home/..", isdir=True),
            ]}},
        )
        client = DsmClient(transport, session=Session("synthetic", 1000), clock=lambda: 100)
        page = client.folders("/home", offset=2)
        self.assertEqual([row["path"] for row in page["folders"]], ["/home/Drive"])
        self.assertEqual(page["next_offset"], 6)
        request = transport.requests[-1]
        self.assertEqual(request["method"], "list")
        self.assertEqual(request["folder_path"], "/home")
        self.assertEqual(request["filetype"], "dir")
        self.assertEqual(json.loads(request["limit"]), 200)
        self.assertEqual(request["version"], "2")

    def test_invalid_folder_paths_never_make_network_requests(self):
        transport = FakeTransport()
        client = DsmClient(transport, session=Session("synthetic", 1000))
        for path in ("/", "/home/../secret", "/home//Drive", "/home/Drive/", "/home\\Drive", "/home\x00"):
            with self.subTest(path=path), self.assertRaises(ProtocolError):
                client.folders(path)
        self.assertEqual(transport.requests, [])

    def test_empty_folder_page_stops_even_if_server_reports_more(self):
        api = "SYNO.FileStation.List"
        transport = FakeTransport(
            {"success": True, "data": {api: {"minVersion": 1, "maxVersion": 1}}},
            {"success": True, "data": {"total": 100, "files": []}},
        )
        page = DsmClient(transport, session=Session("synthetic", 1000), clock=lambda: 100).folders("/home")
        self.assertIsNone(page["next_offset"])

    def test_session_is_reused_across_vault_instances_without_local_expiry(self):
        store = MemoryStore()
        first = CredentialVault(
            store, "https://nas.example.invalid", "tester", clock=lambda: 100
        )
        first.save_session(Session("synthetic-session", 900))
        second = CredentialVault(
            store, "https://nas.example.invalid", "tester", clock=lambda: 101
        )
        self.assertEqual(second.session().sid, "synthetic-session")
        third = CredentialVault(
            store, "https://nas.example.invalid", "tester", clock=lambda: 901
        )
        self.assertEqual(third.session().sid, "synthetic-session")

    def test_share_listing_is_read_only_and_returns_logical_prefixes(self):
        api = "SYNO.FileStation.List"
        transport = FakeTransport(
            {"success": True, "data": {api: {"minVersion": 1, "maxVersion": 2}}},
            {
                "success": True,
                "data": {
                    "shares": [
                        {"name": "home", "path": "/volume1/home"},
                        {"name": "Büro", "path": "/volume2/Büro"},
                    ]
                },
            },
        )
        client = DsmClient(transport, session=Session("test", 1000), clock=lambda: 100)
        rows = client.locations()
        self.assertEqual([row["path"] for row in rows], ["/home", "/Büro"])
        self.assertEqual(transport.requests[-1]["method"], "list_share")

    def test_share_listing_uses_only_implemented_advertised_versions(self):
        api = "SYNO.FileStation.List"
        for low, high, expected in ((1, 1, "1"), (2, 2, "2"), (1, 9, "2")):
            with self.subTest(low=low, high=high):
                transport = FakeTransport(
                    {
                        "success": True,
                        "data": {api: {"minVersion": low, "maxVersion": high}},
                    },
                    {"success": True, "data": {"shares": []}},
                )
                client = DsmClient(
                    transport, session=Session("synthetic", 1000), clock=lambda: 100
                )
                self.assertEqual(client.locations(), ())
                self.assertEqual(transport.requests[-1]["version"], expected)

    @unittest.skipUnless(os.name == "nt", "Windows native discovery requires Windows")
    def test_windows_discovery_runs_without_private_drive_databases(self):
        result = discover()
        self.assertIsInstance(result, tuple)
        self.assertTrue(all(row.kind in {"local", "smb"} for row in result))
