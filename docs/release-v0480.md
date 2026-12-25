# Document Search for Synology 0.48.0

**Deutsch: siehe unten.**

A Windows app for the full-text search of Synology Universal Search: search the NAS, look at the
preview, open the document. You need Windows 11 (64-bit) and a Synology NAS with the package
Universal Search. Setup in three steps: [README](https://github.com/xHecktor/Document-Search-for-Synology#ready-in-three-steps).

The installer is not signed. Windows may therefore warn about an unknown publisher; `SHA256SUMS`
contains the checksum.

## Faster and with fewer pauses

- The main window appears faster. Hidden parts of the result filters are built afterwards.
- The settings show their frame at once; the contents follow in small steps.
- The window "PDF check" is prepared in the background in small steps. Right after a start of the
  computer it could stop the interface for several seconds.
- Sorted result lists take further pages much faster.
- With many dictionaries installed, the languages of your documents are ready first.
- The map view gets more time for its first start on slow drives.

## Fixed

- Two rare crashes, one while drawing and one when a window with a table is closed.
- The window for a storage location keeps its height while its contents load.

## For developers

- Documentation, comments, names in the code and the test run are now in English. The interface and
  the manual stay available in English and German.
- Test plans of earlier versions are converted with `scripts/convert_test_plan.py`.

## Good to know

- The update takes over your settings and data. Afterwards version 0.47.0 can no longer read the
  settings, because the names of the account colors have changed.

---

# Deutsch

Eine Windows-App für die Volltextsuche von Synology Universal Search: auf der NAS suchen, Vorschau
ansehen, Dokument öffnen. Nötig sind Windows 11 (64 Bit) und eine Synology-NAS mit dem Paket
Universal Search. Einrichtung in drei Schritten: [README](https://github.com/xHecktor/Document-Search-for-Synology/blob/main/README.de.md).

Der Installer ist nicht signiert. Windows warnt deshalb eventuell vor einem unbekannten Herausgeber;
die Prüfsumme steht in `SHA256SUMS`.

## Schneller und mit weniger Pausen

- Das Hauptfenster erscheint schneller. Verdeckte Teile der Trefferfilter entstehen danach.
- Die Einstellungen zeigen sofort ihren Rahmen; der Inhalt folgt in kleinen Schritten.
- Das Fenster „PDF prüfen“ wird im Hintergrund in kleinen Schritten vorbereitet. Direkt nach dem
  Start des Rechners konnte es die Oberfläche mehrere Sekunden lang anhalten.
- Sortierte Trefferlisten nehmen weitere Seiten deutlich schneller auf.
- Bei vielen installierten Wörterbüchern sind die Sprachen deiner Dokumente zuerst bereit.
- Die Karte hat auf langsamen Laufwerken mehr Zeit für den ersten Start.

## Behoben

- Zwei seltene Abstürze: beim Zeichnen und beim Schließen eines Fensters mit Tabelle.
- Das Fenster für einen Speicherort behält seine Höhe, während der Inhalt lädt.

## Für Entwickler

- Dokumentation, Kommentare, Namen im Code und der Testlauf sind jetzt auf Englisch. Oberfläche und
  Handbuch gibt es weiter auf Deutsch und Englisch.
- Prüfpläne früherer Versionen wandelt `scripts/convert_test_plan.py` um.

## Gut zu wissen

- Das Update übernimmt Einstellungen und Daten. Danach kann Version 0.47.0 die Einstellungen nicht
  mehr lesen, weil sich die Namen der Kontofarben geändert haben.
