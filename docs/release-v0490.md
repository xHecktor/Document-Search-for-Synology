# Document Search for Synology 0.49.0

**Deutsch: siehe unten.**

A Windows app for the full-text search of Synology Universal Search: search the NAS, look at the
preview, open the document. You need Windows 11 (64-bit) and a Synology NAS with the package
Universal Search. Setup in three steps: [README](https://github.com/xHecktor/Document-Search-for-Synology#ready-in-three-steps).

The installer is not signed. Windows may therefore warn about an unknown publisher; `SHA256SUMS`
contains the checksum.

## New

- The interface language can also be chosen in the menu **Help → Language / Sprache**. The name of
  the menu shows both languages, so you find the entry in an interface you cannot read.
- External OCR: every handed off file has a button **Cancel**. It deletes the copy in the handoff
  folder; the original stays unchanged.
- External OCR: the app shows whether ABBYY Hot Folder is running, and warns if a PDF is not picked
  up for three minutes.

## Fixed

- The menu of a search word is no longer cut off when similar terms arrive while it is open.
- Photos: a place that Synology Photos does not know now also counts together with stars, favorites,
  topics or albums. Before, stars alone decided.
- If handing over PDFs to another OCR program is canceled or a file cannot be read, no incomplete
  PDF stays in the exchange folder.
- "Open ABBYY Hot Folder" under Settings › Processing opened FineReader. It opens Hot Folder now.
- Opening the handoff or return folder no longer stops the interface for up to a second.
- Links to the saved sign-ins also work while the settings are open.
- Damaged progress files of the text recognition no longer end the task.
- When restoring an original, trying OCR on one page or taking over an ABBYY result fails, the log
  names the reason.

## Removed

- The button "Check current PDF …" under Settings › Diagnosis. It was a development tool and no
  longer worked.

## For developers

- The code of logic, interface and test run is cleaned up and split into smaller parts. New checks
  in the CI find unused code and functions that become too complex.

## Good to know

- The update takes over your settings and data. If you come from version 0.47.0 or older, that
  version can no longer read the settings afterwards.

---

# Deutsch

Eine Windows-App für die Volltextsuche von Synology Universal Search: auf der NAS suchen, Vorschau
ansehen, Dokument öffnen. Nötig sind Windows 11 (64 Bit) und eine Synology-NAS mit dem Paket
Universal Search. Einrichtung in drei Schritten: [README](https://github.com/xHecktor/Document-Search-for-Synology/blob/main/README.de.md).

Der Installer ist nicht signiert. Windows warnt deshalb eventuell vor einem unbekannten Herausgeber;
die Prüfsumme steht in `SHA256SUMS`.

## Neu

- Die Sprache der Oberfläche lässt sich auch im Menü **Hilfe → Language / Sprache** wählen. Der Name
  des Menüs nennt beide Sprachen, damit du den Eintrag auch in einer fremden Oberfläche findest.
- Externe OCR: Jede übergebene Datei hat einen Knopf **Abbrechen**. Er löscht die Kopie im
  Übergabeordner, das Original bleibt unverändert.
- Externe OCR: Die App zeigt, ob ABBYY Hot Folder läuft, und warnt, wenn eine PDF drei Minuten nicht
  abgeholt wird.

## Behoben

- Das Menü eines Suchworts wird nicht mehr abgeschnitten, wenn ähnliche Begriffe nachkommen, während
  es offen ist.
- Fotos: Ein Ort, den Synology Photos nicht kennt, zählt jetzt auch zusammen mit Sternen, Favoriten,
  Themen oder Alben. Bisher entschieden dann allein die Sterne.
- Wird die Übergabe von PDFs an ein anderes OCR-Programm abgebrochen oder ist eine Datei nicht
  lesbar, bleibt keine unvollständige PDF im Übergabeordner.
- „ABBYY Hot Folder öffnen“ unter Einstellungen › Verarbeitung startete FineReader. Jetzt öffnet es
  Hot Folder.
- Das Öffnen von Übergabe- und Rückgabeordner hält die Oberfläche nicht mehr bis zu einer Sekunde an.
- Verweise auf die gespeicherten Anmeldungen funktionieren auch bei geöffneten Einstellungen.
- Beschädigte Fortschrittsdateien der Texterkennung beenden den Vorgang nicht mehr.
- Scheitert das Wiederherstellen eines Originals, der OCR-Versuch an einer Seite oder die Übernahme
  eines ABBYY-Ergebnisses, nennt das Protokoll den Grund.

## Entfernt

- Der Knopf „Aktuelle PDF prüfen …“ unter Einstellungen › Diagnose. Er war ein Entwicklungswerkzeug
  und funktionierte nicht mehr.

## Für Entwickler

- Der Code von Logik, Oberfläche und Testlauf ist aufgeräumt und in kleinere Teile zerlegt. Neue
  Prüfungen in der CI finden ungenutzten Code und zu komplexe Funktionen.

## Gut zu wissen

- Das Update übernimmt Einstellungen und Daten. Kommst du von Version 0.47.0 oder älter, kann jene
  Version die Einstellungen danach nicht mehr lesen.
