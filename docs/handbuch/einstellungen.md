# Einstellungen

[English](../manual/settings.md)

**Werkzeuge → Einstellungen …** oder Strg+Komma öffnet das Fenster. Links stehen die
Bereiche. Änderungen gelten nach **Speichern**; die Fußzeile zeigt, ob etwas noch
nicht gespeichert ist.

| Bereich | Inhalt |
|---|---|
| Allgemein | Sprache der Oberfläche |
| Verbindung | Adresse der NAS, Webadressen, Browser, Sitzung |
| Konten | NAS-Konten, Anmeldung, Farbe, Browserprofil |
| Speicherorte | welcher Windows-Ordner zu welchem NAS-Ordner gehört |
| Suche | Freigegebene Dateien, Verlauf, Rechtschreibung, ähnliche Begriffe |
| Photos | Bereiche, Filter und Karte für Synology Photos |
| Dateien und Downloads | Größengrenzen, Zwischenspeicher, Download-Ordner, Doppelklick |
| Dokumentenverarbeitung | Texterkennung (OCR) und Ablage der Ergebnisse |
| Programme und Updates | Zusatzprogramme und neue Versionen |
| Diagnose und Entwicklung | Zustand, letzte Fehler, Protokolle |

## Allgemein

Hier wählst du die Sprache der Oberfläche. Beim Speichern startet die App neu und
stellt deine Suche wieder her. Mehr dazu unter [Einrichten](einrichten.md#sprache).

![Einstellungen, Bereich Allgemein](../images/de/settings-general.png)

## Verbindung

Oben stehen alle eingerichteten NAS, darunter die Angaben zur gewählten NAS. Die App
prüft eine geänderte DSM-Adresse von selbst.

- **Webadressen der Anwendungen:** Sind Synology Drive, Photos oder File Station bei
  dir über eine eigene Adresse erreichbar, trägst du sie hier ein.
  **Automatisch erkennen** prüft die eingegebenen und die üblichen Adressen.
- **Erweitert:** eigenes Zertifikat (CA-Datei) und Wartezeit im Netzwerk.
- **Sitzung:** Die App hält die Anmeldung offen, solange du sie benutzt. Auf Wunsch
  meldet sie sich beim Beenden von allen NAS ab.

![Einstellungen, Bereich Verbindung](../images/de/settings-connection.png)

## Konten

Jedes NAS-Konto hat einen Namen, eine Farbe und eine eigene Anmeldung. Hier meldest
du dich neu an, prüfst die Sitzung und entfernst ein gespeichertes Passwort. Wie die
App mit mehreren Konten arbeitet, steht unter [Mehrere Konten](mehrere-konten.md).

![Einstellungen, Bereich Konten](../images/de/settings-accounts.png)

## Speicherorte

Eine Zuordnung sagt der App, welcher Windows-Ordner zu einem NAS-Ordner gehört. Sie
öffnet Dateien dann direkt dort. Ohne Zuordnung lädt sie die Datei über HTTPS.

- **Windows-Anmeldungen:** zeigt, mit welchem Konto Windows und der Synology Drive
  Client an der NAS angemeldet sind.
- **Zuordnungen:** **Hinzufügen …** legt eine an, **Erneut prüfen** testet den
  gewählten Windows-Pfad.

![Einstellungen, Bereich Speicherorte, mit zwei Zuordnungen](../images/de/settings-storage.png)

## Suche

- **Für mich freigegeben:** nimmt Dateien auf, die andere in Synology Drive mit dir
  geteilt haben.
- **Verlauf:** Zahl der Einträge und Dauer der Aufbewahrung. Der Verlauf liegt nur auf
  diesem PC.
- **Rechtschreibung und ähnliche Begriffe:** Tippfehler markieren, andere
  Schreibweisen mitsuchen, Sprachen deiner Dokumente.
- **Leistung:** wie viele Treffer die App auf einmal lädt und wie viel
  Arbeitsspeicher sie dafür nutzt.

![Einstellungen, Bereich Suche](../images/de/settings-search.png)

## Photos

Hier legst du fest, welche Bereiche von Synology Photos die Suche einbezieht und welche
Abschnitte die linke Leiste zeigt. Eine Aufnahme, die als DNG und JPG vorliegt, kann als
ein Treffer erscheinen. Für WhatsApp-Bilder nutzt die App auf Wunsch das Datum aus dem
Dateinamen und vermutet den Ort aus deinen eigenen Fotos desselben Zeitraums.

![Einstellungen, Bereich Photos](../images/de/settings-photos.png)

## Dateien und Downloads

Größengrenzen für Vorschau und Öffnen, getrennt nach Heimnetz und extern, dazu
Zwischenspeicher, Download-Ordner und das Verhalten beim Doppelklick. Die Werte
erklärt die Seite [Größengrenzen und Zwischenspeicher](groessengrenzen.md).

![Einstellungen, Bereich Dateien und Downloads](../images/de/settings-files.png)

## Dokumentenverarbeitung

Voreinstellungen für die Texterkennung: Engine, Sprachen, Ausrichtung, Ablage der
Ergebnisse und die Übergabe an ABBYY oder ein anderes Programm. Jeder Auftrag kann davon
abweichen. Den Ablauf beschreibt [PDF-Prüfung und OCR](pdf-pruefung.md).

![Einstellungen, Bereich Dokumentenverarbeitung](../images/de/settings-ocr.png)

## Programme und Updates

Die Liste zeigt die App selbst und alle Zusatzprogramme mit Version, Zustand, Herkunft
und Speicherort. Hier installierst, aktualisierst oder entfernst du sie. Erkennt die App
ein vorhandenes Programm nicht, gibst du seinen Pfad über **Pfad ändern …** an.
**Beim Start nach Updates suchen** lässt sich abschalten.

## Diagnose und Entwicklung

**Zustand** fasst Verbindung, letzte Suche, Wörterbuch, Programme und Updates
zusammen. **Diagnose teilen** kopiert Zustand und letzte Fehler ohne Zugangsdaten;
Dateinamen, Pfade, Suchwörter und Namen werden dabei ersetzt. Der Abschnitt
**Entwicklung** dient Tests und ist für die normale Nutzung nicht nötig. Hilfe bei
Problemen: [Wenn etwas nicht klappt](fehlerbehebung.md).
