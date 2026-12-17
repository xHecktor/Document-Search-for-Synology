"""Prepare a release: move change notes from changes/ into CHANGELOG.md and set the version."""

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "document_search/__init__.py"
CHANGELOG = ROOT / "CHANGELOG.md"


def notes(root=ROOT):
    return sorted(path for path in (root / "changes").glob("*.md") if path.name != "README.md")


def collect(version, root=ROOT):
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Version must look like 1.2.3")
    files = notes(root)
    if not files:
        raise ValueError("No change notes in changes/")
    body = "\n".join(path.read_text(encoding="utf-8").strip() for path in files)
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    match = re.search(r"^## ", changelog, re.MULTILINE)
    section = f"## {version} (not released yet)\n\n{body}\n\n"
    changelog = changelog[:match.start()] + section + changelog[match.start():] if match else changelog.rstrip() + "\n\n" + section
    (root / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    version_file = root / "document_search/__init__.py"
    source = version_file.read_text(encoding="utf-8")
    version_file.write_text(re.sub(r'__version__ = "[^"]*"', f'__version__ = "{version}"', source, count=1), encoding="utf-8")
    for path in files:
        path.unlink()
    return len(files)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python scripts/collect_changes.py <version>")
    print(f"{collect(sys.argv[1])} change notes moved into CHANGELOG.md")
