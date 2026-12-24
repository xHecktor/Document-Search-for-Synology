"""Count German text for developers: comments, docstrings and Markdown, per file.

``python scripts/german_text_index.py [path ...]`` prints a table; with ``--lines`` every German line with its
number. Translate until a file no longer appears. ``--write`` stores the counts in
``tests/german_comments.json``; ``tests/test_german_comments.py`` fails when a file gets more German lines.

A line counts as German when it holds an umlaut or a word of ``WORDS``. An English line that quotes a German
text of the interface counts too; such lines may stay. String literals are not counted here, they belong to
``tests/test_translation_guard.py`` and ``tests/test_german_index.py``.
"""

import argparse
import ast
import io
import json
from pathlib import Path
import re
import subprocess
import tokenize

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests" / "german_comments.json"
# German on purpose: the German manual, release notes in both languages, history, invented data.
SKIPPED = ("docs/handbuch/", "docs/release-", "README.de.md", "CHANGELOG.md", "changes/", "tests/fixtures/",
           "licenses/", "scripts/german_text_index.py")
WORDS = frozenset("""
    aber abgelehnt alle allen alles als am andere anderen anders auch auf aus bei beim bereits bis bleibt
    bleiben braucht dabei damit danach dann das dass dem den der des die dies diese diesem diesen dieser
    dieses doch dort durch eigene eigenen ein eine einem einen einer eines einmal erst erste ersten fehlt
    fertig ganze gibt gilt hat hier hinter ihr im immer ist jede jeden jeder jedes jetzt kann kein keine
    keinen keiner kommt laut leer mehr mit muss nach nicht nichts noch nur ob oben oder ohne schon sein
    seine seit sich sind sonst statt steht stehen teil teile testlauf treffer und unten unter vom von vor
    vorher war weil weiter wenn wer werden wie wieder wird wo wurde zeile zeilen zu zum zur zwei zwischen
    auftrag runde punkt schritt schritte datei dateien ordner suche fenster fehler wert werte spalte seite
    seiten knopf breite abnahme abrechnung abweichungen aktion anfrage anfragen anmelden antwortbegrenzung
    anwenden anzeige arbeitsspeicher aufruf ausgabe auswahl befund befunde begrenzter begriff beispiel
    bekannt bereiche bericht bestanden bild bilder darstellung dateiname dateityp dateitypen daten dauer
    dazu dienst echte eingang einrichten einzeln ende endung entwurf erfunden ergebnis ergibt erreichbare
    erreicht ersetzen erwartet erweitern erweitert erweiterung fehlerbereiche formulare gegebenenfalls gegen
    gekapselter gemeinsame gemeinsamer genau gestern gleich gleicher gruppenzeilen haben haken importe
    installationskonfiguration installierte interaktiver kennzeichnungen konto ladeschritt lastexitcode
    laufen liegt ligatur lokal lokale mehrere meldung methode modell nacharbeit nehmen neue nie notwendig
    nutzt operatoren optionaler pfadzuordnungen platz prozesse pseudoklammern rechnung regel regeln samt
    schreibweisen sekunden setzt sichtung siehe sitzung sollwert sonderzeichen sperre standardwert
    stattdessen suchen suchleiste suchstart testpaket teuerster texte tippen umgebung verantwortung
    verbindung verbunden vergleich verlangt verwenden vorhandener vorlagen wiederholte wiederholung
    wortformen zeichen zeichenketten zeichnen ziel zielwort zugeordnet zusammen zustand zutrifft
""".split())
WORD = re.compile(r"[^\W\d_]+")
UMLAUT = re.compile("[\u00e4\u00f6\u00fc\u00c4\u00d6\u00dc\u00df]")


def german(text):
    return bool(UMLAUT.search(text)) or any(word in WORDS for word in WORD.findall(text.lower()))


def python_lines(source):
    """(line number, text) of every comment and every line of a docstring."""
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            yield token.start[0], token.string
    for node in ast.walk(ast.parse(source)):
        if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and ast.get_docstring(node, clean=False)):
            text = node.body[0].value
            for offset, line in enumerate(text.value.splitlines()):
                yield text.lineno + offset, line


def german_lines(path, source):
    lines = python_lines(source) if path.endswith((".py", ".pyw")) else enumerate(source.splitlines(), 1)
    return sorted((number, text.strip()) for number, text in lines if german(text))


def tracked(root=ROOT):
    names = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode("utf-8").split("\0")
    return [name for name in names if name.endswith((".py", ".pyw", ".md")) and not name.startswith(SKIPPED)
            and (root / name).is_file()]


def index(root=ROOT, paths=()):
    chosen = [name for name in tracked(root) if not paths or name.startswith(tuple(paths))]
    found = {name: german_lines(name, (root / name).read_text(encoding="utf-8-sig")) for name in chosen}
    return {name: lines for name, lines in found.items() if lines}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="*", help="files or folders, relative to the repository")
    parser.add_argument("--lines", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.write:
        counts = {name: len(lines) for name, lines in sorted(index().items())}
        BASELINE.write_text(json.dumps(counts, indent=1) + "\n", encoding="utf-8")
        print(f"{len(counts)} files, {sum(counts.values())} lines")
        return
    found = index(paths=[path.replace("\\", "/") for path in args.paths])
    for name, lines in sorted(found.items(), key=lambda item: -len(item[1])):
        print(f"{len(lines):6} {name}")
        if args.lines:
            for number, text in lines:
                print(f"       {number}: {text}")
    print(f"{sum(map(len, found.values())):6} lines in {len(found)} files")


if __name__ == "__main__":
    main()
