import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bootstrap  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


class PrePushCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.repo = base / "repo"
        (self.repo / "scripts" / "hooks").mkdir(parents=True)
        for name in ("privacy_check.py", "pre_push_check.py", "hooks/pre-push"):
            (self.repo / "scripts" / name).write_bytes((ROOT / "scripts" / name).read_bytes())
        (self.repo / "scripts" / "hooks" / "pre-push").chmod(0o755)
        self.remote = base / "remote.git"
        git(base, "init", "-q", "--bare", str(self.remote))
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "remote", "add", "origin", str(self.remote))
        git(self.repo, "config", "user.name", "Example")
        git(self.repo, "config", "user.email", "example@example.com")
        git(self.repo, "config", "core.hooksPath", "scripts/hooks")
        self.env = {**os.environ, "SDS_PRIVATE_BEGRIFFE": "Geheimwort", "LOCALAPPDATA": str(base)}
        self.commit("readme.md", "Beispiel\n", "Start")

    def tearDown(self):
        self.temp.cleanup()

    def commit(self, name, text, message):
        (self.repo / name).write_text(text, encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message)

    def push(self):
        return subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], cwd=self.repo,
                              env=self.env, capture_output=True, text=True)

    def test_clean_push_passes(self):
        self.assertEqual(self.push().returncode, 0)

    def test_private_term_in_file_stops_push_without_printing_it(self):
        self.commit("notiz.md", "Ein geheimwort steht hier\n", "Notiz")
        result = self.push()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("notiz.md:1: private_term", result.stderr)
        self.assertNotIn("geheimwort", (result.stderr + result.stdout).lower())

    def test_private_value_in_commit_message_stops_push(self):
        self.commit("notiz.md", "Beispiel\n", "Server " + ".".join(["10", "1", "2", "3"]) + ":5000")
        result = self.push()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("commit messages", result.stderr)

    def test_bootstrap_activates_hook_once_and_respects_own_setting(self):
        git(self.repo, "config", "--unset", "core.hooksPath")
        self.assertTrue(bootstrap.install_push_hook(self.repo))
        self.assertEqual(git(self.repo, "config", "--get", "core.hooksPath").strip(), "scripts/hooks")
        git(self.repo, "config", "core.hooksPath", ".githooks")
        self.assertFalse(bootstrap.install_push_hook(self.repo))
        self.assertEqual(git(self.repo, "config", "--get", "core.hooksPath").strip(), ".githooks")


if __name__ == "__main__":
    unittest.main()
