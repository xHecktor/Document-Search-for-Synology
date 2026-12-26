# Suchen

[English](../manual/searching.md)

Suchwort eingeben und **Suchen** (oder Enter, F5). Die Treffer erscheinen nach
Quelle gegliedert: „Deine Dateien“ (Universal Search), „Für mich freigegeben“
(Synology Drive) und, falls eingeblendet, „Papierkorb“.

In der englischen Oberfläche heißt der Knopf **Search** und die Trefferliste
**Search results**.

Unter **Suche → Suchen in** wählst du **Name oder Inhalt**, **nur Name** oder
**nur Inhalt**. Unter dem Suchfeld steht in einem Satz, was gerade gesucht wird.

Eine laufende Suche bricht derselbe Knopf oder Escape ab.

Beim Klick auf **Suchen** und mit F5 bekommen die beim Tippen gestarteten
Wortprüfungen bis zu 400 ms Zeit. Enter schließt die Eingabe ab und wartet
ebenfalls bis zu 400 ms. Eindeutige Korrekturen können so vor dem Suchstart
übernommen werden. Spätere Vorschläge stehen im Menü des Worts.

Tippst du während dieser Wartezeit weiter, startet die Suche am Ende der
Wartezeit mit dem aktuellen Text. Mit Escape kannst du den Start abbrechen.

## Suchsprache

| Eingabe | Bedeutung |
|---|---|
| `Rechnung Strom` | beide Wörter |
| `ODER(Rechnung; Quittung)` | eines von beiden (auch `Rechnung OR Quittung`, `\|\|`) |
| `NICHT(Entwurf)` | ohne dieses Wort (auch `NOT Entwurf`, `!Entwurf`, `-Entwurf`) |
| `Urlaub ODER(Beispielland; Musterland)` | gruppieren |
| `"Vertrag Miete"` | genau diese Wortfolge |
| `Rechn*` | Wortanfang |
| `Mai?` | ein beliebiges Zeichen am Ende |

Die Klammer steht direkt hinter dem Funktionsnamen, `;` trennt die Argumente. Die
Namen beider Sprachen gelten immer: `ODER`, `UND`, `NICHT` und `OR`, `AND`, `NOT`.
Dein Suchtext bleibt, wie du ihn eingibst; die Zeile „Gesucht wird“ zeigt die Namen
in der Sprache der Oberfläche.

Platzhalter am Wortanfang (`?echnung`) und unscharfe Suche (`Rechnung~`) sind auf
der NAS sehr langsam und liefern meist nichts. Die App warnt davor. F1 öffnet die
Suchhilfe mit allen Beispielen, auch für Datumsangaben; **+** setzt ein Beispiel in
das Suchfeld.

![Suchhilfe unter dem Suchfeld mit Beispielen und Erklärung](../images/de/search-help.png)

## Ähnliche Begriffe

Der Knopf **Ähnliche Begriffe** ergänzt die Suche um Wortformen („Rechnungen“) und
auf Wunsch um Begriffe aus einem Wörterbuch. Jeder Begriff zeigt seine
Trefferzahl und lässt sich einzeln ab- oder zuschalten. Eigene Begriffe und
Ausschlüsse verwaltest du unter **Werkzeuge → Ähnliche Begriffe verwalten …**.

![Menü eines Suchworts mit ähnlichen Begriffen](../images/de/related-terms.png)

Ein Klick auf ein Wort in der Zeile **Gesucht wird:** öffnet sein Menü. Hake die Begriffe an, die dazugehören
sollen; Enter übernimmt sie.

## Suchfilter

**+ Suchfilter** schränkt schon die Abfrage an die NAS ein. Die Auswahl ist nach
Allgemein, Dokument, Foto und weiteren Bereichen gegliedert; das Feld oben sucht darin.

![Auswahl der Suchfilter, geöffnet über „+ Suchfilter“](../images/de/search-filter-add.png)

Jeder Suchfilter steht danach als Kärtchen unter dem Suchfeld. Der Stift ändert ihn,
✕ entfernt ihn. Die Zeile **Gesucht wird:** fasst Suchtext und Suchfilter zusammen.
Suchfilter wirken erst beim nächsten **Suchen**.

![Drei Suchfilter als Kärtchen: Endung, Änderungsdatum und Autor](../images/de/search-filter-chips.png)

**Alle bearbeiten …** zeigt alle Bedingungen in einem Fenster. Treffer müssen alle
Bedingungen erfüllen; mit **+ ODER-Gruppe** genügt eine aus der Gruppe. Unten steht
die ganze Bedingung als Satz.

![Fenster mit allen Bedingungen der Suche](../images/de/search-filter-editor.png)

Strg+Klick markiert Suchfilter für eine ODER-Gruppe. Solange weniger als zwei
oder mehr als acht passende Bedingungen markiert sind, nennt die Leiste neben
**Als ODER-Gruppe verbinden** den Grund. In der englischen Oberfläche heißt der
Knopf **+ Search filter**.

Suchfilter sind etwas anderes als [Trefferfilter](trefferfilter.md): Diese
grenzen die schon geladenen Treffer ein, ohne die NAS zu fragen.

## Meine Suchen und Verlauf

![Menü „Meine Suchen“ mit zwei gespeicherten Suchen](../images/de/saved-searches.png)

- **Strg+S** speichert die aktuelle Suche samt Filtern unter einem Namen.
- **Meine Suchen** lädt gespeicherte Suchen. Laden startet nicht automatisch;
  erst **Suchen** fragt die NAS.
- Der Pfeil ▼ im Suchfeld (oder F4) zeigt die letzten Suchen. Getippter Text hat
  Vorrang: Enter sucht nach deinem Text, außer du wählst mit Pfeiltaste oder Maus
  einen Eintrag aus. Nur ein ausdrücklich gewählter Eintrag bringt seine Filter mit.
