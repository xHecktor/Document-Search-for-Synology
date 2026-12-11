"""Run the packaging self-test through the application entry point."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts import run_test_modules


ROOT = Path(__file__).resolve().parents[1]


class ApplicationSelfTest(unittest.TestCase):
    def test_self_test_passes(self):
        with TemporaryDirectory(prefix="sds-self-test-") as directory:
            root = Path(directory)
            report = root / "source-self-test.json"
            settings = root / "source-self-test-settings.json"
            process = subprocess.run(
                [sys.executable, "main.py", "--self-test", "--self-test-report", str(report),
                 "--settings", str(settings)],
                cwd=ROOT, env=dict(run_test_modules.test_environment(root), QT_QPA_PLATFORM="offscreen"),
                capture_output=True, encoding="utf-8", errors="replace", timeout=180,
            )
            report_text = report.read_text(encoding="utf-8") if report.is_file() else ""
            output = f"{report_text}\n{process.stdout}{process.stderr}"
            self.assertEqual(process.returncode, 0, output)
            self.assertTrue(report_text, output)
            self.assertIs(json.loads(report_text).get("passed"), True, report_text)
