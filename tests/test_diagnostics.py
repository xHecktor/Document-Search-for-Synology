import json
from pathlib import Path
import tempfile
import unittest

from document_search import diagnostics, __version__
from document_search.errors import ApiError


class DiagnosticsTests(unittest.TestCase):
    def test_logs_safe_metadata_and_code_without_payloads_or_exception_text(self):
        with tempfile.TemporaryDirectory() as directory:
            path = diagnostics.configure(directory)
            try:
                diagnostics.event("search_response", offset=1202, hits=0, total=5267, has_error=False,
                                  keyword="private search", sid="private-session", password="private-example-password",
                                  path="private-path", url="private-address")
                try:
                    raise ApiError(105)
                except ApiError as exc:
                    exc.args = ("private-error-content",)
                    diagnostics.failure("fetch", exc, request=42)
                for handler in diagnostics.LOGGER.handlers:
                    handler.flush()
                text = path.read_text(encoding="utf-8")
                self.assertIn('"offset": 1202', text)
                self.assertIn('"code": 105', text)
                self.assertNotIn("private", text)
                self.assertNotIn("test_diagnostics.py\", line", text)
            finally:
                diagnostics.configure(directory, False)

    def test_slow_diagnostic_flush_does_not_block_the_producer(self):
        from threading import Event, Thread
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            path = diagnostics.configure(directory)
            handler = diagnostics.LOGGER.handlers[0]
            flush = handler.output.flush
            entered, release, returned = Event(), Event(), Event()

            def slow_flush():
                entered.set()
                release.wait(3)
                flush()

            def produce():
                diagnostics.event('probe')
                returned.set()

            with patch.object(handler.output, 'flush', side_effect=slow_flush):
                producer = Thread(target=produce)
                producer.start()
                try:
                    self.assertTrue(entered.wait(1))
                    self.assertTrue(returned.wait(.5))
                finally:
                    release.set()
                    producer.join()
                    diagnostics.shutdown()
            self.assertIn('"event": "probe"', path.read_text(encoding='utf-8'))

    def test_disabled_logging_creates_no_log(self):
        with tempfile.TemporaryDirectory() as directory:
            path = diagnostics.configure(directory, False)
            diagnostics.event("app_start", version=__version__)
            self.assertFalse(path.exists())
