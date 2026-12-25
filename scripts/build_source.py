"""Deterministic source distribution; no local settings, secrets, or dependencies."""

import hashlib
from pathlib import Path
import zipfile
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from document_search import __version__


def build(output_directory=None):
    files = [
        ROOT / name
        for name in (
            "main.py",
            "start.cmd",
            "requirements.txt",
            "requirements.lock",
            "requirements-build.lock",
            "config.example.json",
            "README.md",
            "CHANGELOG.md",
            "LICENSE",
            "Images/app.png",
        )
    ]
    for folder, pattern in (
        ("document_search", "*.py"),
        ("tests", "*.py"),
        ("scripts", "*.py"),
        ("scripts", "*.ps1"),
        ("tests", "*.ps1"),
        ("docs", "*.md"),
        ("docs/images", "*.png"),
        ("docs/test-results", "*.json"),
        ("tools/probes", "*.json"),
    ):
        files.extend((ROOT / folder).rglob(pattern))
    files.append(ROOT / "document_search/ocr/paddle-windows.lock")
    files.append(ROOT / "tests/fixtures/ocr_scan.png")
    files.extend(ROOT / "tests/fixtures/texte_de" / name for name in ("vorschau.json", "hauptfenster.json", "ocr.json", "filterleiste.json"))
    files.extend(ROOT / "translations" / name for name in ("de.ts", "en.ts"))
    files.append(ROOT / "tests/fixtures/synology-190-filters.json")
    files.extend((ROOT / "tests/fixtures").glob("legacy-searches-v*.json"))
    # Explicit allowlist, so private local settings never enter source archives.
    files.extend(ROOT / 'tests/fixtures/migration' / name for name in (
        'README.md','settings.json','search-history.json','saved-searches.json',
        'v040/saved-searches.json','v071/saved-searches.json','pdf-audit.sqlite',
        'SDS-Labor/labor.ini','SDS-Labor/protokoll.txt'))
    # Workshop file: does not exist in the public repository.
    files.extend(path for path in (ROOT / "docs/native-reference-template.json",) if path.is_file())
    files.extend((ROOT / "docs/screenshots").glob("*.png"))
    files.extend((ROOT / "scripts").glob("*.pyw"))
    files.extend((ROOT / "scripts/spyder").glob("*.zip"))
    files.extend((ROOT / "scripts/spyder").glob("*.json"))
    files.extend((ROOT / "packaging").glob("*.iss"))
    import json

    manifest = json.loads((ROOT / "licenses/SHA256.json").read_text())
    for relative in list(manifest) + ["README.md", "SHA256.json"]:
        path = (ROOT / "licenses" / relative).resolve()
        if path.is_relative_to((ROOT / "licenses").resolve()) and path.is_file():
            files.append(path)
    output_directory = Path(output_directory or ROOT / "dist")
    output_directory.mkdir(parents=True, exist_ok=True)
    archive = output_directory / f"Synology-Document-Search-{__version__}-source.zip"
    with zipfile.ZipFile(
        archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as output:
        for path in sorted(files):
            info = zipfile.ZipInfo(
                path.relative_to(ROOT).as_posix(), date_time=(1980, 1, 1, 0, 0, 0)
            )
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            output.writestr(info, path.read_bytes())
    return archive


if __name__ == "__main__":
    archive = build()
    print(archive)
    print("SHA-256:", hashlib.sha256(archive.read_bytes()).hexdigest())
