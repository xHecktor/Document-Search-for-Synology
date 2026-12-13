"""Enforce the Qt translation call form and track remaining literal UI text."""

import ast
import io
import json
from pathlib import Path
import sys
import tokenize
import unittest

from scripts.uebersetzung_zaehlung import ELEMENTE, Zaehler, aufrufname, kit_namen


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests/translation_guard_baseline.json"
QT_APPLICATIONS = {"QCoreApplication", "QGuiApplication", "QApplication"}
# Not part of the app: no translation, not counted.
EXCLUDED = {
    "document_search/ui/kit/gallery.py": "developer gallery of kit elements (python -m), not shipped or reachable in the app",
}


def identifier(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def literal(node, source):
    if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
        return False
    tokens = tokenize.generate_tokens(io.StringIO(ast.get_source_segment(source, node)).readline)
    return sum(token.type == tokenize.STRING for token in tokens) == 1


def violations(source, tree):
    contexts = {
        node.name for node in tree.body
        if isinstance(node, ast.ClassDef) and len(node.bases) == 1 and identifier(node.bases[0]) == "QObject"
        and len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
    }
    applications = QT_APPLICATIONS | {
        alias.asname for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
        for alias in node.names if alias.name in QT_APPLICATIONS and alias.asname
    }
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and node.attr == "translate"
                and identifier(node.value) in applications):
            yield node.lineno, "Qt-Übersetzung über die leere Bereichsklasse aufrufen"
        if not isinstance(node, ast.Call) or aufrufname(node) != "tr":
            continue
        if not isinstance(node.func, ast.Attribute) or identifier(node.func.value) not in contexts:
            yield node.lineno, "tr muss zur leeren Bereichsklasse des Moduls gehören"
            continue
        args = node.args
        if (node.keywords or not 1 <= len(args) <= 3 or not literal(args[0], source)
                or len(args) >= 2 and not literal(args[1], source)):
            yield node.lineno, "tr braucht ein einzelnes Literal und Positionsargumente"
            continue
        plurals = "%n" in args[0].value or "%Ln" in args[0].value
        if plurals != (len(args) == 3) or len(args) == 3 and isinstance(args[2], ast.Starred):
            yield node.lineno, "Mehrzahl braucht %n und eine Anzahl als drittes Argument"
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and token.string.startswith("#~"):
            key = token.string[2:].strip().split(maxsplit=1)
            if key and ":" in key[0]:
                yield token.start[0], "Doppelpunkt im Zusatzschlüssel #~"


def scan():
    counts = {}
    invalid = []
    widgets = ELEMENTE | kit_namen(ROOT) | {"MessageDialog", "about_dialog", "add_row"}
    for path in [ROOT / "main.py", *sorted((ROOT / "document_search").rglob("*.py"))]:
        if path.name.startswith("testlauf") and path.parent == ROOT / "document_search":
            continue
        relative = path.relative_to(ROOT).as_posix()
        if relative in EXCLUDED:
            continue
        source = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(source)
        counter = Zaehler(widgets)
        counter.visit(tree)
        if counter.z["texte"]:
            counts[relative] = counter.z["texte"]
        invalid.extend(f"{relative}:{line}: {reason}" for line, reason in violations(source, tree))
    return counts, invalid


class TranslationGuardTests(unittest.TestCase):
    def test_ui_literal_counts_match_exceptions_and_translation_calls_follow_the_rules(self):
        counts, invalid = scan()
        old = json.loads(BASELINE.read_text(encoding="utf-8"))
        differences = [f"{path}: {old.get(path, 0)} → {counts.get(path, 0)}"
                       for path in sorted(counts.keys() | old.keys()) if counts.get(path) != old.get(path)]
        self.assertEqual(invalid + differences, [], "\n".join(invalid + differences))

    def test_forbidden_forms_are_detected(self):
        source = '''\
class Texts(QObject): pass
Texts.tr("Open", "verb")
Texts.tr("%n file(s)", "", n)
Texts.tr(f"File {n}")
Texts.tr("a" + "b")
Texts.tr("a" "b")
Texts.tr("%n file(s)", "", n=n)
Texts.tr("%n file(s)")
def helper(text):
    return QCoreApplication.translate("Helper", text)
#~ field: note
'''
        self.assertEqual([line for line, _ in violations(source, ast.parse(source))], [4, 5, 6, 7, 8, 10, 11])


def update_baseline():
    counts, invalid = scan()
    old = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else counts
    for path, current in counts.items():
        if current > old.get(path, 0):
            invalid.append(f"{path}: {old.get(path, 0)} → {current}")
    if invalid:
        raise SystemExit("\n".join(invalid))
    BASELINE.write_text(json.dumps(counts, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if "--update" in sys.argv:
        update_baseline()
    else:
        unittest.main()
