import sys
import threading
import time
import unittest
from document_search.preview.office import run_controlled, find_office
from document_search.errors import UserCancelled, ConfigurationError


class OfficeTests(unittest.TestCase):
    def test_timeout_terminates_only_the_started_process(self):
        started = time.monotonic()
        with self.assertRaises(ConfigurationError):
            run_controlled([sys.executable, '-c', 'import time; time.sleep(30)'], threading.Event(), timeout=0.1)
        self.assertLess(time.monotonic() - started, 5)

    def test_cancellation_terminates_converter_and_already_cancelled_never_starts(self):
        event = threading.Event(); timer = threading.Timer(0.15, event.set); timer.start()
        try:
            with self.assertRaises(UserCancelled):
                run_controlled([sys.executable, '-c', 'import time; time.sleep(30)'], event, timeout=10)
        finally:
            timer.cancel()
        with self.assertRaises(UserCancelled):
            run_controlled(['does-not-exist'], event, timeout=10)

    def test_office_path_must_be_an_absolute_existing_office_program(self):
        for value in ('soffice', '/does-not-exist/soffice', '/example/other-program'):
            with self.assertRaises(ConfigurationError): find_office(value)
