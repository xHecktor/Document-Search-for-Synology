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

SINGLE = "g01-drive-einzel-download"
MULTIPLE = "g02-drive-mehrfach-download"
PUBLIC_IDS = frozenset((
    "a01-suche-dialoge", "a02-kennzeichnungen", "a03-negation-endung",
    "a04-negation-besitzer", "a05-negation-bewertung", "a06-nicht-zwischen",
    "a07-nicht-uebertragbar", "a08-kennzeichnung-nicht-uebertragbar",
    "b01-universal-foto", "b02-drive-freigabe-pdf", "b03-drive-freigabe-bild",
    "b04-laufwerk-papierkorb-mehrfach", "c-ansicht-cache",
    "d-ablage-neustart", "e-extern-sichtbelege", SINGLE, MULTIPLE,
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
    result = {"test": identifier, "bestanden": passed, "downloads": count}
    if identifier == SINGLE:
        # Both downloads are copies of the same known PDF but have different
        # target names; matching digests detect a damaged duplicate download.
        valid = (len(groups) == 2 and all(len(items) == 1 for items in groups)
                 and all(good_file(items[0]) for items in groups)
                 and groups[0][0]["name"] != groups[1][0]["name"]
                 and groups[0][0]["sha256"] == groups[1][0]["sha256"])
        result["datenpruefung"] = valid
        result["bestanden"] = passed and valid
    elif identifier == MULTIPLE:
        valid = (len(groups) == 1 and len(groups[0]) == 2
                 and all(good_file(item) for item in groups[0])
                 and len({item["name"] for item in groups[0]}) == 2)
        result["datenpruefung"] = valid
        result["bestanden"] = passed and valid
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
            outcomes.append({"test": identifier, "bestanden": False, "bericht_lesbar": False})
    ids = {value["test"] for value in outcomes}
    for identifier in (SINGLE, MULTIPLE):
        if identifier not in ids:
            outcomes.append({"test": identifier, "bestanden": False, "bericht_vorhanden": False})
    return {
        "schema": 1,
        "hinweis": "Nur lokale Pruefergebnisse; reale Windows- und NAS-Abnahme erforderlich.",
        "anzahl": len(outcomes),
        "bestanden": sum(bool(item["bestanden"]) for item in outcomes),
        "fehlgeschlagen": sum(not item["bestanden"] for item in outcomes),
        "tests": sorted(outcomes, key=lambda item: item["test"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--berichte", required=True, type=Path)
    args = parser.parse_args()
    folder = args.berichte.expanduser().resolve()
    if not folder.is_dir():
        parser.error("Berichtordner nicht gefunden.")
    summary = summarize(folder)
    # Raw JSON reports include private names and paths. Only aggregates are
    # written alongside them, never to stdout or a repository directory.
    output = folder / "pruefergebnis-ohne-inhalte.json"
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Prueflaeufe: {summary['anzahl']} | OK: {summary['bestanden']} | Fehler: {summary['fehlgeschlagen']}")
    for item in summary["tests"]:
        print(f"{item['test']}: {'OK' if item['bestanden'] else 'FEHLER'}")
    for identifier in (SINGLE,MULTIPLE):
        item=next((value for value in summary['tests'] if value['test']==identifier),{})
        print(f"Datenpruefung {identifier}: {'OK' if item.get('datenpruefung') is True else 'NICHT BESTAETIGT'}")
    return 1 if summary["fehlgeschlagen"] else 0


if __name__ == "__main__":
    sys.exit(main())
