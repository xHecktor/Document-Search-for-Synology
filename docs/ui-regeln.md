# UI-Regeln (verbindlich für jeden Agenten und jeden Chat)

Gilt für alle Änderungen an Fenstern der App, unabhängig davon, wer sie
schreibt (Codex, Claude, andere). Ziel: ein einheitliches Erscheinungsbild,
auch wenn die Arbeit in neuen Chats oder mit anderen Werkzeugen weitergeht.

## Zuständigkeit

- `document_search/ui/kit/` (Baukasten) gehört Claude. Andere Agenten
  ändern ihn nur mit ausdrücklichem Auftrag.
- Alle übrigen Fenster bauen ausschließlich aus dem Baukasten. Fehlt ein
  Baustein, wird er im PR unter „Fehlende Bausteine“ beschrieben und mit dem
  nächstliegenden vorhandenen gearbeitet; kein eigener Nachbau.

## Technische Sperren (laufen in jedem Testlauf)

`tests/test_ui_kit_guard.py` verbietet außerhalb des Baukastens:
Hex-Farben, `setStyleSheet`, Textsymbole als Bedienelemente, Tabellen und
Bäume ohne Voreinstellung, native Datums-/Dezimalfelder, Fenster ohne
Baukasten, Zellwidgets für Anzeigen und Aktionen, direkt erzeugte oder
abgeleitete Qt-Bedienelemente (Regel `widget`, ab 14.11.2026: Knöpfe,
Eingaben, Auswahllisten, Fortschritt, Reiter, Listen, Textflächen,
Bildlaufflächen, `QGroupBox`, `QMessageBox`; Zuordnung zum Baustein in
`kit/README.md`). Die Liste erlaubter Altstellen
(`tests/ui_kit_guard_baseline.json`) darf nie wachsen.

**Umstellen beim Vorbeigehen (ab 14.11.2026):** Wer eine Datei für einen
Auftrag ändert, stellt ihre Bedienelemente im selben Auftrag auf den
Baukasten um und senkt die Liste (`python -m tests.test_ui_kit_guard
--update`). Aliasimporte (`from .kit import CheckBox as QCheckBox`) werden
dabei aufgelöst. Ausnahme nur mit Begründung im PR (Datei wird im selben
Auftrag gelöscht oder ein Baustein fehlt; dann „Fehlende Bausteine“).

## Baukasten erweitern

1. Nur Tokens aus `kit/tokens.py` verwenden (Farben hell und dunkel, Maße).
2. Jeder neue Baustein: Docstring, Eintrag in `kit/README.md` (Tabelle
   „Bausteine“), Test in `tests/test_ui_kit.py`, Darstellung in
   `kit/gallery.py`; Galeriebilder unter `docs/screenshots/kit/` neu erzeugen.
3. Bestehende Schnittstellen bleiben rückwärtskompatibel (neue Parameter mit
   Standardwert).
4. Eintrag in `kit/README.md`, Abschnitt „Änderungen“, mit Datum.

## Texte und Übersetzung

- Englisch ist die Quellsprache im Code. Die deutsche Übersetzung steht in `translations/de.ts`.
- Jedes umgestellte Modul hat eine leere `QObject`-Klasse für den Bereich, etwa
  `class AboutTexts(QObject): pass`. Aufrufe verwenden `AboutTexts.tr("English text")`.
  Mehrdeutige Wörter erhalten einen zweiten Parameter wie `AboutTexts.tr("Open", "verb")`.
- Für Mehrzahl steht `%n` im Quelltext und die Anzahl im dritten Positionsargument,
  etwa `AboutTexts.tr("%n file(s)", "", n)`. Qt wählt die Form passend zur Anzahl.
  Jeder Quelltext mit Anzahl steht mit Einzahl und Mehrzahl in `translations/de.ts` und
  `translations/en.ts`; der englische Katalog enthält nur diese Texte. Kann die Anzahl
  1.000 erreichen, steht `%Ln` statt `%n` (Zahl im Format der Windows-Region).
  Eine feste Mehrzahl hinter `%1` ist nur mit Grund in `tests/test_mehrzahl.py` erlaubt.
