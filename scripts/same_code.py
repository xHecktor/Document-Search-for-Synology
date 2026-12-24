"""Prove that a change of comments and docstrings did not change any code.

``python scripts/same_code.py [--base origin/main] [--strings PREFIX ...]`` compares the syntax tree of every
changed Python file with its version in ``--base``, without comments and docstrings. Any other difference, a new
or a missing file is an error. For files below a ``--strings`` prefix the wording of string literals may differ
too (for example translated messages of the Testlauf); everything else must still be the same.
"""

import argparse
import ast
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def shape(source, *, strings=False):
    """The syntax tree as text without docstrings; with ``strings`` also without the wording of literals."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and ast.get_docstring(node, clean=False) is not None):
            node.body[0].value.value = "docstring"
        elif strings and isinstance(node, ast.Constant) and isinstance(node.value, str):
            node.value = "text"
    return ast.dump(tree)


def git(root, *arguments):
    return subprocess.run(["git", *arguments], cwd=root, capture_output=True)


def differences(base, prefixes=(), root=ROOT):
    start = git(root, "merge-base", base, "HEAD").stdout.decode().strip()
    if not start:
        raise SystemExit(f"No common commit with {base}; run git fetch first.")
    names = git(root, "diff", "--name-only", "-z", "--no-renames", start).stdout.decode("utf-8").split("\0")
    names += git(root, "ls-files", "-z", "--others", "--exclude-standard").stdout.decode("utf-8").split("\0")
    found = []
    for name in sorted({name for name in names if name.endswith((".py", ".pyw"))}):
        old, new = git(root, "show", f"{start}:{name}"), root / name
        if old.returncode or not new.is_file():
            found.append(f"{name}: file {'added' if old.returncode else 'removed'}")
            continue
        strings = name.startswith(tuple(prefixes)) if prefixes else False
        before = shape(old.stdout.decode("utf-8-sig"), strings=strings)
        after = shape(new.read_text(encoding="utf-8-sig"), strings=strings)
        if before != after:
            found.append(f"{name}: code differs")
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--strings", nargs="*", default=[])
    args = parser.parse_args()
    found = differences(args.base, args.strings)
    print("\n".join(found) or "Only comments, docstrings and allowed texts differ.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
