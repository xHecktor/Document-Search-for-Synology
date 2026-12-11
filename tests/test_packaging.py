import importlib.util
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
from document_search import __version__


class PackagingTests(unittest.TestCase):
    def test_source_archive_is_repeatable_and_excludes_local_data(self):
        spec = importlib.util.spec_from_file_location("build_source", ROOT / "scripts/build_source.py")
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory() as directory:
            first = builder.build(Path(directory) / "first")
            second = builder.build(Path(directory) / "second")
            self.assertIn(__version__, first.name)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with zipfile.ZipFile(first) as archive:
                names = archive.namelist()
                for required in ("main.py", "start.cmd", "scripts/bootstrap.py", "scripts/launch.pyw",
                                 "document_search/ocr/paddle-windows.lock", "document_search/ocr/paddle_plugin.py",
                                 "document_search/updates.py", "document_search/ui/main_window.py", "requirements.lock", "tests/test_ui.py",
                                 "tests/fixtures/legacy-searches-v061.json",
                                 "tests/fixtures/legacy-searches-v071.json"):
                    self.assertIn(required, names)
                # Werkstattdateien (ziehen nicht ins öffentliche Repo): nur prüfen, wo sie vorhanden sind.
                for workshop in ("docs/native-reference-template.json",
                                 "docs/screenshots/nas-conditions.png",
                                 "docs/images/ui-ocr-overhaul/hauptfenster-demo.png",
                                 "docs/test-results/ui-ocr-overhaul.json"):
                    if (ROOT / workshop).is_file():
                        self.assertIn(workshop, names)
                self.assertFalse(any(n.startswith((".venv/", ".git/", "dist/")) for n in names))
                self.assertFalse(any(n.endswith((".pyc", ".log")) or re.search(r"config\.local", n) for n in names))
                self.assertNotIn("plugin.json", names)
