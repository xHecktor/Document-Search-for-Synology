# Document Search for Synology 0.47.0

First public release. **Deutsch: siehe unten.**

A Windows app for the full-text search of Synology Universal Search: search the NAS, look at the
preview, open the document. You need Windows 11 (64-bit) and a Synology NAS with the package
Universal Search. Setup in three steps: [README](https://github.com/xHecktor/Document-Search-for-Synology#ready-in-three-steps).

The installer is not signed. Windows may therefore warn about an unknown publisher; `SHA256SUMS`
contains the checksum.

## New in this version

- **English and German interface.** Settings → General → Language. "Automatic" follows the display
  language of Windows; any language other than German gets English. After saving another language
  the app restarts by itself and restores the search.
- **Installer and manual in both languages.**
- **Languages of your documents** are a separate setting (Settings → Search). Spell checking,
  spellings, similar terms and translations follow it, independent of the interface language.
- **Dates, numbers and file sizes** follow the regional format of Windows.
- **Search functions in the interface language:** `OR(invoice; offer)` or `ODER(Rechnung; Angebot)`.
  Both spellings are always understood.

## Fixed

- The self-test of PaddleOCR ran again at every start and used all processor cores for about ten
  seconds. It now runs once per version.
- Small empty windows no longer flash up when filter rows or dialogs open.
- Singular and plural are correct for every count.

## Known limits

- Opening the settings can take more than a second. Short pauses are possible in the first seconds after the start.
- If the window "PDF check" is prepared in the background, the interface can pause for up to half a second.

---

# Deutsch

Erstes öffentliches Release.

Eine Windows-App für die Volltextsuche von Synology Universal Search: auf der NAS suchen, Vorschau
ansehen, Dokument öffnen. Nötig sind Windows 11 (64 Bit) und eine Synology-NAS mit dem Paket
Universal Search. Einrichtung in drei Schritten: [README](https://github.com/xHecktor/Document-Search-for-Synology/blob/main/README.de.md).

Der Installer ist nicht signiert. Windows warnt deshalb eventuell vor einem unbekannten Herausgeber;
die Prüfsumme steht in `SHA256SUMS`.

## Neu in dieser Version

- **Oberfläche auf Deutsch und Englisch.** Einstellungen → Allgemein → Sprache. „Automatisch“ folgt
  der Anzeigesprache von Windows; bei jeder anderen Sprache als Deutsch erscheint Englisch. Nach dem
  Speichern einer anderen Sprache startet die App selbst neu und stellt die Suche wieder her.
- **Installer und Handbuch in beiden Sprachen.**
- **Sprachen deiner Dokumente** sind eine eigene Einstellung (Einstellungen → Suche).
  Rechtschreibprüfung, Schreibweisen, ähnliche Begriffe und Übersetzungen richten sich danach,
  unabhängig von der Sprache der Oberfläche.
- **Datum, Zahlen und Dateigrößen** folgen dem Regionalformat von Windows.
- **Suchfunktionen in der Sprache der Oberfläche:** `ODER(Rechnung; Angebot)` oder
  `OR(invoice; offer)`. Beide Schreibweisen werden immer verstanden.

## Behoben

- Der Selbsttest von PaddleOCR lief bei jedem Start erneut und belastete rund zehn Sekunden lang alle
  Prozessorkerne. Er läuft jetzt einmal je Version.
- Beim Öffnen von Filterzeilen und Dialogen blitzen keine kleinen leeren Fenster mehr auf.
- Einzahl und Mehrzahl stimmen bei jeder Anzahl.

## Bekannte Grenzen

- Das Öffnen der Einstellungen kann über eine Sekunde dauern. In den ersten Sekunden nach dem Start
  sind kurze Pausen möglich.
- Bereitet die App das Fenster „PDF prüfen“ im Hintergrund vor, kann die Oberfläche bis zu einer
  halben Sekunde stocken.
