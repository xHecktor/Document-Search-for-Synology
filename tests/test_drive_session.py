import json
import threading
import unittest
from unittest.mock import Mock

from document_search.api.client import DsmClient, Session
from document_search.drive.api import DriveApi, FILES_API
from document_search.errors import ApiError, ConfigurationError, SessionExpired, UserCancelled
from tests.test_client import FakeTransport, page, hit


class DriveSessionTests(unittest.TestCase):
    def client(self, transport):
        return DsmClient(transport, session=Session("synthetic-app-sid", 1000, True))

    def test_drive_and_universal_use_the_same_sid_without_login(self):
        transport = FakeTransport(page([hit()]), {"success": True, "data": {"items": []}})
        client = self.client(transport)
        client.search("synthetisch")
        DriveApi(client).request("search", {"keyword": "synthetisch", "location": "shared_with_me"})
        self.assertEqual([r["_sid"] for r in transport.requests], ["synthetic-app-sid"]*2)
        self.assertEqual([r["api"] for r in transport.requests], ["SYNO.Finder.FileIndexing.Search", FILES_API])
        self.assertEqual(json.loads(transport.requests[1]["location"]), "shared_with_me")

    def test_session_codes_renew_once_using_existing_callback(self):
        for code in (106, 119):
            with self.subTest(code=code):
                transport = FakeTransport({"success": False, "error": {"code": code}}, {"success": True, "data": {"items": []}})
                client = self.client(transport)
                client.renew_session = Mock(return_value=Session("synthetic-renewed-sid", 1000, True))
                DriveApi(client).request("search", {"keyword": "Test"})
                client.renew_session.assert_called_once_with()
                self.assertEqual([r["_sid"] for r in transport.requests], ["synthetic-app-sid", "synthetic-renewed-sid"])
                self.assertTrue(all(r["api"] == FILES_API for r in transport.requests))

    def test_repeated_expiry_does_not_loop_or_login(self):
        transport = FakeTransport(*[{"success": False, "error": {"code": 119}}]*2)
        client = self.client(transport)
        client.renew_session = Mock(return_value=Session("synthetic-renewed-sid", 1000, True))
        with self.assertRaises(SessionExpired):
            DriveApi(client).request("list", {"path": "id:synthetic-folder"})
        client.renew_session.assert_called_once_with()
        self.assertEqual(len(transport.requests), 2)

    def test_permission_and_application_errors_do_not_trigger_another_login(self):
        for code in (105, 405):
            transport = FakeTransport({"success": False, "error": {"code": code}})
            client = self.client(transport)
            client.renew_session = Mock()
            with self.assertRaises(ApiError) as caught:
                DriveApi(client).request("list", {"path": "id:synthetic-folder"})
            self.assertEqual(caught.exception.code, code)
            client.renew_session.assert_not_called()

    def test_cancellation_and_unlisted_methods_never_send_requests(self):
        transport = FakeTransport()
        event = threading.Event()
        api = DriveApi(self.client(transport), event)
        for method in ("delete", "move", "create", "set_label", "download"):
            with self.assertRaises(ConfigurationError):
                api.request(method, {})
        event.set()
        with self.assertRaises(UserCancelled):
            api.request("search", {})
        self.assertEqual(transport.requests, [])
