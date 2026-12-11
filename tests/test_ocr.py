import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from dataclasses import replace
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.ocr.discovery import OcrToolchain, probe
from document_search.ocr.engine import process_pdf, run_process
from document_search.errors import UserCancelled
from document_search.pdf_audit.analyzer import analyze
from tests.ocr_fixtures import pdf

READY = OcrToolchain(
    "ready",
    "synthetic tools",
    "synthetic-ocr",
    "synthetic-tesseract",
    "17.13.0",
    "5.5.0",
    ("deu", "eng"),
    ("--mode", "skip"),
)


class OcrTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.config = Config()
        self.event = threading.Event()

    def tearDown(self):
        self.folder.cleanup()

    def test_missing_tools_and_missing_language_are_distinct_without_ocr(self):
        with patch("document_search.ocr.discovery.find_tool", return_value=None):
            self.assertEqual(probe(self.config).status, "ocr_missing")
        with patch(
            "document_search.ocr.discovery.find_tool", side_effect=["ocr", None]
        ):
            self.assertEqual(probe(self.config).status, "tesseract_missing")
        outputs = [
            "17.13.0",
            "--mode {default,skip,redo,force} --output-type --optimize --jobs --quiet",
            "tesseract 5.5.0",
            "List of available languages (1):\neng\n",
        ]
        with (
            patch(
                "document_search.ocr.discovery.find_tool", side_effect=["ocr", "tess"]
            ),
            patch("document_search.ocr.discovery.capture", side_effect=outputs),
        ):
            self.assertEqual(probe(self.config).status, "language_missing")

    def test_originals_signed_encrypted_damaged_blank_and_existing_text_are_preserved(
        self,
    ):
        cases = [
            dict(text=True),
            dict(scan=True, signed=True),
            dict(scan=True, encrypted=True),
            dict(blank=True),
        ]
        for number, options in enumerate(cases):
            source = pdf(self.root / f"{number}.pdf", **options)
            before = source.read_bytes()
            with patch("document_search.ocr.engine.run_process") as runner:
                result = process_pdf(
                    source,
                    self.root,
                    self.config,
                    READY,
                    self.event,
                    analyzer=lambda p, c: analyze(p),
                )
                self.assertEqual(result.status, "skipped")
                runner.assert_not_called()
            self.assertEqual(source.read_bytes(), before)
        source = self.root / "broken.pdf"
        source.write_bytes(b"%PDF-broken")
        result = process_pdf(
            source,
            self.root,
            self.config,
            READY,
            self.event,
            analyzer=lambda p, c: analyze(p),
        )
        self.assertEqual(result.status, "skipped")

    def test_validated_output_has_unique_name_and_keeps_original_unchanged(self):
        source = pdf(self.root / "Rechnung.pdf", scan=True)
        before = source.read_bytes()
        existing = self.root / "Rechnung_OCR.pdf"
        existing.write_bytes(b"keep")

        def runner(command, root, *args):
            pdf(root / "output.pdf", text=True)

        result = process_pdf(
            source,
            self.root,
            self.config,
            READY,
            self.event,
            runner=runner,
            analyzer=lambda p, c: analyze(p),
        )
        self.assertEqual(result.status, "created")
        self.assertTrue(result.output.endswith("_OCR (2).pdf"))
        self.assertEqual(existing.read_bytes(), b"keep")
        self.assertEqual(source.read_bytes(), before)
        self.assertFalse(list(self.root.glob(".sds-ocr-*")))

    def test_bad_ocr_and_cancel_never_publish_partial_files(self):
        source = pdf(self.root / "Scan.pdf", scan=True)

        def invalid(command, root, *args):
            pdf(root / "output.pdf", blank=True)

        result = process_pdf(
            source,
            self.root,
            self.config,
            READY,
            self.event,
            runner=invalid,
            analyzer=lambda p, c: analyze(p),
        )
        self.assertEqual(result.status, "error")
        self.assertFalse(list(self.root.glob("*_OCR*")))

        def cancel(*args):
            self.event.set()
            raise UserCancelled()

        with self.assertRaises(UserCancelled):
            process_pdf(
                source,
                self.root,
                self.config,
                READY,
                self.event,
                runner=cancel,
                analyzer=lambda p, c: analyze(p),
            )
        self.assertFalse(list(self.root.glob("*_OCR*")))

    def test_placeholder_and_smb_never_read_without_opt_in(self):
        source = self.root / "online.pdf"
        with (
            patch(
                "pathlib.Path.stat",
                return_value=type("Info", (), {"st_file_attributes": 0x40000})(),
            ),
            patch("pathlib.Path.open") as opening,
        ):
            result = process_pdf(source, self.root, self.config, READY, self.event)
            self.assertEqual(result.status, "skipped")
            opening.assert_not_called()
        with (
            patch("document_search.ocr.engine.network_path", return_value=True),
            patch("pathlib.Path.open") as opening,
        ):
            result = process_pdf(source, self.root, self.config, READY, self.event)
            self.assertEqual(result.status, "skipped")
            opening.assert_not_called()

    def test_unwritable_output_and_missing_engine_leave_original(self):
        source = pdf(self.root / "Scan.pdf", scan=True)
        before = source.read_bytes()
        result = process_pdf(
            source,
            self.root,
            self.config,
            OcrToolchain("ocr_missing", "Fehlt"),
            self.event,
        )
        self.assertEqual(result.status, "skipped")

        def runner(command, root, *args):
            pdf(root / "output.pdf", text=True)

        with patch("document_search.ocr.engine.publish", side_effect=PermissionError()):
            result = process_pdf(
                source,
                self.root,
                self.config,
                READY,
                self.event,
                runner=runner,
                analyzer=lambda p, c: analyze(p),
            )
        self.assertEqual(result.status, "error")
        self.assertEqual(source.read_bytes(), before)
        self.assertFalse(list(self.root.glob("*_OCR*")))

    def test_real_ocr_of_scan_and_mixed_pdf_with_deu_eng(self):
        tools = probe(self.config)
        if not tools.ready:
            if os.environ.get("SDS_REQUIRE_OCR") == "1":
                self.fail(tools.message)
            self.skipTest(
                "Optional external OCR with deu+eng not available: " + tools.status
            )
        for mixed in (False, True):
            source = pdf(
                self.root / ("mixed.pdf" if mixed else "scan.pdf"),
                scan=True,
                text=mixed,
                blank=mixed,
            )
            before = source.read_bytes()
            result = process_pdf(
                source, self.root, self.config, tools, self.event,
                mode="mixed" if mixed else "missing",
            )
            self.assertEqual(result.status, "created", result.message)
            checked = analyze(result.output)
            self.assertEqual(checked.pages, 3 if mixed else 1)
            self.assertNotIn(2 if mixed else 1, checked.no_text)
            self.assertEqual(source.read_bytes(), before)

    def test_real_ocr_authorized_password_replacement_keeps_verified_backup(self):
        tools = probe(self.config)
        if not tools.ready:
            if os.environ.get("SDS_REQUIRE_OCR") == "1":
                self.fail(tools.message)
            self.skipTest("Optional external OCR with deu+eng not available: " + tools.status)
        from pypdf import PdfWriter

        source = pdf(self.root / "scan.pdf", scan=True)
        writer = PdfWriter(clone_from=source)
        writer.encrypt("example-test-password", owner_password="example-owner")
        with source.open("wb") as stream:
            writer.write(stream)
        original = source.read_bytes()
        with patch("document_search.ocr.engine.diagnostics.failure") as failures:
            result = process_pdf(
                source, self.root, self.config, tools, self.event,
                password="example-test-password", allow_unprotected_output=True,
                replace_source=True, recycle_original=False,
            )
        detail = result.message
        if failures.called:
            # This fixture contains only synthetic data. Preserve the native
            # traceback in CI without exposing real document paths in the app.
            import traceback
            detail += "\n" + "".join(traceback.format_exception(failures.call_args.args[1]))
        self.assertEqual(result.status, "replaced", detail)
        self.assertEqual(Path(result.backup).parent, source.parent)
        self.assertEqual(Path(result.backup).read_bytes(), original)
        self.assertEqual(result.journal, '')
        self.assertFalse(list(source.parent.glob('.sds-ocr-*.json')))
        checked = analyze(source)
        self.assertEqual(checked.status, "text")
        self.assertFalse(checked.encrypted)

    def test_cancellation_terminates_ocr_child_process_tree(self):
        import sys, time

        heartbeat = self.root / "heartbeat.txt"
        child = (
            "import pathlib,time; path=pathlib.Path("
            + repr(str(heartbeat))
            + ");\nwhile True:\n path.write_text(str(time.time()));time.sleep(.05)"
        )
        parent = (
            "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',"
            + repr(child)
            + "]);time.sleep(30)"
        )

        def cancel_after_start():
            deadline = time.monotonic() + 10
            while not heartbeat.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.event.set()

        thread = threading.Thread(target=cancel_after_start)
        thread.start()
        with self.assertRaises(UserCancelled):
            run_process(
                [sys.executable, "-c", parent],
                self.root,
                sys.executable,
                self.event,
                15,
            )
        thread.join(timeout=15)
        self.assertTrue(heartbeat.exists())
        before = heartbeat.read_text(encoding='utf-8')
        time.sleep(0.2)
        self.assertEqual(heartbeat.read_text(encoding='utf-8'), before)
