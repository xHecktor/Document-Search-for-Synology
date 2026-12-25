"""``run_plan`` runs a NAS-free plan inside the test process; the consent of ``run_cli`` stays.

Every value is invented.
"""

from dataclasses import replace
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from document_search.config.settings import Config, SettingsStore

ROOT = Path(__file__).resolve().parents[1]
OFFLINE_PLAN = [{"action": "text_comparison", "window": "about"},
                {"action": "language_check", "window": "test_run_consent"}]


def write_plan(folder, steps):
    plan = Path(folder) / "plan.json"
    plan.write_text(json.dumps(dict(version=1, on_error="continue", steps=steps)), encoding="utf-8")
    return plan


class ConsentOfRunCliTests(unittest.TestCase):
    """A NAS-free plan through ``run_cli`` still needs the interface switch and the on-screen answer."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_run_cli_without_consent_does_not_start_a_nas_free_plan(self):
        from document_search.test_run import run_cli

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            plan = write_plan(root, OFFLINE_PLAN)
            for enabled, approved, message in ((False, True, "interface is locked"), (True, False, "was not confirmed")):
                with self.subTest(enabled=enabled, approved=approved), \
                        patch("document_search.ui.test_run_consent.ask_permission", return_value=approved) as ask, \
                        patch("document_search.ui.main_window.MainWindow") as window:
                    target = root / f"report-{enabled}"
                    code = run_cli(self.app, replace(Config(), test_run_enabled=enabled),
                                   SettingsStore(root / "settings.json"), plan, target)
                    self.assertEqual(code, 1)
                    self.assertEqual(ask.call_count, int(enabled))
                    window.assert_not_called()
                    report = json.loads((target / "report.json").read_text(encoding="utf-8"))
                    self.assertIn(message, report["error"]["message"])
                    self.assertEqual(report["steps"], [])

    def test_run_cli_asks_on_screen_and_refuses_offscreen(self):
        from document_search.test_run import run_cli

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}), \
                patch("document_search.ui.main_window.MainWindow") as window:
            root = Path(folder)
            code = run_cli(self.app, replace(Config(), test_run_enabled=True), SettingsStore(root / "settings.json"),
                           write_plan(root, OFFLINE_PLAN), root / "report")
            self.assertEqual(code, 1)
            window.assert_not_called()


class RunPlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_runs_the_plan_isolated_and_restores_everything(self):
        from document_search import diagnostics
        from document_search.test_run_inprocess import run_plan
        from document_search.ui import test_run_consent
        from document_search.ui.kit import style

        names = ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PATH", "XDG_CONFIG_HOME")
        before = {name: os.environ.get(name) for name in names}
        ask, layout = test_run_consent.ask_permission, style._LAYOUT_SETTINGS
        handlers = list(diagnostics.LOGGER.handlers)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            profile = root / "profile"
            profile.mkdir()
            with patch.dict(os.environ, {"HOME": str(profile), "USERPROFILE": str(profile),
                                         "LOCALAPPDATA": str(profile / "local"), "APPDATA": str(profile / "roaming"),
                                         "XDG_CONFIG_HOME": str(profile / "config"),
                                         "XDG_DATA_HOME": str(profile / "data")}):
                code = run_plan(write_plan(root, OFFLINE_PLAN), root / "report", scale="1")
                self.assertEqual(sorted(path.name for path in profile.rglob("*")), [])
            report = json.loads((root / "report" / "report.json").read_text(encoding="utf-8"))
            self.assertEqual([step["action"] for step in report["steps"]], ["text_comparison", "language_check"])
            self.assertEqual([step.get("error") for step in report["steps"]], [None, None])
            self.assertEqual(code, 0)
            self.assertTrue((root / "report" / "diagnostics.log").is_file())
        self.assertEqual({name: os.environ.get(name) for name in names}, before)
        self.assertIs(test_run_consent.ask_permission, ask)
        self.assertIs(style._LAYOUT_SETTINGS, layout)
        self.assertEqual(list(diagnostics.LOGGER.handlers), handlers)

    def test_refuses_a_plan_that_needs_the_nas_before_anything_starts(self):
        from document_search.test_run_inprocess import run_plan

        with tempfile.TemporaryDirectory() as folder, \
                patch("document_search.ui.test_run_consent.ask_permission",
                      side_effect=AssertionError("asked")) as ask, \
                patch("document_search.test_run.run_cli", side_effect=AssertionError("started")) as started:
            root = Path(folder)
            plan = write_plan(root, [*OFFLINE_PLAN, {"action": "search_word", "value": "synthetic"}])
            with self.assertRaisesRegex(ValueError, "search_word"):
                run_plan(plan, root / "report", scale=1)
            self.assertFalse((root / "report").exists())
            ask.assert_not_called()
            started.assert_not_called()

    def test_one_scale_per_process(self):
        from document_search.test_run_inprocess import run_plan

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"QT_SCALE_FACTOR": "1"}):
            root = Path(folder)
            with self.assertRaisesRegex(RuntimeError, "own process"):
                run_plan(write_plan(root, OFFLINE_PLAN), root / "report", scale=1.5)
            self.assertFalse((root / "report").exists())

    def test_no_way_in_from_outside(self):
        """No switch, no environment variable: only tests import the module."""
        users = [path.relative_to(ROOT).as_posix() for path in [ROOT / "main.py", *(ROOT / "document_search").rglob("*.py")]
                 if path.name != "test_run_inprocess.py" and "test_run_inprocess" in path.read_text(encoding="utf-8")]
        self.assertEqual(users, [])
        source = (ROOT / "document_search" / "test_run_inprocess.py").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"environ(?:\.get)?\(?\[?[\"'](\w+)", source)), {"QT_SCALE_FACTOR"})
        self.assertNotIn("__main__", source)


if __name__ == "__main__":
    unittest.main()
