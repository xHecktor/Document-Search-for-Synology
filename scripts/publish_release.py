"""Publish the checksum-verified installer and the portable Spyder packages built from the tag."""

import argparse
import hashlib
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from document_search import __version__


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument(
        "--spyder", type=Path, help="Ordner mit den gebauten portablen Spyder-ZIPs"
    )
    args = parser.parse_args()
    if args.tag != "v" + __version__:
        raise ValueError("Release tag must match application version")
    installer = next(
        args.assets.rglob(f"Synology-Document-Search-{__version__}-Windows-x64.exe")
    )
    sums = next(args.assets.rglob("SHA256SUMS"))
    expected = next(
        line.split()[0]
        for line in sums.read_text().splitlines()
        if line.split()[1] == installer.name
    )
    if hashlib.sha256(installer.read_bytes()).hexdigest() != expected:
        raise ValueError("CI installer checksum mismatch")
    import json

    report = next(args.assets.rglob("installer-smoke.json"))
    if json.loads(report.read_text(encoding="utf-8-sig")).get("passed") is not True:
        raise ValueError("Installer smoke did not pass")
    notes = ROOT / "docs" / ("release-v" + __version__.replace(".", "") + ".md")
    if not notes.is_file():
        raise ValueError("Versioned release notes missing")
    portable = (
        sorted(str(path) for path in args.spyder.glob("Synology-Spyder-*.zip"))
        if args.spyder
        else []
    )
    if args.spyder and len(portable) != 2:
        raise ValueError("Beide portablen Spyder-Pakete müssen gebaut sein")
    existing = subprocess.run(
        ["gh", "release", "view", args.tag], cwd=ROOT, capture_output=True
    )
    if existing.returncode:
        subprocess.run(
            [
                "gh",
                "release",
                "create",
                args.tag,
                str(installer),
                str(sums),
                *portable,
                "--verify-tag",
                "--title",
                "Document Search for Synology " + __version__,
                "--notes-file",
                str(notes),
            ],
            cwd=ROOT,
            check=True,
        )
    else:
        subprocess.run(
            [
                "gh",
                "release",
                "upload",
                args.tag,
                str(installer),
                str(sums),
                *portable,
                "--clobber",
            ],
            cwd=ROOT,
            check=True,
        )


if __name__ == "__main__":
    main()
