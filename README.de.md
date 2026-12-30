# Document Search for Synology

[English](README.md) · Deutsch

Windows-Programm für die Suche mit Synology Universal Search. Es fragt den Suchindex der
NAS ab und zeigt Treffer, Vorschau und Speicherort der Dateien auf dem Desktop.

![Hauptfenster mit Suche nach „Rechnung“, Trefferliste und PDF-Vorschau](docs/images/de/main-window.png)

## Funktionen

- **Suche** in Dateinamen und Inhalten, mit UND, ODER, NICHT, Wortfolgen und Platzhaltern
- **Suchfilter** für die Abfrage an die NAS: Dateityp, Ordner, Datum, Größe, Autor und weitere
- **Trefferfilter** für die geladenen Treffer, ohne neue Abfrage
- **Ähnliche Begriffe**, Übersetzungen und Korrektur von Tippfehlern
- **Gespeicherte Suchen** und Suchverlauf
- **Vorschau** für PDF, Office, Tabellen, Bilder und Text, mit markiertem Suchwort
- **Öffnen** aus dem Synology-Drive-Ordner, über eine Netzwerkfreigabe oder als Download
- **Synology Drive und Photos:** freigegebene Dateien, Fotos nach Album, Person, Ort und Datum
- **Mehrere NAS-Konten**, einzeln oder gemeinsam durchsucht
- **PDF-Prüfung und OCR:** PDFs ohne Text finden und Text ergänzen, mit Tesseract, PaddleOCR
  oder ABBYY Hot Folder

## Bilder

### Suchfilter

Suchfilter schränken schon die Abfrage an die NAS ein, zum Beispiel nach Endung, Datum oder
Autor. Mehrere Bedingungen lassen sich mit UND und ODER verbinden.

![Fenster mit drei Bedingungen für die Suche](docs/images/de/search-filter-editor.png)

### Trefferfilter

Die linke Leiste grenzt die geladenen Treffer weiter ein, ohne die NAS erneut zu fragen. Hier
sind es nur PDF-Dateien ab dem 01.01.2026.

![Trefferliste, eingegrenzt auf PDF-Dateien ab 2026](docs/images/de/result-filters.png)

### Ähnliche Begriffe

Ein Klick auf ein Suchwort zeigt ähnliche Begriffe und Übersetzungen. Ausgewählte Begriffe
sucht die App mit.

![Menü eines Suchworts mit ähnlichen Begriffen](docs/images/de/related-terms.png)

### Suchhilfe

F1 öffnet die Suchhilfe mit Beispielen für UND, ODER, NICHT, Wortfolgen,
Platzhalter und Datumsangaben.

![Suchhilfe mit Beispielen für die Suchsprache](docs/images/de/search-help.png)

### Kacheln

Treffer erscheinen als Liste oder als Kacheln mit Vorschaubild.

![Treffer als Kacheln mit Vorschau](docs/images/de/view-tiles.png)

### Karte

Fotos mit Aufnahmeort zeigt die App auf einer Karte. Auswahl in Liste und Karte gehören
zusammen; auf Wunsch zeigt die Liste nur Fotos im sichtbaren Ausschnitt.

![Fotos auf der Karte, links die Trefferliste](docs/images/de/view-map.png)

### Mehrere NAS-Konten

Jedes Konto hat eine eigene Anmeldung und Farbe. Die Suche läuft über ein Konto oder über
mehrere gemeinsam.

![Einstellungen mit zwei NAS-Konten](docs/images/de/settings-accounts.png)

### PDF-Prüfung und OCR

Die PDF-Prüfung findet Dateien ohne durchsuchbaren Text. Die Texterkennung läuft in der App
oder über ein externes Programm.

![Prüfergebnisse mit PDFs ohne Text](docs/images/de/pdf-check.png)

### Einrichtung

Beim ersten Start führt die Einrichtungshilfe durch Verbindung, Anmeldung und Speicherorte.

![Einrichtungshilfe beim ersten Start](docs/images/de/setup-assistant.png)

## Voraussetzungen

- Windows 11, 64 Bit
- Synology-NAS mit dem Paket **Universal Search**, die gewünschten Ordner indexiert
  (DSM → Universal Search → Indexierte Ordner)
- ein DSM-Benutzerkonto mit Zugriff auf diese Ordner

## Installation

1. Den Installer aus den
   [Releases](https://github.com/xHecktor/Document-Search-for-Synology/releases/latest) laden
   und starten.
2. In der Einrichtungshilfe DSM-Adresse und Benutzerkonto eingeben. Das Passwort speichert
   Windows in der Anmeldeinformationsverwaltung.
3. Optional Speicherorte zuordnen und Zusatzprogramme einrichten, etwa LibreOffice für die
   Office-Vorschau.

Aus dem Quellcode: Python 3.12 (64 Bit) von python.org installieren, dieses Repository laden
und `start.cmd` starten. Der erste Start richtet die Umgebung ein.

## Handbuch

| Seite | Inhalt |
|---|---|
| [Einrichten](docs/handbuch/einrichten.md) | Installation, Verbindung, Speicherorte |
| [Suchen](docs/handbuch/suchen.md) | Suchsprache, Suchfilter, ähnliche Begriffe, Meine Suchen |
| [Trefferfilter](docs/handbuch/trefferfilter.md) | Geladene Treffer eingrenzen |
| [Vorschau und Öffnen](docs/handbuch/vorschau-und-oeffnen.md) | Ansichten, Vorschau, Speicherstatus, Downloads |
| [Einstellungen](docs/handbuch/einstellungen.md) | Alle Bereiche der Einstellungen |
| [PDF-Prüfung und OCR](docs/handbuch/pdf-pruefung.md) | PDFs prüfen und Text ergänzen |

Alle Seiten: [Inhaltsverzeichnis](docs/handbuch/README.md). In der App öffnet **Hilfe → Handbuch**
dieselben Seiten.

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

## Entwicklung

Regeln für Beiträge stehen in [AGENTS.md](AGENTS.md), Änderungen je Version im
[Änderungsprotokoll](CHANGELOG.md). Die Bilder zeigen erfundene Beispieldaten und entstehen mit
`python scripts/github_images.py docs/images`.

## Lizenz

[MIT](LICENSE). Synology, DSM und Universal Search sind Marken der Synology Inc. Dieses Projekt
ist unabhängig und nicht mit Synology verbunden.
