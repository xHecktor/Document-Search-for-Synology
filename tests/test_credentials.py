import json
import os
import time
import unittest
import uuid

from document_search.api.client import Session
from document_search.auth.credentials import CredentialVault, WindowsCredentialStore
from document_search.errors import CredentialError
from tests.fakes import MemoryStore


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.vault = CredentialVault(
            self.store, "https://nas.example.invalid", "tester", clock=lambda: 100
        )

    def test_only_session_is_persisted_and_not_password_or_otp(self):
        self.vault.save_session(Session("session-for-tests", 900))
        self.assertEqual(self.vault.session().sid, "session-for-tests")
        self.assertEqual(len(self.store.values), 1)
        self.assertFalse(
            any("otp" in key or "password" in key for key in self.store.values)
        )

    def test_credentials_are_bound_to_endpoint_and_username(self):
        self.vault.save_session(Session("session-for-tests", 900))
        for url, user in (
            ("https://other.example.invalid", "tester"),
            ("https://nas.example.invalid", "other"),
        ):
            vault = CredentialVault(self.store, url, user, clock=lambda: 100)
            self.assertIsNone(vault.session())
            self.assertNotEqual(vault.prefix, self.vault.prefix)

    def test_invalid_or_implausible_legacy_sessions_are_removed(self):
        for raw in (
            "not json",
            "null",
            "{}",
            '{"sid":"test","expires_at":9000}',
            '{"sid":"test","expires_at":NaN}',
        ):
            with self.subTest(raw=raw):
                self.store.write(self.vault.prefix + "/session", raw)
                self.assertIsNone(self.vault.session())
                self.assertNotIn(self.vault.prefix + "/session", self.store.values)

    def test_locally_old_session_is_kept_for_server_validation(self):
        self.store.write(
            self.vault.prefix + "/session", '{"sid":"old-test","expires_at":99}'
        )
        self.assertEqual(self.vault.session().sid, "old-test")
        self.assertTrue(self.vault.session().server_managed)

    def test_invalidating_an_old_session_preserves_a_newer_login(self):
        self.vault.save_session(Session("new-session-for-tests", 900))
        self.vault.invalidate_session(Session("old-session-for-tests", 800))
        self.assertEqual(self.vault.session().sid, "new-session-for-tests")
        self.vault.invalidate_session(self.vault.session())
        self.assertIsNone(self.vault.session())

    @unittest.skipUnless(
        os.name == "nt", "Native Credential-Manager-Prüfung benötigt Windows"
    )
    def test_native_windows_round_trip_and_cleanup(self):
        store = WindowsCredentialStore()
        target = "SynologyDocumentSearch/Test/" + uuid.uuid4().hex
        try:
            self.assertIsNone(store.read(target))
            store.write(target, "Nur Testdaten: ü ß ①")
            self.assertEqual(store.read(target), "Nur Testdaten: ü ß ①")
        finally:
            store.delete(target)
        self.assertIsNone(store.read(target))

    @unittest.skipIf(os.name == "nt", "Nur für die Cloud ohne Windows")
    def test_non_windows_has_no_insecure_storage_fallback(self):
        with self.assertRaises(CredentialError):
            WindowsCredentialStore()
