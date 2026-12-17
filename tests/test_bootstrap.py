import hashlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from document_search.updates import check_for_updates
from scripts import check_version
from contextlib import redirect_stdout
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bootstrap", ROOT / "scripts/bootstrap.py")
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)


class GitUpdateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.remote, self.publisher, self.checkout = root / "remote.git", root / "publisher", root / "checkout with spaces"
        self.git(root, "init", "--bare", "--initial-branch=main", str(self.remote))
        self.git(root, "init", "--initial-branch=main", str(self.publisher))
        self.identity(self.publisher)
        (self.publisher / "README.md").write_text("Version 1\n", encoding="utf-8")
        self.git(self.publisher, "add", "README.md")
        self.git(self.publisher, "commit", "-m", "Initial fixture")
        self.git(self.publisher, "remote", "add", "origin", str(self.remote))
        self.git(self.publisher, "push", "origin", "main")
        self.git(root, "clone", str(self.remote), str(self.checkout))
        self.identity(self.checkout)

    def tearDown(self):
        self.directory.cleanup()

    def git(self, root, *args):
        return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()

    def identity(self, root):
        self.git(root, "config", "user.name", "Bootstrap Tests")
        self.git(root, "config", "user.email", "bootstrap@example.invalid")

    def publish(self):
        (self.publisher / "README.md").write_text("Version 2\n", encoding="utf-8")
        self.git(self.publisher, "add", "README.md")
        self.git(self.publisher, "commit", "-m", "Fixture update")
        self.git(self.publisher, "push", "origin", "main")

    def update(self):
        with redirect_stdout(io.StringIO()):
            return bootstrap.update_checkout(self.checkout)

    def test_existing_version_is_current(self):
        self.assertEqual(self.update(), "current")

    def test_update_check_reports_available_without_changing_checkout(self):
        self.publish()
        before = self.git(self.checkout, "rev-parse", "HEAD")
        self.assertEqual(check_for_updates(self.checkout), "available")
        self.assertEqual(self.git(self.checkout, "rev-parse", "HEAD"), before)
        self.assertEqual((self.checkout / "README.md").read_text(encoding='utf-8'), "Version 1\n")

    def test_update_check_current_modified_offline_and_diverged(self):
        self.assertEqual(check_for_updates(self.checkout), "current")
        (self.checkout / "README.md").write_text("Edited\n", encoding='utf-8')
        self.assertEqual(check_for_updates(self.checkout), "modified")
        self.git(self.checkout, "add", "README.md")
        self.git(self.checkout, "commit", "-m", "Local change")
        self.publish()
        self.assertEqual(check_for_updates(self.checkout), "diverged")
        self.remote.rename(self.remote.with_name("offline.git"))
        self.assertEqual(check_for_updates(self.checkout), "offline")

    def test_fast_forward_loads_published_update(self):
        self.publish()
        self.assertEqual(self.update(), "updated")
        self.assertEqual((self.checkout / "README.md").read_text(encoding="utf-8"), "Version 2\n")
        self.assertEqual(self.git(self.checkout, "rev-parse", "HEAD"), self.git(self.publisher, "rev-parse", "HEAD"))

    def test_local_edits_are_preserved(self):
        self.publish()
        head = self.git(self.checkout, "rev-parse", "HEAD")
        (self.checkout / "README.md").write_text("Meine Änderungen\n", encoding="utf-8")
        self.assertEqual(self.update(), "modified")
        self.assertEqual(self.git(self.checkout, "rev-parse", "HEAD"), head)
        self.assertEqual((self.checkout / "README.md").read_text(encoding="utf-8"), "Meine Änderungen\n")

    def test_diverged_history_is_never_reset_or_overwritten(self):
        self.publish()
        (self.checkout / "README.md").write_text("Local commit\n", encoding="utf-8")
        self.git(self.checkout, "add", "README.md")
        self.git(self.checkout, "commit", "-m", "Local fixture change")
        head = self.git(self.checkout, "rev-parse", "HEAD")
        self.assertEqual(self.update(), "diverged")
        self.assertEqual(self.git(self.checkout, "rev-parse", "HEAD"), head)
        self.assertEqual((self.checkout / "README.md").read_text(encoding="utf-8"), "Local commit\n")

    def test_missing_remote_keeps_existing_version(self):
        self.remote.rename(self.remote.with_name("offline.git"))
        head = self.git(self.checkout, "rev-parse", "HEAD")
        self.assertEqual(self.update(), "offline")
        self.assertEqual(self.git(self.checkout, "rev-parse", "HEAD"), head)

    def test_other_branches_are_not_updated(self):
        self.git(self.checkout, "checkout", "-b", "feature")
        self.publish()
        self.assertEqual(self.update(), "branch")
        self.assertEqual((self.checkout / "README.md").read_text(encoding="utf-8"), "Version 1\n")

    def test_untracked_user_file_is_preserved(self):
        private = self.checkout / "notes.txt"
        private.write_text("Private Notizen\n", encoding="utf-8")
        self.publish()
        self.assertEqual(self.update(), "updated")
        self.assertEqual(private.read_text(encoding="utf-8"), "Private Notizen\n")

    def test_ci_rejects_program_changes_without_version_bump_and_accepts_release(self):
        package = self.checkout / "document_search"
        package.mkdir()
        version = package / "__init__.py"
        version.write_text('__version__ = "1.0.0"\n', encoding='utf-8')
        (self.checkout / "main.py").write_text('print("first")\n', encoding='utf-8')
        self.git(self.checkout, "add", "document_search", "main.py")
        self.git(self.checkout, "commit", "-m", "Version fixture")
        base = self.git(self.checkout, "rev-parse", "HEAD")
        (self.checkout / "main.py").write_text('print("changed")\n', encoding='utf-8')
        self.git(self.checkout, "add", "main.py")
        self.git(self.checkout, "commit", "-m", "Changed without version")
        with patch.object(check_version, "ROOT", self.checkout), patch.dict(os.environ, {"SDS_BASE_SHA": base, "GITHUB_REF":"refs/heads/main"}):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(check_version.main(), 1)
                version.write_text('__version__ = "1.0.1"\n', encoding='utf-8')
                (self.checkout / "CHANGELOG.md").write_text("## 1.0.1\nRelease fixture\n", encoding='utf-8')
                self.git(self.checkout, "add", "document_search", "CHANGELOG.md")
                self.git(self.checkout, "commit", "-m", "Bump release version")
                self.assertEqual(check_version.main(), 0)

    def test_ci_accepts_program_changes_with_a_change_note_and_no_version_bump(self):
        package = self.checkout / "document_search"
        package.mkdir()
        (package / "__init__.py").write_text('__version__ = "1.0.0"\n', encoding='utf-8')
        (self.checkout / "main.py").write_text('print("first")\n', encoding='utf-8')
        self.git(self.checkout, "add", "document_search", "main.py")
        self.git(self.checkout, "commit", "-m", "Version fixture")
        base = self.git(self.checkout, "rev-parse", "HEAD")
        (self.checkout / "main.py").write_text('print("changed")\n', encoding='utf-8')
        notes = self.checkout / "changes"
        notes.mkdir()
        (notes / "README.md").write_text("How to write notes\n", encoding='utf-8')
        self.git(self.checkout, "add", "main.py", "changes/README.md")
        self.git(self.checkout, "commit", "-m", "Changed with the readme only")
        env = {"SDS_BASE_SHA": base, "GITHUB_REF": "refs/pull/2/merge", "GITHUB_BASE_REF": "main"}
        with patch.object(check_version, "ROOT", self.checkout), patch.dict(os.environ, env), redirect_stdout(io.StringIO()):
            self.assertEqual(check_version.main(), 1)
            (notes / "48-example.md").write_text("- Example change.\n", encoding='utf-8')
            self.git(self.checkout, "add", "changes")
            self.git(self.checkout, "commit", "-m", "Add change note")
            self.assertEqual(check_version.main(), 0)
            (package / "__init__.py").write_text('__version__ = "0.9.0"\n', encoding='utf-8')
            self.git(self.checkout, "add", "document_search")
            self.git(self.checkout, "commit", "-m", "Lower version")
            self.assertEqual(check_version.main(), 1)

    def test_collect_changes_moves_notes_into_the_changelog(self):
        from scripts import collect_changes

        package = self.checkout / "document_search"
        package.mkdir()
        (package / "__init__.py").write_text('"""App."""\n\n__version__ = "1.0.0"\n', encoding='utf-8')
        (self.checkout / "CHANGELOG.md").write_text("\n".join(["# Changelog", "", "Intro.", "", "## 1.0.0", "", "- Old.", ""]), encoding='utf-8')
        notes = self.checkout / "changes"
        notes.mkdir()
        (notes / "README.md").write_text("How to write notes\n", encoding='utf-8')
        (notes / "b.md").write_text("- Second.\n", encoding='utf-8')
        (notes / "a.md").write_text("- First.\n", encoding='utf-8')
        self.assertEqual(collect_changes.collect("1.1.0", self.checkout), 2)
        self.assertEqual((self.checkout / "CHANGELOG.md").read_text(encoding='utf-8'),
                         "\n".join(["# Changelog", "", "Intro.", "", "## 1.1.0 (not released yet)", "", "- First.",
                                    "- Second.", "", "## 1.0.0", "", "- Old.", ""]))
        self.assertIn('__version__ = "1.1.0"', (package / "__init__.py").read_text(encoding='utf-8'))
        self.assertEqual(sorted(path.name for path in notes.iterdir()), ["README.md"])
        with self.assertRaises(ValueError):
            collect_changes.collect("1.2.0", self.checkout)

    def test_feature_pr_can_share_its_unreleased_base_version(self):
        package = self.checkout / "document_search"
        package.mkdir()
        version = package / "__init__.py"
        version.write_text('__version__ = "1.0.0"\n', encoding='utf-8')
        self.git(self.checkout, "add", "document_search")
        self.git(self.checkout, "commit", "-m", "Released application")
        self.git(self.checkout, "update-ref", "refs/remotes/origin/main", "HEAD")
        version.write_text('__version__ = "1.1.0"\n', encoding='utf-8')
        (self.checkout / "CHANGELOG.md").write_text("## 1.1.0\nFeature fixture\n", encoding='utf-8')
        self.git(self.checkout, "add", "document_search", "CHANGELOG.md")
        self.git(self.checkout, "commit", "-m", "Unreleased feature version")
        feature = self.git(self.checkout, "rev-parse", "HEAD")
        (self.checkout / "main.py").write_text('print("feature fix")\n', encoding='utf-8')
        self.git(self.checkout, "add", "main.py")
        self.git(self.checkout, "commit", "-m", "Fix at the same target version")
        env = {"SDS_BASE_SHA": feature, "GITHUB_REF": "refs/pull/1/merge", "GITHUB_BASE_REF": "feature/base"}
        with patch.object(check_version, "ROOT", self.checkout), patch.dict(os.environ, env), redirect_stdout(io.StringIO()):
            self.assertEqual(check_version.main(), 0)
            with patch.dict(os.environ, {"GITHUB_BASE_REF": "main"}):
                self.assertEqual(check_version.main(), 1)


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.lock = self.root / "requirements.lock"
        self.lock.write_text("Fake dependency lock for offline tests\n", encoding="utf-8")
        self.python = self.root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self.python.parent.mkdir(parents=True)
        self.python.write_bytes(b"")
        self.marker = self.root / ".venv/.dependency-lock.sha256"

    def tearDown(self):
        self.directory.cleanup()

    def test_package_install_uses_hashes_and_records_success(self):
        with patch.object(bootstrap.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(bootstrap.prepare_environment(self.root), self.python)
            install = run.call_args_list[0].args[0]
            self.assertIn("--require-hashes", install)
        self.assertEqual(self.marker.read_text(encoding='utf-8').strip(), hashlib.sha256(self.lock.read_bytes()).hexdigest())

    def test_unchanged_lock_needs_no_network_package_install(self):
        self.marker.write_text(hashlib.sha256(self.lock.read_bytes()).hexdigest(), encoding="ascii")
        with patch.object(bootstrap.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            bootstrap.prepare_environment(self.root)
        self.assertEqual(run.call_count, 1)
        self.assertNotIn("pip", run.call_args.args[0])

    def test_changed_lock_refreshes_packages(self):
        self.marker.write_text("old-lock-checksum", encoding="ascii")
        with patch.object(bootstrap.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            with redirect_stdout(io.StringIO()): bootstrap.prepare_environment(self.root)
        self.assertIn("pip", run.call_args_list[0].args[0])

    def test_update_precompiles_application_and_logs_nonfatal_failure(self):
        (self.root / 'main.py').touch()
        (self.root / 'document_search').mkdir()
        self.marker.write_text(hashlib.sha256(self.lock.read_bytes()).hexdigest(), encoding='ascii')
        responses = [subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1, '', 'synthetisch')]
        stream = io.StringIO()
        with patch.object(bootstrap, 'run_process', side_effect=responses) as run, redirect_stdout(stream):
            self.assertEqual(bootstrap.prepare_environment(self.root, updated=True), self.python)
        self.assertEqual(run.call_args.args[0][1:], ['-m', 'compileall', '-q', 'main.py', 'document_search'])
        self.assertEqual(stream.getvalue(), '')
        self.assertIn('synthetisch', (self.root / '.cache/bootstrap.log').read_text(encoding='utf-8'))

    def test_failed_install_does_not_mark_dependencies_ready(self):
        with patch.object(bootstrap.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
            with redirect_stdout(io.StringIO()), self.assertRaises(bootstrap.SetupError):
                bootstrap.prepare_environment(self.root)
        self.assertFalse(self.marker.exists())

    def test_failed_qt_probe_invalidates_dependency_marker(self):
        self.marker.write_text(hashlib.sha256(self.lock.read_bytes()).hexdigest(), encoding="ascii")
        with patch.object(bootstrap.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
            with self.assertRaises(bootstrap.SetupError): bootstrap.prepare_environment(self.root)
        self.assertFalse(self.marker.exists())

    def test_setup_lock_prevents_concurrent_updates_and_releases(self):
        with bootstrap.setup_lock(self.root):
            with self.assertRaises(bootstrap.SetupError):
                with bootstrap.setup_lock(self.root): self.fail("Concurrent setup")
        with bootstrap.setup_lock(self.root): pass

    def test_start_checks_no_update_until_explicitly_requested(self):
        with patch.object(bootstrap, "ROOT", self.root), patch.object(bootstrap, "update_checkout", return_value="updated") as update, \
             patch.object(bootstrap, "prepare_environment", return_value=self.python):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(bootstrap.main(["--prepare-only"]), 0)
                update.assert_not_called()
                self.assertEqual(bootstrap.main(["--update", "--prepare-only"]), 0)
                update.assert_called_once_with(self.root)

    def test_windows_testlauf_attaches_to_console_for_both_argument_forms(self):
        from contextlib import nullcontext
        from types import SimpleNamespace

        windows = SimpleNamespace(name='nt')
        python = self.root / 'python.exe'
        python.with_name('pythonw.exe').touch()
        with (patch.object(bootstrap, 'os', windows),
              patch.object(bootstrap, 'setup_lock', return_value=nullcontext()),
              patch.object(bootstrap, 'prepare_environment', return_value=python),
              patch.object(bootstrap, 'environment_ready', return_value=False),
              patch.object(bootstrap, 'run_process', return_value=subprocess.CompletedProcess([], 0)) as run,
              redirect_stdout(io.StringIO())):
            for arguments in (['--testlauf', 'plan.json'], ['--testlauf=plan.json']):
                self.assertEqual(bootstrap.main(arguments), 0)
                self.assertEqual(run.call_args.args[0][0], str(python))
                self.assertTrue(run.call_args.kwargs['gui'])
            self.assertEqual(bootstrap.main([]), 0)
            self.assertEqual(run.call_args.args[0][0], str(python.with_name('pythonw.exe')))

    def test_windows_startmessung_starts_main_with_console_python(self):
        """Runde Q-c3: ``--startmessung`` braucht stdout (Messzeilen) – python.exe wie ``--testlauf``."""
        from contextlib import nullcontext
        from types import SimpleNamespace

        windows = SimpleNamespace(name='nt')
        python = self.root / 'python.exe'
        python.with_name('pythonw.exe').touch()
        with (patch.object(bootstrap, 'os', windows),
              patch.object(bootstrap, 'setup_lock', return_value=nullcontext()),
              patch.object(bootstrap, 'prepare_environment', return_value=python),
              patch.object(bootstrap, 'environment_ready', return_value=False),
              patch.object(bootstrap, 'run_process', return_value=subprocess.CompletedProcess([], 0)) as run,
              redirect_stdout(io.StringIO())):
            self.assertEqual(bootstrap.main(['--settings', 'x/settings.json', '--startmessung']), 0)
            self.assertEqual(run.call_args.args[0][0], str(python))
            self.assertTrue(run.call_args.kwargs['gui'])
            self.assertEqual(bootstrap.main(['--settings', 'x/settings.json']), 0)
            self.assertEqual(run.call_args.args[0][0], str(python.with_name('pythonw.exe')))
            self.assertFalse(run.call_args.kwargs['gui'])

    def test_unsupported_future_python_is_rejected_before_environment_changes(self):
        with patch.object(bootstrap.sys, "version_info", (3, 15, 0)), \
             patch.object(bootstrap, "prepare_environment") as prepare, \
             patch.object(bootstrap, "update_checkout") as update:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(bootstrap.main(["--prepare-only"]), 1)
            prepare.assert_not_called()
            update.assert_not_called()