- Quelltexte sind einzelne Stringliterale. F-Strings, Verkettungen, Schlüsselwortargumente
  wie `n=` und eigene Hilfsfunktionen mit eigenem Übersetzungskontext sind verboten.
  `%1`, `%2` und weitere Platzhalter werden erst nach dem Übersetzen ersetzt.
- Hinweise für Übersetzende stehen mit `#:` in der Zeile davor. Schlüssel in `#~` haben keinen Doppelpunkt.
- Für Datums- und Zahlformate gilt `QLocale.system()`. Die Sprache der Oberfläche
  und die Sprachen der Dokumente werden unabhängig davon gewählt.
  Datumsfelder kommen aus `ui/date_input.py` (Reihenfolge und Trennzeichen der Region,
  Platzhalterbuchstaben der Oberflächensprache, ISO-Datum immer angenommen).
  Datumswerte, Uhrzeiten, Zahlen und Größen werden für die Anzeige ausschließlich
  über `document_search/formatting.py` formatiert. Gespeicherte Werte, Protokolle,
  Exporte, Suchanfragen und Sortierschlüssel behalten ihre Datenformate.
- `tests/test_translation_guard.py` prüft die Aufrufform und erfasst unübersetzte
  Literale in UI-Aufrufen. Nach dem Umstellen eines Bereichs senkt
  `python -m tests.test_translation_guard --update` die zugehörigen Zahlen.
  Eine zweite Zählung (`tests/translation_guard_german_baseline.json`) erfasst deutsche Literale
  in Argumenten von `raise` und in allen Zeichenketten der Berichtsmodule (`GERMAN_MODULES`).
- Fehlertexte, die Nutzer sehen, werden erst beim Anzeigen übersetzt:
  `ConfigurationError(lambda: XTexts.tr("English text."))`, mit Platzhaltern
  `ConfigurationError(deferred(lambda: XTexts.tr("Setting %1 …"), key))` aus `errors.py`;
  die Werte werden beim Auslösen festgehalten, `#:` davor benennt jeden Platzhalter.
  Interne Ausnahmen und Entwicklerwerkzeuge schreiben nur Englisch.
  `tests/test_i18n.py` prüft den deutschen Katalog gegen die Qt-Extraktion.

## Vorlagen

Abgenommene Entwürfe stellt der Maintainer bereit, als Baukasten-Demo oder Testlauf-Plan. Ein Fenster
mit Vorlage wird genau so gebaut; Abnahme über Bildpaare mit der Zeile
„keine Abweichung“ oder der Liste der Abweichungen.

## Aufklappende Formulare

Formulare, die unter einer Option einer `RadioGroup` aufklappen, verwenden
`Form(..., dividers=False)`. Knöpfe, die zu einem Feld gehören, stehen als
Aktion in derselben Zeile (`form.add_row(bezeichnung, feld, aktion)`).

## Prüfbarkeit über den Testlauf (ab 12.11.2026)

Ziel: Claude prüft jede Version selbst auf Windows über
`start.cmd --testlauf` (siehe `docs/testlauf.md`); der Anwender startet nur den Plan
und bestätigt die Frage am Bildschirm.

1. Jede neue oder geänderte Funktion mit Oberfläche ist im **selben Auftrag**
   über den Testlauf erreichbar und messbar. Fehlt eine Aktion, wird sie
   ergänzt: `testlauf_steps.py`, Planprüfung in `testlauf_validation.py`,
   Doku in `docs/testlauf.md`, Test wie die bestehenden.
2. Messwerte decken ab, woran ein Fehler sichtbar würde: Zustand und Texte,
   Geometrie (Überlappung, Abschneiden, Bildlauf), Dauer, Bild. Ausnahmen
   und Fehlermeldungen landen im Bericht, nicht nur im `diagnostics.log`.
3. Ausgenommen sind Wirkungen außerhalb der App (Windows-Verbindungen
   anlegen oder trennen, Änderungen auf der NAS, externe Programme). Dort
   genügen Aufzeichnung im Testlauf und ein Diagnose-Ereignis mit Code und
   Dauer; der Auftrag führt sie unter „Handprüfung“.
