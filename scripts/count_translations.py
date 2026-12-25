"""Count for the translation: texts of the interface in the code, numbers only.

Usage: python scripts/count_translations.py [repo]
Reads only source code, no NAS, no settings. Output per folder:
- texts: strings with letters as an argument of an interface call
  (Qt setters, Qt widgets, components of the kit) or of a keyword such as text=, tooltip=
- f-strings and .format(): become placeholders %1, %2
- concatenation with +: must become whole sentences with placeholders
- plural: texts with "(en)", "(n)", "(s)" or a conditional expression with a number in the text
- appended punctuation: concatenation with a part that is only punctuation
- looks German: all other strings with an umlaut or ß outside docstrings
- docstrings and comments with an umlaut or ß (for English comments)
Tests: modules that compare strings with an umlaut or ß.
"""

import ast
import io
import re
import sys
import tokenize
from collections import Counter, defaultdict
from pathlib import Path

SETTER = {
    "setText", "setToolTip", "setWindowTitle", "setPlaceholderText", "setStatusTip", "setTitle",
    "setHeaderData", "showMessage", "addItem", "addItems", "setItemText", "setTabText", "addTab",
    "insertItem", "addAction", "addMenu", "setWhatsThis", "setAccessibleName", "setLabelText",
    "setInformativeText", "setDetailedText", "setPrefix", "setSuffix", "setSpecialValueText",
    "set_badge", "set_note", "set_warning", "set_text", "set_footer", "set_title", "set_hint",
    "information", "warning", "critical", "question", "about", "getText", "getItem",
}
ELEMENTS = {
    "QLabel", "QPushButton", "QCheckBox", "QRadioButton", "QGroupBox", "QAction", "QMenu",
    "QToolButton", "QMessageBox", "QListWidgetItem", "QTreeWidgetItem", "QTableWidgetItem",
    "QStandardItem", "QDialogButtonBox",
}
KEYS = {"text", "tooltip", "tool_tip", "title", "note", "warning", "placeholder", "label",
              "hint", "caption", "message", "status", "badge", "empty_text", "header"}
GERMAN = re.compile(r"[äöüÄÖÜß]")
LETTER = re.compile(r"[A-Za-zÄÖÜäöüß]{2}")
PLURAL = re.compile(r"\((en|n|s|e|er)\)")
PUNCTUATION = re.compile(r"^[\s:;,.!?…–()\[\]«»„“\"'/]+$")


def kit_names(repo):
    names = set()
    for path in (repo / "document_search" / "ui" / "kit").glob("*.py"):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        names.update(k.name for k in tree.body if isinstance(k, ast.ClassDef) and not k.name.startswith("_"))
    return names


def call_name(node):
    f = node.func
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return ""


COLOR = re.compile(r"#[0-9a-fA-F]{3,8}")
# The first argument is the name of a symbol, not a text.
SYMBOL_FIRST = {"IconButton"}


def is_text(value):
    return isinstance(value, str) and LETTER.search(value) is not None and not COLOR.fullmatch(value)


