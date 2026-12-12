"""Privacy check before a push: runs scripts/privacy_check.py on what is about to be published.

Called by the Git hook scripts/hooks/pre-push (installed by start.cmd via ``core.hooksPath``).
Git passes one line per pushed ref on stdin: ``<local ref> <local sha> <remote ref> <remote sha>``.
For each ref the check covers the files of the pushed commit and the messages of all new commits.
Private terms come from the environment variable SDS_PRIVATE_BEGRIFFE or, if it is not set, from
``%LOCALAPPDATA%/SynologyDocumentSearch/Labor/private-begriffe.txt``. Terms are never printed.
Exit code 1 stops the push.
"""
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZERO = "0" * 40
ENV_TERMS = "SDS_PRIVATE_BEGRIFFE"


def git(*args, text=True):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=text, check=True).stdout


def term_file():
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / "SynologyDocumentSearch" / "Labor" / "private-begriffe.txt" if base else None


def environment():
    env = os.environ.copy()
    if not env.get(ENV_TERMS):
        path = term_file()
        if path and path.is_file():
            env[ENV_TERMS] = path.read_text(encoding="utf-8")
    return env


def new_commits(local, remote):
    if remote != ZERO:
        return git("rev-list", f"{remote}..{local}").split()
    return git("rev-list", local, "--not", "--remotes").split()


def check_ref(local, remote, env):
    with tempfile.TemporaryDirectory(prefix="sds-push-") as work:
        files = Path(work) / "files"
        texts = Path(work) / "texts"
        files.mkdir()
        texts.mkdir()
        archive = Path(work) / "tree.tar"
        archive.write_bytes(git("archive", "--format=tar", local, text=False))
        with tarfile.open(archive) as tar:
            tar.extractall(files, filter="data")
        archive.unlink()
        for number, sha in enumerate(new_commits(local, remote)):
            (texts / f"commit-{number:04d}.txt").write_text(git("log", "-1", "--format=%B", sha), encoding="utf-8")
        result = 0
        for target, label in ((files, "files"), (texts, "commit messages")):
            run = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "privacy_check.py"), str(target)],
                                 env=env, capture_output=True, text=True)
            if run.returncode:
                print(f"Privacy check failed in {label} of {local[:12]}:", file=sys.stderr)
                print(run.stdout.replace(str(target), "").strip(), file=sys.stderr)
                result = 1
        return result


def main(stdin):
    env = environment()
    if not env.get(ENV_TERMS):
        print("Privacy check without private terms (no SDS_PRIVATE_BEGRIFFE, no term file).", file=sys.stderr)
    result = 0
    for line in stdin:
        parts = line.split()
        if len(parts) != 4 or parts[1] == ZERO:
            continue  # malformed line or deletion of a remote ref
        result |= check_ref(parts[1], parts[3], env)
    if result:
        print("Push stopped. Fix the findings, then push again.", file=sys.stderr)
    return result


if __name__ == "__main__":
    sys.exit(main(sys.stdin))
