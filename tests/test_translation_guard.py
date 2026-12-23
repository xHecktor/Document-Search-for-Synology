"""Enforce the Qt translation call form and track remaining literal UI text.

A second count (task 43 B7) tracks German literals outside UI calls: in the arguments of
``raise`` and in every string of the report and developer modules listed in GERMAN_MODULES.
"""

import ast
import io
import json
from pathlib import Path
import re
import sys
import tokenize
import unittest

from scripts.uebersetzung_zaehlung import ELEMENTE, Zaehler, aufrufname, kit_namen


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests/translation_guard_baseline.json"
GERMAN_BASELINE = ROOT / "tests/translation_guard_german_baseline.json"
QT_APPLICATIONS = {"QCoreApplication", "QGuiApplication", "QApplication"}
# Not part of the app: no translation, not counted.
EXCLUDED = {
    "document_search/ui/kit/gallery.py": "developer gallery of kit elements (python -m), not shipped or reachable in the app",
}

# German literals: an umlaut or ß, or one of these words (each listed in tests/testwoerter.txt).
UMLAUT = re.compile(r"[äöüÄÖÜß]")
GERMAN_WORDS = frozenset("""
    aber abgebrochen abbrechen abgeschaltet abgewiesen aktualisieren aktuelle alle als alten angemeldet
    anmeldung auf aus begrenzter belegte bei benutzer bereinigt bitte bleiben das dateien dateityp dem den
    der des die dieselbe dieser eine einem einen einer eines einrichten erneut erreicht fehlercode
    fehlgeschlagen fehlt freigaben fundstellen gefunden gegenprobe geliefert gesamtzahl gleichnamige grund
    gruppen herunterladen installieren ist kann kein keine keinen kombinierte konnte leere lesbar
    mit nach nachgewiesen neue neustart nicht noch nur oder ordnern paginierung pausiert seiten separater
    siehe signatur sind speichern statt suchen suchfilter technische treffer trotz umgebung und ungültig
    unbekannt unbekannte unbekannter unbekanntes verarbeiten viele von vom werden wiederholt wiederholte
    wird wortliste wurde wurden zuerst zum zur
""".split())
WORD = re.compile(r"[A-Za-zÄÖÜäöüß]+")
# Every string counts here, not only those in raise: report and developer modules.
GERMAN_MODULES = {
    "document_search/api_diagnostics/filter_validation.py",
    "document_search/api_diagnostics/reports.py",
    "document_search/api_diagnostics/runner.py",
    "document_search/errors.py",
    "document_search/ui/theme.py",
}
# The kit belongs to the lead (AGENTS.md); its German texts are reported in the PR of task 43 B7.
GERMAN_EXCLUDED = ("document_search/ui/kit/",)


def german(text):
    return bool(UMLAUT.search(text)) or any(word in GERMAN_WORDS for word in WORD.findall(text.lower()))


def german_literals(tree, everywhere=False):
    """Number of German string literals in raise arguments (or anywhere outside docstrings).

    An f-string counts once; docstrings never count.
    """
    docstrings = {
        id(node.body[0].value) for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
    }
    roots = [tree] if everywhere else [node.exc for node in ast.walk(tree) if isinstance(node, ast.Raise) and node.exc]
    seen, count = set(docstrings), 0
    for root in roots:
        for node in ast.walk(root):
            if id(node) in seen:
                continue
            if isinstance(node, ast.JoinedStr):
                parts = [part for part in node.values if isinstance(part, ast.Constant)]
                seen.update(id(part) for part in parts)
                count += german("".join(part.value for part in parts))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                seen.add(id(node))
                count += german(node.value)
    return count


_SEARCH_TEXT_ARGUMENTS = {
    "Diagnostic": (slice(1, 2), {"message", "text"}),
    "_fail": (slice(1, 2), {"message", "text"}),
    "Segment": (slice(1, 6), {"text", "meaning", "detail", "meaning_text", "detail_text"}),
}
_SCOPES = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
_SEARCH_GERMAN_WORDS = {"suchbegriff", "suche"}


