# Document Search for Synology

[English](README.md) · Deutsch

**Finde jedes Dokument auf deiner Synology, in Sekunden, direkt von Windows aus.**

Document Search for Synology ist eine Windows-App für die Volltextsuche von Synology
Universal Search. Du tippst ein Wort, siehst sofort alle passenden Dateien von der
NAS, schaust in die Vorschau und öffnest das Dokument mit einem Doppelklick, egal
ob es lokal liegt, über Synology Drive synchronisiert wird oder nur auf der NAS.

![Hauptfenster mit Suche nach „Rechnung“, Trefferliste und PDF-Vorschau](docs/bilder/hauptfenster.png)

> **Noch kein Release.** Der erste Installer folgt in Kürze. Bis dahin startet die App aus dem
> Quellcode, siehe [In drei Schritten startklar](#in-drei-schritten-startklar).

> Die Oberfläche ist derzeit Deutsch; Englisch ist in Arbeit.

## Warum?

Universal Search indexiert auf der NAS schon alles, Dateinamen und Inhalte. Im
Browser ist die Suche aber umständlich: kleine Liste, keine richtige Vorschau, und
jede Datei muss erst heruntergeladen werden. Diese App macht daraus eine schnelle
Suche auf dem Desktop.

- **Volltext statt Dateiname:** Findet die Rechnung auch dann, wenn nur im PDF
  „Elektro Sonnenschein“ steht.
- **Vorschau ohne Öffnen:** PDF, Office, Bilder, Text und Tabellen direkt in der
  App, das Suchwort ist markiert.
- **Öffnet dort, wo die Datei liegt:** lokal, im Synology-Drive-Ordner, über die
  Netzwerkfreigabe oder als Download von der NAS. Große Dateien erst nach
  Rückfrage, unterwegs mit eigenen Grenzen.
- **Ähnliche Begriffe:** Wer „Rechnung“ sucht, findet auf Wunsch auch
  „Rechnungen“ und „Beleg“.
- **Kein zweiter Index, keine Cloud:** Die App nutzt den Index der NAS. Suchtexte
  und Dokumente verlassen dein Netz nicht.

## Was sie noch kann

### Gescannte PDFs durchsuchbar machen

Die PDF-Prüfung findet PDFs ohne Text, etwa eingescannte Verträge, und macht sie
per OCR durchsuchbar. Das geht mit Tesseract direkt in der App oder über einen
vorhandenen ABBYY-FineReader-Hot-Folder. Das Original bleibt auf Wunsch erhalten.

![PDF-Prüfung mit gescannten Verträgen und Seitenvorschau](docs/bilder/pdf-pruefung.png)

### Trefferfilter, Meine Suchen und Synology Drive

- Treffer nach Dateityp, Ordner, Verfügbarkeit oder Quelle eingrenzen, ohne neue
  Suche auf der NAS.
- Häufige Suchen speichern und mit einem Klick wieder starten.
- Auch Dateien, die andere in Synology Drive mit dir geteilt haben.
- Mehrere NAS-Konten nebeneinander, etwa ein dienstliches und ein privates, mit einer Suche
  über alle.

### Synology Photos

Fotos aus deinem persönlichen und dem geteilten Bereich von Synology Photos erscheinen in
derselben Suche. Eingrenzen nach Album, Ort, Tag, Person oder Datum, oder auf
einer Karte zeigen.

### Einstellungen, die man versteht

Wie groß darf eine Datei sein, bevor die App fragt? Im Heimnetz anders als
unterwegs. Die App erkennt selbst, wo du gerade bist.

![Einstellungen für Größengrenzen im Heimnetz und extern](docs/bilder/einstellungen-dateien.png)

## In drei Schritten startklar

1. **Installieren:** Sobald es ein Release gibt, den Installer aus den
   [Releases](https://github.com/xHecktor/Document-Search-for-Synology/releases/latest) laden und starten; Python oder Git sind nicht nötig.
   Bis dahin: Python 3.12 (64 Bit) von python.org installieren, dieses Repository laden
   (grüner Knopf **Code** → **Download ZIP** oder `git clone`) und `start.cmd` starten. Der
   erste Start richtet alles Weitere ein.
2. **Mit der NAS verbinden:** Die Einrichtungshilfe fragt nach DSM-Adresse und
   Benutzerkonto. Das Passwort liegt sicher in der Windows-Anmeldeinformationsverwaltung.
3. **Suchen.** Alles Weitere steht im [Handbuch](docs/handbuch/README.md).

![Einrichtungshilfe beim ersten Start](docs/bilder/einrichtungshilfe.png)

Optional ordnet die Einrichtungshilfe NAS-Ordner deinen Windows-Ordnern zu und
richtet Zusatzprogramme wie LibreOffice (Office-Vorschau) oder Tesseract (OCR) ein,
jeweils erst nach deiner Bestätigung.

## Voraussetzungen

- Windows 11, 64 Bit
- Synology-NAS mit dem Paket **Universal Search**, die gewünschten Ordner indexiert
  (DSM → Universal Search → Indexierte Ordner)
- ein DSM-Benutzerkonto mit Zugriff auf diese Ordner

## Datenschutz

Die App spricht mit deiner NAS. Suchtexte, Dokumente und Dateinamen verlassen dein Netz nicht.
Es gibt keine Telemetrie und keine Cloud-KI. Ins Internet geht die App nur für Folgendes:

- **GitHub:** Beim Start fragt sie nach einer neuen Version (in den Einstellungen abschaltbar).
  Je Sprache lädt sie einmal Wortlisten für die Rechtschreibprüfung.
- **OpenStreetMap:** Die Fotokarte lädt Kartenkacheln von tile.openstreetmap.org. OpenStreetMap
  sieht dabei, welche Kartenausschnitte du ansiehst; die Anfrage nennt dieses Projekt als Kontakt.
- **Nur wenn du sie einrichtest:** Wörterbücher für ähnliche Begriffe (OpenThesaurus, WikDict),
  OCR-Modelle (GitHub, Hugging Face) und Zusatzprogramme (Python-Pakete von PyPI, auch beim ersten Start aus dem
  Quellcode).
- **Nur auf Klick:** „Im Browser öffnen“ bei einem Foto zeigt den Ort im gewählten Kartendienst.

Zugangsdaten liegen in Windows, Einstellungen und Zwischenspeicher in deinem Benutzerprofil.
„Diagnose teilen“ entfernt Dateinamen, Pfade, Suchwörter, Hostnamen und Benutzernamen, wenn
du nichts anderes wählst.

## Mehr

- [Handbuch](docs/handbuch/README.md): Einrichten, Suchen, Vorschau, Größengrenzen, OCR, Tastenkürzel
- [Änderungen je Version](CHANGELOG.md)

Lizenz: [MIT](LICENSE). Synology, DSM und Universal Search sind Marken der
Synology Inc. Dieses Projekt ist unabhängig und nicht mit Synology verbunden.

<sub>Alle Bilder zeigen erfundene Beispieldaten. Neu erzeugen mit
`python scripts/github_bilder.py docs/bilder`.</sub>