4. Die Bestätigung am Bildschirm bleibt; kein Plan und keine Aktion
   beantwortet sie. Testlauf-Aktionen bleiben lesend.
5. Jeder Auftrag nennt je Teil die Testlauf-Aktion, an der die Wirkung
   geprüft wird; der PR nennt die Planschritte. Claude pflegt die Pläne unter
   `scripts/claude/pruefplaene/` und wertet die Berichte aus
   (`docs/pruefung/<version>.md`).
6. Echter Weg (ab 30.11.2026, Testlauf 0440m): Liegt ein Fehler am Weg
   durch die Oberfläche (welches Fenster mit welchem Konto, welche Reihenfolge
   von Tippen, Enter und Suchen, Klick auf ein Kästchen), geht der Schritt
   genau diesen Weg: Knöpfe, Tastendrücke und Klicks wie ein Anwender, nicht der
   direkte Aufruf der Funktion. Wo das nur mit echten Daten des Anwenders geht, gehört
   der Schritt in Plan 0460 (nur lesend, Bild des betroffenen Fensters).
7. Gleiche Fehler gleich beheben: Wer eine Ursache behebt, sucht alle Stellen
   derselben Art (z. B. jedes Fenster, das einen Dienst oder ein Konto
   übernimmt) und nennt sie im PR, auch die unveränderten mit Begründung.

## Prüfaufwand für Codex (ab 13.11.2026)

Ziel: weniger Tokens bei Codex ohne Qualitätsverlust. Die Oberfläche prüft
Claude über den Testlauf auf echtem Windows; Codex sichert die Logik.

1. **Keine Bildpaare,** wenn die Wirkung über einen Testlauf-Schritt prüfbar
   ist. Codex ergänzt stattdessen den passenden Plan unter
   `scripts/claude/pruefplaene/` (Schritt mit `pruefe` oder `screenshot`)
   und nennt ihn im PR. Bildpaare nur für Fenster, die noch kein Plan
   erreicht.
2. **Gezielte Tests während der Arbeit:** nur die betroffenen Module
   (`python scripts/run_test_modules.py test_x.py test_ui_kit*`; Dateiname,
   Pfad oder Muster; unbekannte Namen sind ein Fehler).
3. **Volllauf ist Pflicht** vor dem Commit, der den Auftrag abschließt, mit
   `python scripts/run_test_modules.py --jobs auto` (Kerne, höchstens 4;
   Module aus `tests/seriell.txt` laufen danach einzeln). Ohne
   CI auf GitHub ist er die einzige vollständige Absicherung der Logik.
   `--slowest 15` nennt die langsamsten Module.
4. **Leise Ausgabe:** Erfolgreiche Module erscheinen als eine Zeile;
   Fehlschläge mit voller Ausgabe.
5. **Keine langen Protokolle oder Berichte in den Kontext.** Claude liefert
   die relevanten Auszüge im Auftrag. Rohprotokolle von Testläufen (`.txt`,
   `.log`) kommen nicht ins Repo (`.gitignore`); unter `docs/test-results/`
   nur eine Zusammenfassung (Module, Dauer, Fehlschläge mit Ausgabe) und
   JSON-Messwerte. Grund: Repoweite Suchen liefern sonst hunderte Treffer
   aus Protokollen.
6. **Nachbesserung statt Selbstprüfung:** Findet der Testlauf eine
   Abweichung, folgt ein kurzer Nachtrag zum Auftrag. Der Anteil des Anwenders bleibt ein
   Testlauf je Version: Plan starten, Frage am Bildschirm bestätigen.
7. **Schleifenschutz:** Claude führt jeden Befund im Befundbuch
   (bei der Leitung). Nach mehr als zwei
   erfolglosen Nachbesserungen, zweimaliger Wiederkehr oder drei Runden
   ohne sinkende Befundzahl gibt es keinen weiteren Nachtrag; Claude
   analysiert die Ursache selbst und legt einen Vorschlag vor.