def docstring_nodes(tree):
    ids = set()
    for k in ast.walk(tree):
        if isinstance(k, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if k.body and isinstance(k.body[0], ast.Expr) and isinstance(k.body[0].value, ast.Constant):
                ids.add(id(k.body[0].value))
    return ids


class Counts(ast.NodeVisitor):
    def __init__(self, interface):
        self.interface = interface
        self.z = Counter()
        self.seen = set()

    def argument(self, value):
        if isinstance(value, ast.Constant) and is_text(value.value):
            self.z["texts"] += 1
            if PLURAL.search(value.value):
                self.z["plural"] += 1
            self.seen.add(id(value))
        elif isinstance(value, ast.JoinedStr):
            self.z["texts"] += 1
            self.z["fstring"] += 1
            for part in value.values:
                if isinstance(part, ast.Constant):
                    self.seen.add(id(part))
                    if isinstance(part.value, str) and PLURAL.search(part.value):
                        self.z["plural"] += 1
        elif isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
            parts = []
            stack = [value]
            while stack:
                k = stack.pop()
                if isinstance(k, ast.BinOp) and isinstance(k.op, ast.Add):
                    stack += [k.left, k.right]
                else:
                    parts.append(k)
            texts = [t for t in parts if isinstance(t, ast.Constant) and isinstance(t.value, str)]
            if texts or any(isinstance(t, ast.JoinedStr) for t in parts):
                self.z["texts"] += 1
                self.z["concatenation"] += 1
                if any(PUNCTUATION.match(t.value) for t in texts):
                    self.z["punctuation"] += 1
                for t in texts:
                    self.seen.add(id(t))
        elif isinstance(value, ast.Call) and call_name(value) == "format" and isinstance(
                getattr(value.func, "value", None), ast.Constant):
            self.z["texts"] += 1
            self.z["format"] += 1
            self.seen.add(id(value.func.value))
        elif isinstance(value, ast.IfExp):
            for branch in (value.body, value.orelse):
                if isinstance(branch, (ast.Constant, ast.JoinedStr)):
                    self.z["conditional"] += 1
            self.argument(value.body)
            self.argument(value.orelse)
        elif isinstance(value, (ast.List, ast.Tuple)):
            for e in value.elts:
                self.argument(e)

    def visit_Call(self, node):
        name = call_name(node)
        if name in SETTER or name in self.interface:
            for a in node.args[1:] if name in SYMBOL_FIRST else node.args:
                self.argument(a)
        for k in node.keywords:
            if k.arg in KEYS:
                self.argument(k.value)
        self.generic_visit(node)


def comments(source):
    n = 0
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT and GERMAN.search(tok.string):
                n += 1
    except (tokenize.TokenError, IndentationError):
        pass
    return n


def folder(repo, path):
    parts = path.relative_to(repo).parts
    if path.name.startswith("test_run"):
        return "document_search/test_run*"
    if parts[0] == "document_search" and len(parts) > 2:
        return "/".join(parts[:3]) if parts[1] == "ui" and len(parts) > 3 else "/".join(parts[:2])
    return parts[0]


def main():
    repo = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
    interface = ELEMENTS | kit_names(repo)
    per_folder = defaultdict(Counter)
    for path in sorted((repo / "document_search").rglob("*.py")) + [repo / "main.py"]:
        if not path.exists():
            continue
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        z = Counts(interface)
        z.visit(tree)
        docs = docstring_nodes(tree)
        for k in ast.walk(tree):
            if isinstance(k, ast.Constant) and isinstance(k.value, str) and GERMAN.search(k.value):
                if id(k) in docs:
                    z.z["docstring_german"] += 1
                elif id(k) not in z.seen:
                    z.z["other_german"] += 1
        z.z["comment_german"] = comments(source)
        z.z["files"] = 1
        z.z["files_with_text"] = 1 if z.z["texts"] else 0
        per_folder[folder(repo, path)].update(z.z)
    qml = sum(len(re.findall(r"qsTr\(", p.read_text(encoding="utf-8")))
              for p in (repo / "document_search").rglob("*.qml"))
    qml_files = len(list((repo / "document_search").rglob("*.qml")))

    columns = ("files", "files_with_text", "texts", "fstring", "format", "concatenation", "punctuation",
               "plural", "conditional", "other_german", "docstring_german", "comment_german")
    print("folder;" + ";".join(columns))
    total = Counter()
    for name in sorted(per_folder, key=lambda n: -per_folder[n]["texts"]):
        total.update(per_folder[name])
        print(name + ";" + ";".join(str(per_folder[name][s]) for s in columns))
    print("total;" + ";".join(str(total[s]) for s in columns))
    print(f"qml;files={qml_files};qsTr={qml}")

    tests = list((repo / "tests").rglob("test_*.py"))
    comparing = 0
    for t in tests:
        source = t.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        for k in ast.walk(tree):
            if isinstance(k, ast.Call) and call_name(k).startswith("assert"):
                if any(isinstance(c, ast.Constant) and isinstance(c.value, str) and GERMAN.search(c.value)
                       for a in k.args for c in ast.walk(a)):
                    comparing += 1
                    break
    print(f"tests;module={len(tests)};compare_german_texts={comparing}")


if __name__ == "__main__":
    main()
