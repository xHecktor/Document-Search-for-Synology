import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from document_search.api_diagnostics.session_trial import trial
from document_search.errors import (
    CredentialError,
    SessionExpired,
    TransportError,
    UserCancelled,
)
from tests import test_session_manager


class Clock:
    def __init__(self):
        self.value = 0

    def now(self):
        return self.value

    def wait(self, seconds):
        self.value += seconds
        return False


class SessionTrialTests(unittest.TestCase):
    def run_trial(self, *, minutes=15, periodic=True, error=None, interference=False):
        setup = test_session_manager.SessionManagerTests()
        setup.setUp()
        service, event = setup.service, setup.event
        service.vault().save_session(
            __import__("document_search.auth.session", fromlist=["Session"]).Session(
                "synthetic", 1
            )
        )
        clock = Clock()
        manager = service.sessions()

        class Client:
            renew_session = None

            def probe_session(self):
                manager.note_request()
                if interference and clock.value == 600:
                    manager.note_request()
                if error and clock.value >= minutes * 60:
                    raise error

        with patch.object(service, "client", return_value=Client()):
            return trial(
                service,
                event,
                minutes=minutes,
                periodic=periodic,
                configured_timeout_minutes=10,
                dsm_version="7.3-test",
                monotonic=clock.now,
                wait=clock.wait,
            )

    def test_final_probe_runs_at_exact_15_30_60_minute_boundary(self):
        for minutes in (15, 30, 60):
            with self.subTest(minutes=minutes):
                result = self.run_trial(minutes=minutes)
                self.assertEqual(result["probes"], minutes // 5)
                self.assertEqual(result["elapsed_seconds"], minutes * 60)
                self.assertTrue(result["uncontaminated"])
                self.assertEqual(result["outcome"], "valid")

    def test_idle_control_has_one_end_probe_and_distinguishes_server_codes(self):
        for code, expected in (
            (106, "expired"),
            (107, "interrupted_or_invalid"),
            (119, "interrupted_or_invalid"),
        ):
            result = self.run_trial(periodic=False, error=SessionExpired(code))
            self.assertEqual(result["outcome"], expected)
            self.assertEqual(result["elapsed_seconds"], 900)
            self.assertEqual(result["dsm_code"], code)

    def test_network_failure_is_not_a_keepalive_result_or_retry_loop(self):
        result = self.run_trial(error=TransportError("synthetic"))
        self.assertEqual(result["outcome"], "network_or_permission_unknown")
        self.assertEqual(result["probes"], 2)

    def test_interfering_app_requests_contaminate_observation(self):
        self.assertFalse(self.run_trial(interference=True)["uncontaminated"])

