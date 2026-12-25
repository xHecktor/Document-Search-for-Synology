"""Render public UI-test templates with private values kept outside Git.

Only standard-library modules are used. Never prints substituted values.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT / "templates"
SLOT = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")


def inside_git(path: Path) -> bool:
    for parent in (path, *path.parents):
        if (parent / ".git").exists():
            return True
    return False


def substitute(value, settings: dict[str, str]):
    if isinstance(value, str):
        return SLOT.sub(lambda match: settings[match.group(1)], value)
    if isinstance(value, list):
        return [substitute(item, settings) for item in value]
    if isinstance(value, dict):
        return {key: substitute(item, settings) for key, item in value.items()}
    return value


def selection_from_private_plan(plan: dict, values: dict[str, str]) -> list[dict[str, str]]:
    """Validate the read-only Phase-2 selection plan before reusing its references.

    Neither this function nor the renderer prints the selected names/paths.
    """
    if not isinstance(plan, dict) or plan.get("version") != 1 or not isinstance(plan.get("schritte"), list):
        raise ValueError("Private Drive selection plan has no valid structure.")
    steps = plan["schritte"]
    # Accept only the non-mutating GUI steps emitted by labor_d_auswahl.py.
    # This is input validation; the private plan itself is never executed here.
    allowed = {"einstellung", "suchwort", "modus", "kennzeichnung",
               "suchen", "warten_bis", "markiere_mehrere"}
    if any(not isinstance(step, dict) or step.get("aktion") not in allowed
           for step in steps):
        raise ValueError("Private Drive selection plan contains actions that are not allowed.")
    filters = [step for step in steps if step.get("aktion") == "kennzeichnung"]
    choices = [step for step in steps if step.get("aktion") == "markiere_mehrere"]
    if (len(filters) != 1 or filters[0].get("namen") != [values["LABEL_A"], values["LABEL_B"]]
            or filters[0].get("verknuepfung") != "oder" or len(choices) != 1):
        raise ValueError("Drive selection plan does not match the B04/G02 label query.")
    refs = choices[0].get("treffer")
    if not isinstance(refs, list) or len(refs) != 2:
        raise ValueError("Drive selection plan must contain exactly two references.")
    for ref in refs:
        if (not isinstance(ref, dict) or set(ref) != {"name", "quelle", "ordner_enthaelt"}
                or ref["quelle"] != "drive"
                or any(not isinstance(ref[key], str) or not ref[key].strip()
                       or len(ref[key]) > 4096 or "\x00" in ref[key]
                       for key in ("name", "ordner_enthaelt"))):
            raise ValueError("Drive selection references are incomplete.")
    if (refs[0]["name"], refs[0]["ordner_enthaelt"]) == (refs[1]["name"], refs[1]["ordner_enthaelt"]):
        raise ValueError("Drive selection plan contains the same reference twice.")
    return [dict(ref) for ref in refs]


def prepare(values: dict, *, external_actions: bool = False,
            drive_selection_plan: dict | None = None) -> dict[str, dict]:
    if not isinstance(values, dict) or any(
        not isinstance(key, str) or not isinstance(value, str)
        or not value.strip() or "\x00" in value or len(value) > 4096
        for key, value in values.items()
    ):
        raise ValueError("Private test values must be short texts and not empty.")
    plans = {}
    required = set()
    for path in sorted(TEMPLATES.glob("*.json")):
        raw = path.read_text(encoding="utf-8")
        required.update(SLOT.findall(raw))
        plans[path.name] = json.loads(raw)
    missing = sorted(required - values.keys())
    if missing:
        raise ValueError("Missing private values: " + ", ".join(missing))
    unfinished = sorted(key for key in required if values[key].startswith("__") and values[key].endswith("__"))
    if unfinished:
        raise ValueError("Private values still to be entered: " + ", ".join(unfinished))

    for name, plan in plans.items():
        plan = substitute(plan, values)
        if name == "e-external-screenshots.json" and not external_actions:
            # The default unattended run must never launch Explorer/DSM.
            plan["schritte"] = [
                {**step, "ausfuehren": False}
                if step["aktion"] == "aktion" and step.get("ausfuehren")
                else step
                for step in plan["schritte"]
                if step["aktion"] != "bildschirmfoto"
            ]
        if SLOT.search(json.dumps(plan, ensure_ascii=False)):
            raise ValueError(f"Open placeholder in {name}.")
        plans[name] = plan
    if drive_selection_plan is not None:
        refs = selection_from_private_plan(drive_selection_plan, values)
        for name in ("b04-drive-recycle-bin-multiple.json",
                     "g02-drive-multiple-download.json"):
            selections = [step for step in plans[name]["schritte"]
                          if step["aktion"] == "markiere_mehrere"]
            if len(selections) != 1:
                raise ValueError("B04/G02 template has no unambiguous multiple selection.")
            selections[0]["treffer"] = [dict(ref) for ref in refs]
    return plans


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--values", type=Path, required=True,
                        help="values.private.json, not stored in the repository")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--allow-external", action="store_true",
                        help="deliberately open Explorer and File Station in plan E")
    parser.add_argument("--drive-selection-plan", type=Path,
                        help="local read-only phase 2 selection plan for B04/G02")
    args = parser.parse_args()

    output = args.output.expanduser().resolve()
    if inside_git(output):
        parser.error("Generated private plans must not be in a Git checkout.")
    if not args.values.is_file():
        parser.error("Private values file missing; see the README in the plan package.")
    try:
        values = json.loads(args.values.read_text(encoding="utf-8-sig"))
        selection = None
        if args.drive_selection_plan is not None:
            private_plan = args.drive_selection_plan.expanduser().resolve()
            if inside_git(private_plan) or private_plan.stat().st_size > 256 * 1024:
                raise ValueError("Private Drive selection plan is in a repository or larger than 256 KiB.")
            selection = json.loads(private_plan.read_text(encoding="utf-8-sig"))
        plans = prepare(values, external_actions=args.allow_external,
                        drive_selection_plan=selection)
    except (ValueError, KeyError, json.JSONDecodeError) as error:
        parser.error(str(error))

    output.mkdir(parents=True, exist_ok=True)
    for name, plan in plans.items():
        (output / name).write_text(
            json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(f"{len(plans)} test plans created in: {output}")
    print("External actions:", "deliberately enabled" if args.allow_external else "disabled")
    return 0


if __name__ == "__main__":
    sys.exit(main())
