"""Privacy-minimal check of Windows acceptance reports.

Reads private reports locally. Prints and writes only public scenario IDs,
boolean results and aggregate byte counts; never filenames, paths, hits or logs.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

SINGLE = "g01-drive-single-download"
MULTIPLE = "g02-drive-multiple-download"
PUBLIC_IDS = frozenset((
    "a01-search-dialogs", "a02-labels", "a03-negation-extension",
    "a04-negation-owner", "a05-negation-rating", "a06-not-between",
    "a07-not-transferable", "a08-label-not-transferable",
    "b01-universal-photo", "b02-drive-share-pdf", "b03-drive-share-image",
    "b04-drive-recycle-bin-multiple", "c-view-cache",
    "d-storage-restart", "e-external-screenshots", SINGLE, MULTIPLE,
))


def transfers(report: dict) -> list[list[dict]]:
    return [step.get("messwerte", {}).get("heruntergeladen", [])
            for step in report.get("schritte", [])
            if step.get("aktion") == "aktion"
            and step.get("parameter", {}).get("name") == "herunterladen"]


def good_file(item: dict) -> bool:
    return (isinstance(item, dict)
            and isinstance(item.get("name"), str) and bool(item["name"])
            and type(item.get("groesse")) is int and item["groesse"] > 0
            and isinstance(item.get("sha256"), str)
            and re.fullmatch(r"[0-9a-fA-F]{64}", item["sha256"]) is not None)


def assess(identifier: str, report: dict) -> dict:
    passed = (report.get("bestanden") is True and not report.get('abgebrochen',False)
              and not any(step.get('ok') is False for step in report.get('schritte',[])))
    groups = transfers(report)
    count = sum(len(items) for items in groups)
    result = {"test": identifier, "passed": passed, "downloads": count}
    if identifier == SINGLE:
        # Both downloads are copies of the same known PDF but have different
        # target names; matching digests detect a damaged duplicate download.
        valid = (len(groups) == 2 and all(len(items) == 1 for items in groups)
                 and all(good_file(items[0]) for items in groups)
                 and groups[0][0]["name"] != groups[1][0]["name"]
                 and groups[0][0]["sha256"] == groups[1][0]["sha256"])
        result["data_check"] = valid
        result["passed"] = passed and valid
    elif identifier == MULTIPLE:
        valid = (len(groups) == 1 and len(groups[0]) == 2
                 and all(good_file(item) for item in groups[0])
                 and len({item["name"] for item in groups[0]}) == 2)
        result["data_check"] = valid
        result["passed"] = passed and valid
    return result


def summarize(folder: Path) -> dict:
    report_dirs = sorted(folder.glob("*/bericht.json"))
    outcomes = []
    for path in report_dirs:
        identifier = path.parent.name
        if identifier not in PUBLIC_IDS:
            # Only fixed public test IDs may ever be printed.
            continue
        try:
            report = json.loads(path.read_text(encoding="utf-8-sig"))
            outcomes.append(assess(identifier, report))
        except (OSError, ValueError, TypeError):
            outcomes.append({"test": identifier, "passed": False, "report_readable": False})
    ids = {value["test"] for value in outcomes}
    for identifier in (SINGLE, MULTIPLE):
        if identifier not in ids:
            outcomes.append({"test": identifier, "passed": False, "report_present": False})
    return {
        "schema": 2,
        "note": "Local check results only; a real acceptance test with Windows and the NAS is required.",
        "count": len(outcomes),
        "passed": sum(bool(item["passed"]) for item in outcomes),
        "failed": sum(not item["passed"] for item in outcomes),
        "tests": sorted(outcomes, key=lambda item: item["test"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", "--berichte", dest="reports", required=True, type=Path)
    args = parser.parse_args()
    folder = args.reports.expanduser().resolve()
    if not folder.is_dir():
        parser.error("Report folder not found.")
    summary = summarize(folder)
    # Raw JSON reports include private names and paths. Only aggregates are
    # written alongside them, never to stdout or a repository directory.
    output = folder / "check-result-without-contents.json"
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Check runs: {summary['count']} | OK: {summary['passed']} | Failed: {summary['failed']}")
    for item in summary["tests"]:
        print(f"{item['test']}: {'OK' if item['passed'] else 'FAILED'}")
    for identifier in (SINGLE,MULTIPLE):
        item=next((value for value in summary['tests'] if value['test']==identifier),{})
        print(f"Data check {identifier}: {'OK' if item.get('data_check') is True else 'NOT CONFIRMED'}")
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
