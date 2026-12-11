import json
import threading
import time
import unittest
from dataclasses import replace
from unittest.mock import patch
from document_search.api.client import DsmClient, Session
from document_search.auth.manager import SessionManager
from document_search.config.settings import Config
from document_search.search.service import DocumentService
from document_search.errors import AuthenticationError, SessionExpired
from tests.fakes import MemoryStore
from tests.test_client import FakeTransport, hit, page


class SessionManagerTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.transport = FakeTransport()
        self.config = Config.from_settings(
            {"dsm_url": "https://nas.example.invalid", "username": "tester"}
        )
        self.service = DocumentService(
            self.config,
            store=self.store,
            client_factory=lambda s: DsmClient(self.transport, session=s),
        )
        self.event = threading.Event()

    def test_explicit_device_registration_and_reuse_wire_contract(self):
        self.transport.responses = [
            {"success": True, "data": {"sid": "sid-one", "did": "did-private"}}
        ]
        self.service.login("private-password", "123456", self.event, trust=True)
        wire = self.transport.requests[0]
        self.assertEqual(wire["enable_device_token"], "yes")
        self.assertTrue(wire["device_name"].startswith("SDS-Windows-"))
        device = self.service.vault().device()
        self.assertEqual(device["id"], "did-private")
        self.assertIsNone(self.service.vault().password())
        self.transport.responses = [{"success": True, "data": {"sid": "sid-two"}}]
        self.service.login("private-password", None, self.event, trust=True)
        self.assertEqual(self.transport.requests[-1]["device_id"], "did-private")
        self.assertEqual(self.transport.requests[-1]["device_name"], device["name"])
        self.assertNotIn("otp_code", self.transport.requests[-1])
        self.assertNotIn("enable_device_token", self.transport.requests[-1])

    def test_failed_manual_login_does_not_logout_or_erase_valid_session(self):
        self.service.vault().save_session(Session("still-valid", time.time() + 900))
        self.transport.responses = [{"success": False, "error": {"code": 400}}]
        with self.assertRaises(AuthenticationError):
            self.service.login("wrong", "123456", self.event)
        self.assertEqual(self.service.vault().session().sid, "still-valid")
        self.assertEqual([r["method"] for r in self.transport.requests], ["login"])

    def test_invalid_trusted_device_requests_otp_and_clears_optional_password(self):
        vault = self.service.vault()
        vault.save_device("synthetic-device", "invalid-did")
        vault.remember_password("secret")
        self.transport.responses = [{"success": False, "error": {"code": 403}}]
        with self.assertRaises(AuthenticationError):
            self.service.login("secret", None, self.event, trust=True)
        self.assertIsNone(vault.device())
        self.assertIsNone(vault.password())
        self.assertEqual(len(self.transport.requests), 1)

    def test_sid_is_reused_after_old_local_deadline_and_no_login_occurs(self):
        self.service.vault().save_session(Session("old-but-server-valid", 1))
        self.transport.responses = [page([hit()])]
        self.service.search("rechnung", "all", 0, self.event)
        self.assertEqual(len(self.transport.requests), 1)
        self.assertEqual(self.transport.requests[0]["_sid"], "old-but-server-valid")

    def test_opt_in_reauthentication_replays_interrupted_page_once(self):
        vault = self.service.vault()
        vault.save_session(Session("old", 1))
        vault.save_device("device", "did-test")
        vault.remember_password("password-test")
        self.transport.responses = [
            {"success": False, "error": {"code": 106}},
            {"success": True, "data": {"sid": "new"}},
            page([hit()]),
        ]
        result = self.service.search(
            "rechnung",
            "all",
            920,
            self.event,
            size=100,
            query_id="query-test",
            query_serial=4,
        )
        self.assertEqual(len(result.page.hits), 1)
        self.assertEqual(
            [r["method"] for r in self.transport.requests],
            ["search", "login", "search"],
        )
        before, after = self.transport.requests[0], self.transport.requests[2]
        self.assertEqual(before["from"], after["from"])
        self.assertEqual(before["query_id"], after["query_id"])
        self.assertEqual(after["_sid"], "new")
        self.assertNotIn("otp_code", self.transport.requests[1])

    def test_a_rejected_replacement_cannot_start_an_authentication_loop(self):
        vault = self.service.vault()
        vault.save_session(Session("old", 1))
        vault.save_device("device", "did-test")
        vault.remember_password("password-test")
        self.transport.responses = [
            {"success": False, "error": {"code": 119}},
            {"success": True, "data": {"sid": "new"}},
            {"success": False, "error": {"code": 119}},
            {"success": False, "error": {"code": 119}},
        ]
        with self.assertRaises(SessionExpired):
            self.service.search("rechnung", "all", 0, self.event)
        with self.assertRaises(SessionExpired):
            self.service.search("rechnung", "all", 0, self.event)
        self.assertEqual(
            sum(r["method"] == "login" for r in self.transport.requests), 1
        )

    def test_permission_failure_never_uses_remembered_password(self):
        vault = self.service.vault()
        vault.save_session(Session("old", 1))
        vault.save_device("device", "did-test")
        vault.remember_password("password-test")
        self.transport.responses = [{"success": False, "error": {"code": 105}}]
        from document_search.errors import ApiError

        with self.assertRaises(ApiError):
            self.service.search("rechnung", "all", 0, self.event)
        self.assertEqual(len(self.transport.requests), 1)

    def test_logout_disables_automatic_login_and_keeps_device_optional(self):
        vault = self.service.vault()
        vault.save_session(Session("old", 1))
        vault.save_device("device", "did-test")
        vault.remember_password("password-test")
        self.transport.responses = [{"success": True, "data": {}}]
        self.service.logout()
        self.assertIsNone(vault.password())
        self.assertIsNotNone(vault.device())
        self.assertTrue(self.service.sessions().signed_out)
        with self.assertRaises(SessionExpired):
            self.service.search("rechnung", "all", 0, self.event)
        self.service.forget_device()
        self.assertIsNone(vault.device())

    def test_keepalive_requires_matching_current_version_timeout_and_controlled_evidence(
        self,
    ):
        manager = self.service.sessions()
        self.assertIsNone(manager.keepalive_interval(None))
        proof = {
            "idle_expired": True,
            "periodic_survived": True,
            "uncontaminated": True,
            "dsm_version": "7.3-test",
            "timestamp": time.time(),
            "configured_timeout_minutes": 15,
        }
        self.assertIsNone(manager.keepalive_interval(proof))
        manager.observed_dsm_version = "7.3-test"
        manager.state = "Verbunden"
        self.service.config = replace(self.config, dsm_idle_minutes=15)
        self.assertEqual(manager.keepalive_interval(proof), 300)
        self.assertIsNone(manager.keepalive_interval(proof, enabled=False))
        manager.state = "DSM nicht erreichbar"
        self.assertIsNone(manager.keepalive_interval(proof))
        manager.state = "Verbunden"
        manager.trial_active = True
        self.assertIsNone(manager.keepalive_interval(proof))

    def test_concurrent_recovery_coalesces_to_one_authentication(self):
        vault = self.service.vault()
        old = Session("old", 1)
        vault.save_session(old)
        vault.save_device("device", "did")
        vault.remember_password("secret")
        self.transport.responses = [{"success": True, "data": {"sid": "new"}}]
        manager = self.service.sessions()
        results = []
        failures = []

        def work():
            try:
                results.append(manager.recover(old, self.event).sid)
            except Exception as error:
                failures.append(error)

        threads = [threading.Thread(target=work) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(3)
        self.assertFalse(failures)
        self.assertEqual(results, ["new"] * 4)
        self.assertEqual(len(self.transport.requests), 1)

    def test_server_rejected_sid_updates_menu_state_and_stops_keepalive(self):
        self.service.vault().save_session(Session("old", 1))
        self.service.sessions().state = "Verbunden"
        self.transport.responses = [{"success": False, "error": {"code": 119}}]
        with self.assertRaises(SessionExpired):
            self.service.check_session(self.event)
        self.assertEqual(self.service.sessions().state, "Sitzung abgelaufen")
        self.assertIsNone(self.service.vault().session())
