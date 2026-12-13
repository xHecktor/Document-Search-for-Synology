"""Zählung für die Mehrsprachigkeit (Auftrag 43): Texte der Oberfläche im Code, nur Zahlen.

Aufruf: python scripts/uebersetzung_zaehlung.py [Repo]
Liest nur Quelltext, keine NAS, keine Einstellungen. Ausgabe je Ordner:
- Texte: Zeichenketten mit Buchstaben als Argument eines Aufrufs der Oberfläche
  (Qt-Setter, Qt-Elemente, Bausteine des Baukastens) oder eines Schlüsselworts wie text=, tooltip=
- f-Strings und .format(): werden zu Platzhaltern %1, %2
- Verkettung mit +: muss zu ganzen Sätzen mit Platzhaltern werden
- Mehrzahl: Texte mit „(en)“, „(n)“, „(s)“ oder bedingter Ausdruck mit Zahl im Text
- Satzzeichen angehängt: Verkettung, deren Teil nur aus Satzzeichen besteht
- Deutsch wirkend: alle übrigen Zeichenketten mit Umlaut oder ß außerhalb von Docstrings
- Docstrings und Kommentare mit Umlaut oder ß (für englische Kommentare)
Tests: Module, die Zeichenketten mit Umlaut oder ß vergleichen.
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
ELEMENTE = {
    "QLabel", "QPushButton", "QCheckBox", "QRadioButton", "QGroupBox", "QAction", "QMenu",
    "QToolButton", "QMessageBox", "QListWidgetItem", "QTreeWidgetItem", "QTableWidgetItem",
    "QStandardItem", "QDialogButtonBox",
}
SCHLUESSEL = {"text", "tooltip", "tool_tip", "title", "note", "warning", "placeholder", "label",
              "hint", "caption", "message", "status", "badge", "empty_text", "header"}
DEUTSCH = re.compile(r"[äöüÄÖÜß]")
BUCHSTABE = re.compile(r"[A-Za-zÄÖÜäöüß]{2}")
MEHRZAHL = re.compile(r"\((en|n|s|e|er)\)")
SATZZEICHEN = re.compile(r"^[\s:;,.!?…–()\[\]«»„“\"'/]+$")


def kit_namen(repo):
    namen = set()
    for datei in (repo / "document_search" / "ui" / "kit").glob("*.py"):
        try:
            baum = ast.parse(datei.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        namen.update(k.name for k in baum.body if isinstance(k, ast.ClassDef) and not k.name.startswith("_"))
    return namen


def aufrufname(knoten):
    f = knoten.func
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return ""


FARBE = re.compile(r"#[0-9a-fA-F]{3,8}")
# Erstes Argument ist ein Symbolname, kein Text (Auftrag 43 B1).
SYMBOL_ZUERST = {"IconButton"}


def ist_text(wert):
    return isinstance(wert, str) and BUCHSTABE.search(wert) is not None and not FARBE.fullmatch(wert)


def docstring_knoten(baum):
    ids = set()
    for k in ast.walk(baum):
        if isinstance(k, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if k.body and isinstance(k.body[0], ast.Expr) and isinstance(k.body[0].value, ast.Constant):
                ids.add(id(k.body[0].value))
    return ids


class Zaehler(ast.NodeVisitor):
    def __init__(self, oberflaeche):
        self.oberflaeche = oberflaeche
        self.z = Counter()
        self.gesehen = set()

    def argument(self, wert):
        if isinstance(wert, ast.Constant) and ist_text(wert.value):
            self.z["texte"] += 1
            if MEHRZAHL.search(wert.value):
                self.z["mehrzahl"] += 1
            self.gesehen.add(id(wert))
        elif isinstance(wert, ast.JoinedStr):
            self.z["texte"] += 1
            self.z["fstring"] += 1
            for teil in wert.values:
                if isinstance(teil, ast.Constant):
                    self.gesehen.add(id(teil))
                    if isinstance(teil.value, str) and MEHRZAHL.search(teil.value):
                        self.z["mehrzahl"] += 1
        elif isinstance(wert, ast.BinOp) and isinstance(wert.op, ast.Add):
            teile = []
            stapel = [wert]
            while stapel:
                k = stapel.pop()
                if isinstance(k, ast.BinOp) and isinstance(k.op, ast.Add):
                    stapel += [k.left, k.right]
                else:
                    teile.append(k)
            texte = [t for t in teile if isinstance(t, ast.Constant) and isinstance(t.value, str)]
            if texte or any(isinstance(t, ast.JoinedStr) for t in teile):
                self.z["texte"] += 1
                self.z["verkettung"] += 1
                if any(SATZZEICHEN.match(t.value) for t in texte):
                    self.z["satzzeichen"] += 1
                for t in texte:
                    self.gesehen.add(id(t))
        elif isinstance(wert, ast.Call) and aufrufname(wert) == "format" and isinstance(
                getattr(wert.func, "value", None), ast.Constant):
            self.z["texte"] += 1
            self.z["format"] += 1
            self.gesehen.add(id(wert.func.value))
        elif isinstance(wert, ast.IfExp):
            for zweig in (wert.body, wert.orelse):
                if isinstance(zweig, (ast.Constant, ast.JoinedStr)):
                    self.z["bedingt"] += 1
            self.argument(wert.body)
            self.argument(wert.orelse)
        elif isinstance(wert, (ast.List, ast.Tuple)):
            for e in wert.elts:
                self.argument(e)

    def visit_Call(self, knoten):
        name = aufrufname(knoten)
        if name in SETTER or name in self.oberflaeche:
            for a in knoten.args[1:] if name in SYMBOL_ZUERST else knoten.args:
                self.argument(a)
        for k in knoten.keywords:
            if k.arg in SCHLUESSEL:
                self.argument(k.value)
        self.generic_visit(knoten)


def kommentare(quelltext):
    n = 0
    try:
        for tok in tokenize.generate_tokens(io.StringIO(quelltext).readline):
            if tok.type == tokenize.COMMENT and DEUTSCH.search(tok.string):
                n += 1
    except (tokenize.TokenError, IndentationError):
        pass
    return n


def ordner(repo, datei):
    teile = datei.relative_to(repo).parts
    if datei.name.startswith("testlauf"):
        return "document_search/testlauf*"
    if teile[0] == "document_search" and len(teile) > 2:
        return "/".join(teile[:3]) if teile[1] == "ui" and len(teile) > 3 else "/".join(teile[:2])
    return teile[0]


def main():
    repo = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
    oberflaeche = ELEMENTE | kit_namen(repo)
    je = defaultdict(Counter)
    for datei in sorted((repo / "document_search").rglob("*.py")) + [repo / "main.py"]:
        if not datei.exists():
            continue
        quelltext = datei.read_text(encoding="utf-8")
        baum = ast.parse(quelltext)
        z = Zaehler(oberflaeche)
        z.visit(baum)
        docs = docstring_knoten(baum)
        for k in ast.walk(baum):
            if isinstance(k, ast.Constant) and isinstance(k.value, str) and DEUTSCH.search(k.value):
                if id(k) in docs:
                    z.z["docstring_de"] += 1
                elif id(k) not in z.gesehen:
                    z.z["sonst_de"] += 1
        z.z["kommentar_de"] = kommentare(quelltext)
        z.z["dateien"] = 1
        z.z["dateien_mit_text"] = 1 if z.z["texte"] else 0
        je[ordner(repo, datei)].update(z.z)
    qml = sum(len(re.findall(r"qsTr\(", p.read_text(encoding="utf-8")))
              for p in (repo / "document_search").rglob("*.qml"))
    qml_dateien = len(list((repo / "document_search").rglob("*.qml")))

    spalten = ("dateien", "dateien_mit_text", "texte", "fstring", "format", "verkettung", "satzzeichen",
               "mehrzahl", "bedingt", "sonst_de", "docstring_de", "kommentar_de")
    print("ordner;" + ";".join(spalten))
    summe = Counter()
    for name in sorted(je, key=lambda n: -je[n]["texte"]):
        summe.update(je[name])
        print(name + ";" + ";".join(str(je[name][s]) for s in spalten))
    print("summe;" + ";".join(str(summe[s]) for s in spalten))
    print(f"qml;dateien={qml_dateien};qsTr={qml}")

    tests = list((repo / "tests").rglob("test_*.py"))
    mit = 0
    for t in tests:
        quelltext = t.read_text(encoding="utf-8")
        try:
            baum = ast.parse(quelltext)
        except SyntaxError:
            continue
        for k in ast.walk(baum):
            if isinstance(k, ast.Call) and aufrufname(k).startswith("assert"):
                if any(isinstance(c, ast.Constant) and isinstance(c.value, str) and DEUTSCH.search(c.value)
                       for a in k.args for c in ast.walk(a)):
                    mit += 1
                    break
    print(f"tests;module={len(tests)};vergleichen_deutsche_texte={mit}")


if __name__ == "__main__":
    main()
