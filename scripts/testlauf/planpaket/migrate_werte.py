"""Extract private fixture references from the historical 0.26 test package.

The source folder and generated values stay on the user's PC, outside Git.
No private value is ever printed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def read_step(source: Path, name: str, number: int, key: str, index: int | None = None):
    plan = json.loads((source / f"{name}.json").read_text(encoding="utf-8-sig"))
    value = plan["schritte"][number - 1][key]
    return value if index is None else value[index]


def extract(source: Path) -> dict[str, str]:
    # Index positions are from the 15-plan package dated 26 Oct 2026.
    a = lambda name, number, key, index=None: read_step(source, name, number, key, index)
    or_query = a("a01-suche-dialoge", 15, "wert")
    if or_query.count(" OR ") != 1:
        raise ValueError("Abweichender historischer OR-Test in A01.")
    words = {
        "SEARCH_GENERAL": a("a01-suche-dialoge", 7, "wert"),
        "SEARCH_SECOND": or_query.split(" OR ", 1)[1],
        "SEARCH_PHRASE": a("a01-suche-dialoge", 18, "wert").strip('"'),
        "LABEL_A": a("a02-kennzeichnungen", 3, "namen", 0),
        "LABEL_B": a("a02-kennzeichnungen", 8, "namen", 1),
        "LABEL_C": a("a02-kennzeichnungen", 16, "namen", 0),
        "LABEL_D": a("a02-kennzeichnungen", 16, "namen", 1),
        "TEXT_NAME": a("a02-kennzeichnungen", 7, "name_enthaelt"),
        "PHOTO_STEM": a("b01-universal-foto", 1, "wert"),
        "PHOTO_NAME": a("b01-universal-foto", 5, "name"),
        "PHOTO_FOLDER_HINT": "__ORDNERTEIL_ERGAENZEN__",
        "DRIVE_PDF_STEM": a("b02-drive-freigabe-pdf", 2, "wert"),
        "DRIVE_PDF_NAME": a("b02-drive-freigabe-pdf", 6, "name"),
        "PDF_SEARCH_WORD": a("b02-drive-freigabe-pdf", 10, "wort"),
        "DRIVE_IMAGE_STEM": a("b03-drive-freigabe-bild", 2, "wert"),
        "DRIVE_IMAGE_NAME": a("b03-drive-freigabe-bild", 6, "name"),
        "SEARCH_OTHER": a("b04-laufwerk-papierkorb-mehrfach", 2, "wert"),
        "SEARCH_BOOK": a("b04-laufwerk-papierkorb-mehrfach", 6, "wert"),
        "SEARCH_MANY_IMAGES": a("c-ansicht-cache", 2, "wert"),
    }
    if not all(isinstance(value, str) and value for value in words.values()):
        raise ValueError("Mindestens ein historischer Fixture-Wert ist leer.")
    return words


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Alter privater Planordner")
    parser.add_argument("--output", type=Path, required=True, help="Neues privates JSON außerhalb Git")
    args = parser.parse_args()
    target = args.output.expanduser().resolve()
    if target.exists():
        parser.error("Ziel existiert bereits; private Einstellungen werden nicht überschrieben.")
    if any((ancestor / ".git").exists() for ancestor in (target.parent, *target.parent.parents)):
        parser.error("Private Testwerte dürfen nicht im Git-Checkout liegen.")
    try:
        values = extract(args.source)
    except (OSError, KeyError, IndexError, ValueError) as error:
        parser.error(f"Historisches Testpaket konnte nicht gelesen werden: {type(error).__name__}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as handle:
        json.dump(values, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print("Private Testwerte übernommen, ohne Inhalte auszugeben.")
    print("PHOTO_FOLDER_HINT muss noch auf einen eindeutigen Ordnerteil gesetzt werden.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
