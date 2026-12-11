"""Synthetic typed user-data fixture for native installer preservation checks."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from document_search.config.settings import Config, SettingsStore
from document_search.config.saved_searches import SavedSearches
from document_search.drive.paths import PathMapping
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.api_diagnostics.reports import new_report
from document_search.api_diagnostics.store import DiagnosticStore

FILES = ("settings.json", "saved-searches.json", "api-diagnostics.sqlite")


def snapshot(root):
    return {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in FILES}


def create(root):
    root = Path(root)
    if root.exists() and any(root.iterdir()):
        raise ValueError("Installer fixture requires an empty synthetic directory")
    root.mkdir(parents=True, exist_ok=True)
    SettingsStore(root/FILES[0]).save(Config(
        dsm_url="https://nas.example.invalid", username="synthetic-installer-test",
        history_enabled=False, page_size=50,
        local_mappings=(PathMapping("/home/Drive", r"C:\Synthetic Drive"),),
        smb_mappings=(PathMapping("/team", r"\\synthetic.invalid\team"),),
    ))
    SavedSearches(root/FILES[1]).save_query("Synthetic saved search", NasQuery(
        text="synthetic installer fixture",
        extra_criteria=({"group":[
            dict(field="SYNOMDExtension", operator="exact", value="pdf", end=""),
            dict(field="SYNOMDExtension", operator="exact", value="docx", end=""),
        ]},),
    ), ResultFilters())
    report = new_report(tool="developer-tools",check_type="diagnostics")
    report["application_version"] = "0.14.1"
    DiagnosticStore(root/FILES[2]).save(report)
    (root/"fixture-manifest.json").write_text(json.dumps(
        dict(files=snapshot(root),report_id=report["id"])),encoding="utf-8")


def verify(root):
    root = Path(root)
    manifest = json.loads((root/"fixture-manifest.json").read_text(encoding="utf-8"))
    if snapshot(root) != manifest["files"]:
        raise ValueError("Installer changed synthetic user data")
    config = SettingsStore(root/FILES[0]).load()
    if config.username != "synthetic-installer-test" or config.page_size != 50 or config.history_enabled:
        raise ValueError("Settings no longer readable")
    if config.local_mappings != (PathMapping("/home/Drive", r"C:\Synthetic Drive"),) or config.smb_mappings != (PathMapping("/team", r"\\synthetic.invalid\team"),):
        raise ValueError("Storage mappings no longer readable")
    saved = SavedSearches(root/FILES[1]).documents()["Synthetic saved search"]
    query = NasQuery.from_dict(saved["nas_query"])
    if query.text != "synthetic installer fixture" or len(query.to_dict()["extra_criteria"][0]["group"]) != 2:
        raise ValueError("Saved search no longer readable")
    history = DiagnosticStore(root/FILES[2]).history()
    if not any(r["id"]==manifest["report_id"] and r["application_version"]=="0.14.1" for r in history):
        raise ValueError("Diagnostic history no longer readable")
    if snapshot(root) != manifest["files"]:
        raise ValueError("Loading synthetic user data unexpectedly changed its bytes")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action",choices=("create","verify"))
    parser.add_argument("directory",type=Path)
    args = parser.parse_args()
    (create if args.action=="create" else verify)(args.directory)
    print("Synthetic user-data fixture",args.action,"passed; no NAS access")


if __name__ == "__main__":
    main()
