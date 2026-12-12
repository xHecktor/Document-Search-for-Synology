"""Choose the modules and runners for the quick test workflow (.github/workflows/test-modules.yml).

Reads INPUT_MODULES, INPUT_OS and INPUT_REPEAT (manual start) or tests/ci-modules.txt (draft pull
request) and prints GitHub step outputs. Only names made of letters, digits and ``_ - . * ?`` that
match at least one file in tests/ are accepted, so nothing from the input reaches a shell unchecked.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIST_FILE = ROOT / "tests" / "ci-modules.txt"
NAME = re.compile(r"^[A-Za-z0-9_.*?-]+$")
RUNNERS = {"both": ["ubuntu-latest", "windows-latest"], "windows": ["windows-latest"], "linux": ["ubuntu-latest"]}


def listed_modules(path: Path = LIST_FILE) -> list[str]:
    if not path.exists():
        return []
    names = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        names.extend(line.split())
    return names


def checked(names: list[str], tests: Path = ROOT / "tests") -> list[str]:
    for name in names:
        if not NAME.match(name):
            raise SystemExit(f"Invalid module name: {name!r}")
        pattern = name if name.endswith(".py") or name.endswith("*") else name + ".py"
        if not any(tests.glob(pattern)):
            raise SystemExit(f"No test module matches {name!r}")
    return names


def repeat_value(text: str) -> int:
    value = int(text or 1)
    if not 1 <= value <= 10:
        raise SystemExit("repeat must be between 1 and 10")
    return value


def main(argv: list[str] | None = None) -> int:
    if "--check-empty" in (sys.argv[1:] if argv is None else argv):
        names = listed_modules()
        if names:
            print(f"tests/ci-modules.txt must be empty before review, found: {' '.join(names)}", file=sys.stderr)
            return 1
        return 0
    manual = os.environ.get("INPUT_MODULES", "").strip()
    names = checked(manual.split() if manual else listed_modules())
    runners = RUNNERS.get(os.environ.get("INPUT_OS") or "both")
    if runners is None:
        raise SystemExit("os must be both, windows or linux")
    repeat = repeat_value(os.environ.get("INPUT_REPEAT", ""))
    print(f"modules={' '.join(names)}")
    print(f"matrix={json.dumps(runners)}")
    print(f"repeat={repeat}")
    if not names:
        print("No modules selected; quick run skipped.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