def german_search_display_calls(tree):
    """Call sites with German display literals, including locally assigned messages."""

    def in_scope(node):
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, _SCOPES):
                yield child
                yield from in_scope(child)

    for scope in (node for node in ast.walk(tree) if isinstance(node, _SCOPES)):
        nodes = list(in_scope(scope))
        bindings = {}
        for node in nodes:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        bindings.setdefault(target.id, []).append(node.value)

        def contains_german(value, visited=frozenset()):
            if isinstance(value, ast.Name) and value.id not in visited:
                return any(contains_german(source, visited | {value.id})
                           for source in bindings.get(value.id, ()))
            return any(
                german(part.value) or _SEARCH_GERMAN_WORDS.intersection(WORD.findall(part.value.lower()))
                for part in ast.walk(value)
                if isinstance(part, ast.Constant) and isinstance(part.value, str)
            )

        for node in nodes:
            if not isinstance(node, ast.Call) or aufrufname(node) not in _SEARCH_TEXT_ARGUMENTS:
                continue
            positions, keywords = _SEARCH_TEXT_ARGUMENTS[aufrufname(node)]
            values = [*node.args[positions], *(arg.value for arg in node.keywords if arg.arg in keywords)]
            if any(contains_german(value) for value in values):
                yield node.lineno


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
    german_counts = {}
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
        if not relative.startswith(GERMAN_EXCLUDED):
            found = german_literals(tree, relative in GERMAN_MODULES)
            if found:
                german_counts[relative] = found
        invalid.extend(f"{relative}:{line}: {reason}" for line, reason in violations(source, tree))
    return counts, german_counts, invalid


def differences(baseline, counts):
    old = json.loads(baseline.read_text(encoding="utf-8"))
    return [f"{baseline.name}: {path}: {old.get(path, 0)} → {counts.get(path, 0)}"
            for path in sorted(counts.keys() | old.keys()) if counts.get(path) != old.get(path)]


class TranslationGuardTests(unittest.TestCase):
    def test_ui_literal_counts_match_exceptions_and_translation_calls_follow_the_rules(self):
        counts, german_counts, invalid = scan()
        found = invalid + differences(BASELINE, counts) + differences(GERMAN_BASELINE, german_counts)
        self.assertEqual(found, [], "\n".join(found))

    def test_german_words_are_catalogued_test_words(self):
        words = set((ROOT / "tests/testwoerter.txt").read_text(encoding="utf-8").split())
        self.assertEqual((GERMAN_WORDS | _SEARCH_GERMAN_WORDS) - words, set())

    def test_german_literals_in_raise_and_report_modules_are_counted(self):
        source = '''\
"""Modul für Prüfungen."""
raise ValueError("Datei fehlt")
raise ValueError(f"Pfad {path} ist ungültig")
raise ValueError("Invalid path")
raise ValueError(Texts.tr("Invalid path"))
status = "Nicht geprüft"
'''
        tree = ast.parse(source)
        self.assertEqual(german_literals(tree), 2)
        self.assertEqual(german_literals(tree, everywhere=True), 3)

    def test_no_german_search_display_call_sites(self):
        findings = []
        for path in sorted((ROOT / "document_search/search").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            findings.extend(f"{path.relative_to(ROOT)}:{line}" for line in german_search_display_calls(tree))
        self.assertEqual(findings, [])

    def test_search_display_guard_follows_locally_assigned_messages(self):
        source = """
words = ("Rechnung", "Kündigung")
def display(code, span):
    message = "A search phrase is empty"
    if code == "escape":
        message = f"Ein Zeichen fehlt bei {span}"
    _fail(code, message, span)
Segment("date", detail=lambda: Texts.tr("Date filter"))
Segment("warning", meaning="Langsame Suche am Wortanfang")
Diagnostic("escape", "Ein Zeichen fehlt", span)
"""
        self.assertEqual(sorted(german_search_display_calls(ast.parse(source))), [7, 9, 10])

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
    counts, german_counts, invalid = scan()
    pairs = ((BASELINE, counts), (GERMAN_BASELINE, german_counts))
    for baseline, current_counts in pairs:
        old = json.loads(baseline.read_text(encoding="utf-8")) if baseline.exists() else current_counts
        for path, current in current_counts.items():
            if current > old.get(path, 0):
                invalid.append(f"{baseline.name}: {path}: {old.get(path, 0)} → {current}")
    if invalid:
        raise SystemExit("\n".join(invalid))
    for baseline, current_counts in pairs:
        baseline.write_text(json.dumps(current_counts, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
                            encoding="utf-8")


if __name__ == "__main__":
    if "--update" in sys.argv:
        update_baseline()
    else:
        unittest.main()
