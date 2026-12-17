"""CI release discipline for application changes.

A pull request (or a squash commit on ``main``) that changes the application either adds a change
note ``changes/<part>.md`` (normal case: the version stays, so parallel parts do not conflict) or
raises the version in ``document_search/__init__.py`` with a ``CHANGELOG.md`` entry (release,
prepared with ``scripts/collect_changes.py``).
"""

import ast
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = "document_search/__init__.py"


def parse_version(source):
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__version__" for target in node.targets):
            version = ast.literal_eval(node.value)
            if isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version):
                return tuple(map(int, version.split(".")))
    raise ValueError("A semantic __version__ is required")


def main():
    base = os.environ.get("SDS_BASE_SHA", "")
    ref=os.environ.get("GITHUB_REF", "")
    base_branch = os.environ.get("GITHUB_BASE_REF", "")
    feature_branch = ref.startswith("refs/heads/") and ref != "refs/heads/main"
    feature_pr = ref.startswith("refs/pull/") and base_branch not in {"", "main"}
    if feature_branch or feature_pr:
        # Unreleased feature branches can share a target version with work based on them.
        common=subprocess.run(["git","merge-base","origin/main","HEAD"],cwd=ROOT,capture_output=True,text=True)
        if common.returncode==0: base=common.stdout.strip()
    if not re.fullmatch(r"[a-f0-9]{40}", base) or base == "0" * 40:
        print("Version check: no previous revision supplied.")
        return 0
    old = subprocess.run(["git", "show", f"{base}:{VERSION_FILE}"], cwd=ROOT, capture_output=True, text=True)
    if old.returncode:
        print("Version check: first application version.")
        return 0
    changes = subprocess.run(["git", "diff", "--name-only", base, "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    application_changed = any(path.startswith(("document_search/", "packaging/")) or path in {
        "main.py", "scripts/bootstrap.py", "scripts/launch.pyw", "scripts/build_windows.py", "requirements.lock", "requirements.txt", "requirements-build.lock"
    } for path in changes)
    current = parse_version((ROOT / VERSION_FILE).read_text(encoding="utf-8"))
    previous = parse_version(old.stdout)
    if current < previous:
        print("The version in document_search/__init__.py must not decrease.")
        return 1
    if application_changed and current == previous:
        if any(change_note(path) for path in changes):
            print("Version check passed: change note in changes/, version", ".".join(map(str, current)))
            return 0
        print("Application changes require a change note changes/<part>.md (see changes/README.md).")
        return 1
    if application_changed:
        version = ".".join(map(str, current))
        if not re.search(rf"^## {re.escape(version)}(?:\s|$)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.MULTILINE):
            print("The application version requires a CHANGELOG entry.")
            return 1
    print("Version check passed:", ".".join(map(str, current)))
    return 0


def change_note(path):
    return path.startswith("changes/") and path.endswith(".md") and path != "changes/README.md" and (ROOT / path).is_file()


if __name__ == "__main__":
    raise SystemExit(main())
