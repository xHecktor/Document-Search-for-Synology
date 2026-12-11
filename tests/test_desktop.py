import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import importlib.util
from importlib.machinery import SourceFileLoader
from unittest.mock import patch

from document_search import updates


class DesktopTests(unittest.TestCase):
    def test_launcher_waits_before_starting_requested_update(self):
        path = Path(__file__).resolve().parents[1] / "scripts/launch.pyw"
        loader = SourceFileLoader("desktop_launcher", str(path))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        launcher = importlib.util.module_from_spec(spec)
        loader.exec_module(launcher)
        with tempfile.TemporaryDirectory() as directory:
            calls = []
            def run(command, **kwargs):
                calls.append("start")
                self.assertIn("--update", command)
                self.assertNotIn("--wait-pid", command)
                return subprocess.CompletedProcess(command, 0)
            with patch.object(launcher, "ROOT", Path(directory)), \
                 patch.object(launcher, "wait_for_exit", side_effect=lambda pid: calls.append(pid)), \
                 patch.object(launcher.subprocess, "run", side_effect=run):
                self.assertEqual(launcher.main(["--wait-pid", "123", "--update"]), 0)
            self.assertEqual(calls, [123, "start"])

    def test_restart_passes_settings_and_waits_for_current_process(self):
        with tempfile.TemporaryDirectory(prefix="search with spaces ") as directory:
            root = Path(directory)
            settings = root / "my settings.json"
            with patch.object(updates.subprocess, "Popen") as start:
                updates.restart_for_update(root, settings_path=settings)
            command = start.call_args.args[0]
            self.assertIn(str(root.resolve() / "scripts/launch.pyw"), command)
            self.assertIn("--update", command)
            self.assertEqual(command[command.index("--wait-pid") + 1], str(os.getpid()))
            self.assertEqual(command[command.index("--settings") + 1], str(settings))

    @unittest.skipUnless(os.name == "nt", "Native shortcut needs Windows")
    def test_windows_shortcut_with_spaces_and_unicode_preserves_existing_link(self):
        with tempfile.TemporaryDirectory(prefix="Search Räume ") as directory:
            root = Path(directory)
            python = root / ".venv/Scripts/pythonw.exe"
            python.parent.mkdir(parents=True)
            python.touch()
            desktop = root / "Desktop"
            desktop.mkdir()
            from document_search import powershell
            from document_search.errors import SearchError
            run_powershell = powershell.run_powershell

            def run_with_runner_timeout(script, *, env, timeout):
                self.assertEqual(timeout, 20)
                # Keep native COM verification, allowing for cold PowerShell
                # startup on heavily loaded hosted Windows runners.
                return run_powershell(script, env=env, timeout=60)

            with patch.object(powershell, "run_powershell", side_effect=run_with_runner_timeout):
                updates.create_desktop_shortcut(root, desktop=desktop)
                shortcut = desktop / "Document Search for Synology.lnk"
                self.assertTrue(shortcut.exists())
                original = shortcut.read_bytes()
                with self.assertRaises(SearchError):
                    updates.create_desktop_shortcut(root, desktop=desktop)
            self.assertEqual(shortcut.read_bytes(), original)
            environment = os.environ.copy()
            environment["SDS_TEST_LINK"] = str(shortcut)
            result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                "$l=(New-Object -ComObject WScript.Shell).CreateShortcut($env:SDS_TEST_LINK); "
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $l.TargetPath; $l.Arguments"],
                env=environment, capture_output=True, encoding="utf-8", check=True, timeout=60)
            self.assertIn(str(python.resolve()), result.stdout)
            self.assertIn(str(root.resolve() / "scripts/launch.pyw"), result.stdout)
