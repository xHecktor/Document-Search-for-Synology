"""Index of German texts in the app outside the translation calls (task 43).

Every string literal that holds a German word and is not an argument of ``tr`` must be listed in
``german_index.json``: keys of saved data, texts of earlier releases that are still read, word lists and log
entries. A new one is either a forgotten translation or belongs into the list
(``python -m tests.test_german_index`` writes it; check the diff).
"""

import ast
import json
from pathlib import Path
import unittest

from tests.test_translation_guard import WORD, german

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = ROOT / "tests/german_index.json"
# Written for developers or in German on purpose: test run, API diagnosis, gallery of the kit.
SKIPPED = ("testlauf", "api_diagnostics", "gallery")
MORE_WORDS = frozenset("""
    abfrage abfragen abgelaufen abgelehnt abgemeldet abgeschlossen abgleich ablage abnahme abrufe abschnitt
    abschnitte abweichen aktiviert aktualisiere aktuell analysierbar andere anderer anders anfordern anfrage
    anfragen angaben angeboten angefragt angehakt angenommen angezeigt anlage anmelden antwortet anwendung
    anzahl aufbau aufgabe aufgebaut aufgenommen aufnahme aufrufe ausgabe ausgeblendet ausgeschlossene
    ausgewaehlt automatisch automatischen automatisches baut bearbeitet befehl begrenzt begriff begriffe
    behauptung beim beispiel beispieldatei bekannt bekanntheit beleg belege bereich bereiche bereichen bereit
    bereits bereitstellung bericht bestanden bleibt blende braucht brennweite bzw dar daraus dargestellt
    darstellung datei datenstand datentraeger datum dauer dauerhaft derzeit dienen dienst dies diese diesen
    dieses dokument dokumente doppelpunkt durchsuchbar dynamische echten eigene eigenes ein eindeutig einfuegen
    eingebettete eingrenzen einordnung einrichtung einstellungen eintrag einzelheiten einzeln empfohlen ende
    endete entferne entfernen entfernt ereignisse erf erfassen erfolgreichen erforderlich ergebnis ergebnisliste
    ergebnisse ergebniszaehler erhalten erkannt erkennung erneut erreichbar erreichbarkeit ersatz erst erstellt
    erster erstes erstmals erwarteter erzeugt exakt externe falls familie farbe fehlen fehler fehlerhafte feld
    fenster fertig formular foto fotos freigabe fundstelle funktion geaendert gefilterte gekuerzt geladen
    geleert gelesen gelieferte gemessen gepackt geprueft gesendet gesetzt gespeichert gesperrt gestartet
    gestoppt gesucht getestet getippt getrennt getrennte getrenntes gewaehlt gibt gilt gleich gleichzeitig
    groesse gruppe haenger herkunft heruntergeladen heute hinweis hoechstens hoehe informationen inhalt inhalts
    installierbares isolierte jahr kachel kacheln kamera kennwort kennzeichnung kennzeichnungen knopf konnten
    konten konto kontoprofil kopiert korrekt laden lage lauf laufend laufwerk laufwerkstyp laufzeit
    lebenszeichen lebt leer leseberechtigung liefert lieferung liste lizenz lokal lokale lokalen lokales manuell
    mappe mehr melde meldung messung mindestbreiten mindestens miniatur miniaturen modell muss nachladen
    nachtrag netzwerk netzwerkfehler netzwerkzugriff neu neuen objekt oeffnen offen ohne ordner ordners
    originaldatei ort orte papierkorb passenden passt pfad pfadpruefung physischer platzhalter programm
    programme prozent pruefen pruefung quellcode quelle rangfolge rechtschreibung richtige richtung satz
    schaffen schreiben schreibrecht schreibweise schreibweisen schritt schritte schutz seite sekunden selbsttest
    sicher sicherheit sichtbar sichtbare sitzung skalieren sortieren spalte spalten spaltenkopf speicher
    speichergrenze speicherort speicherplatz speicherstatus sprache sprachen sprachmodell sprachneustart stand
    standbild startbild startzeiten stehen suche suchfeld suchhinweis suchlast suchleiste suchsatz suchstart
    suchstatus suchwort teilblock teildatei teile textmenge thema themen trefferfilter treffergrenze
    treffergrund trefferkopf trennlinien uebernehmen uebertragungen unbestimmt unerwarteter ungeeignet unlesbar
    unserer unter unterlagen verarbeitet verbindung verbindungsfehler verbraucht verbunden verfolgen verfuegbar
    verifiziert vermutet vermutlich versuchen verwendet vor voraussetzung vorbereitung vorhanden vorlaeufig
    vorschau vorschlaege vorschlag vorschlagssuche warnung wartet wartezeit wechselt weitere wer wert widerlegt
    wiederanmeldung wirkung woche woerterbuch woerterbuecher wort wortlisten wortteile zaehlung zeichnen zeigt
    zeile zeit zeitlimit ziel zielkacheln zoomstufe zugeordnet zugriff zuletzt zuordnen zuordnung zusammen
    zustand zwei zwischen zwischenspeicher
""".split())


def is_german(text):
    return german(text) or any(word in MORE_WORDS for word in WORD.findall(text.lower()))


def literals(source):
    """German string literals outside ``tr`` calls and docstrings."""
    tree = ast.parse(source)
    skipped = set()
    for node in ast.walk(tree):
        if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body
                and isinstance(node.body[0], ast.Expr)):
            skipped.add(id(node.body[0].value))
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "tr":
            skipped.update(id(part) for argument in node.args for part in ast.walk(argument))
    return sorted({node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                   and isinstance(node.value, str) and id(node) not in skipped and is_german(node.value)})


def index():
    result = {}
    for path in sorted((ROOT / "document_search").rglob("*.py")):
        relative = path.relative_to(ROOT).as_posix()
        if not any(part in relative for part in SKIPPED):
            if found := literals(path.read_text(encoding="utf-8")):
                result[relative] = found
    return result


class GermanIndexTests(unittest.TestCase):
    def test_every_german_text_outside_tr_is_listed(self):
        allowed = json.loads(ALLOWED.read_text(encoding="utf-8"))
        found = index()
        new = {name: extra for name in found if (extra := sorted(set(found[name]) - set(allowed.get(name, ()))))}
        gone = {name: extra for name in allowed if (extra := sorted(set(allowed[name]) - set(found.get(name, ()))))}
        self.assertEqual((new, gone), ({}, {}))

    def test_literals_skip_translation_calls_and_docstrings(self):
        source = '\n'.join(('"""Datei"""', 'Texts.tr("File")', 'caption = "Ordner" + Texts.tr("Datei")'))
        self.assertEqual(literals(source), ["Ordner"])


if __name__ == "__main__":
    ALLOWED.write_text(json.dumps(index(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
