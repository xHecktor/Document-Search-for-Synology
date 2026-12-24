import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from document_search.preview.access import PreviewRequest


ROOT = Path(__file__).resolve().parents[1]


class StartupErrorTranslationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def worker_error(self, flag, job, exit_code):
        job_path = self.folder / "job.json"
        result_path = self.folder / "result.json"
        result_path.unlink(missing_ok=True)
        job_path.write_text(json.dumps(job), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), flag, str(job_path), str(result_path)],
            capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, exit_code, result.stderr)
        return json.loads(result_path.read_text(encoding="utf-8"))["error"]

    def assert_worker_languages(self, flag, job, exit_code, german, english):
        for language in ("de", "pseudo", None, "auto", []):
            with self.subTest(language=language):
                payload = dict(job)
                if language is not None:
                    payload["language"] = language
                message = self.worker_error(flag, payload, exit_code)
                if language == "pseudo":
                    self.assertTrue(message.startswith("[") and message.endswith("]"), message)
                else:
                    self.assertEqual(message, german if language == "de" else english)

    def test_preview_worker_translates_changed_file_error(self):
        source = self.folder / "synthetic.txt"
        source.write_bytes(b"123")
        job = PreviewRequest.capture(str(source), str(self.folder)).to_dict()
        size, modified, device, inode = job["fingerprint"]
        job["fingerprint"] = (size, modified + 1, device, inode)
        self.assert_worker_languages(
            "--preview-worker", job, 1,
            "Die Datei wurde verändert. Bitte erneut auswählen und die Vorschau neu anfordern.",
            "The file was changed. Select it again and request the preview again.",
        )

    def test_tool_process_translates_timeout_error(self):
        job = {
            "command": [sys.executable, "-c", "import time; time.sleep(10)"],
            "timeout": 0.1,
            "foreign_setup": False,
            "environment": {},
        }
        self.assert_worker_languages(
            "--tool-process", job, 0,
            "Die Programmprüfung hat ihr Zeitlimit erreicht.",
            "The program check reached its time limit.",
        )

    def test_preview_worker_translates_generic_failure(self):
        source = self.folder / "synthetic.txt"
        source.write_bytes(b"123")
        # A directory at the copy destination makes the final write fail.
        (self.folder / "document.txt").mkdir()
        job = PreviewRequest.capture(str(source), str(self.folder)).to_dict()
        self.assert_worker_languages(
            "--preview-worker", job, 1,
            "Die Dateibereitstellung konnte nicht abgeschlossen werden. Synology Drive und Windows-Zugriff prüfen.",
            "The file could not be provided. Check Synology Drive and Windows access.",
        )

    def test_tool_process_translates_generic_failure(self):
        self.assert_worker_languages(
            "--tool-process", {"foreign_setup": False}, 0,
            "Der isolierte Werkzeugprozess ist fehlgeschlagen.",
            "The isolated tool process failed.",
        )

    def test_ocr_overlay_reports_key_and_page_without_rendering_error(self):
        from document_search.ocr import text_overlay, worker

        with patch.object(text_overlay, "overlay_message", wraps=text_overlay.overlay_message) as message:
            error = text_overlay.OverlayError("no_layer", 1)
            with patch.object(worker, "write_overlay", side_effect=error):
                result = worker.overlay_report(self.folder, {})
            message.assert_not_called()
            self.assertEqual(result, {"code": -1, "message_key": "no_layer", "message_page": 1})
            self.assertEqual(str(error), "Page 1: Tesseract did not deliver a PDF text layer.")
            message.assert_called_once_with("no_layer", 1)

    def test_corrupt_settings_error_is_shown_in_german(self):
        import main
        from PySide6.QtWidgets import QApplication

        from document_search import i18n
        from document_search.i18n import install_translations, interface_language

        settings = self.folder / "settings.json"
        settings.write_text("{", encoding="utf-8")
        self.enterContext(patch.object(i18n, "resolve_language", return_value="de"))
        (self.folder / "migration-0360.json").write_text("{}", encoding="utf-8")
        app = QApplication.instance() or QApplication([])
        self.addCleanup(install_translations, app, interface_language())
        install_translations(app, None)
        window = Mock()
        with (
            patch.object(sys, "argv", ["main.py", "--settings", str(settings)]),
            patch.object(main, "application_class", return_value=lambda _: app),
            patch.object(main, "MainWindow", return_value=window),
            patch.object(main, "run_event_loop", return_value=0),
        ):
            self.assertEqual(main.main(), 0)
        window.status.setText.assert_called_once_with(
            "Die lokale Einstellungsdatei kann nicht gelesen werden."
        )
        window.status.show.assert_called_once_with()
