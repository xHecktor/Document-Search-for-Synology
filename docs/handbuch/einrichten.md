# Einrichten

[English](../manual/setup.md)

## Sprache

Mit **Automatisch** folgt die Oberfläche der Windows-Anzeigesprache. Unter
**Werkzeuge → Einstellungen … → Allgemein → Sprache** kannst du **Deutsch** oder
**English** wählen. Beim Speichern startet die App von selbst neu und stellt deine
Suche wieder her. Umschalten kannst du auch im Menü **Hilfe → Sprache / Language**,
das in jeder Oberflächensprache beide Namen trägt. Datum, Zahlen und Größen werden unabhängig davon nach der in Windows eingestellten Region
formatiert.

Welche Sprachen deine Dokumente haben, legst du getrennt davon unter
**Einstellungen … → Suche → Sprachen deiner Dokumente** fest. Danach richten sich
Rechtschreibung, Schreibweisen und ähnliche Begriffe, nicht aber die Oberfläche
und nicht die Texterkennung (OCR). Mindestens eine Sprache bleibt ausgewählt.
Übersetzungen gibt es nur, wenn Deutsch dabei ist. Beim ersten Start wählt die App
die Windows-Anzeigesprache, bei Deutsch zusätzlich Englisch. Die Änderung gilt
nach dem Speichern ohne Neustart.

## Voraussetzungen

- Windows 11, 64 Bit
- Synology-NAS mit dem Paket **Universal Search**. Nur Ordner, die dort unter
  **Indexierte Ordner** stehen, werden gefunden.
- Ein DSM-Benutzerkonto mit Leserechten auf diese Ordner.

## Installieren

Den Installer aus den
[Releases](https://github.com/xHecktor/Document-Search-for-Synology/releases/latest)
laden und starten. Die Datei `SHA256SUMS` im Release enthält die Prüfsumme.
Updates meldet die App selbst; unter **Hilfe → Nach Updates suchen …** lässt sich
jederzeit prüfen. Eine Deinstallation lässt Einstellungen und gespeicherte Suchen
im Benutzerprofil stehen.

## Einrichtungshilfe

Beim ersten Start öffnet sich die Einrichtungshilfe, später über **Hilfe**.

![Einrichtungshilfe, Schritt Verbindung](../images/de/setup-assistant.png)

1. **Verbindung:** DSM-Adresse wie im Browser, mit `https://` und Port, etwa
   `https://192.0.2.10:5001`, dazu das Benutzerkonto. „Verbindung prüfen“ testet
   beides.
2. **Anmeldung:** Passwort und, falls eingerichtet, der Code der
   Zwei-Faktor-Anmeldung. Das Passwort liegt in der Windows-Anmeldeinformationsverwaltung.
3. **Speicherorte (optional):** NAS-Ordnern einen Windows-Ordner zuordnen, zum
   Beispiel `/home/Drive` dem Synology-Drive-Ordner auf dem PC oder `/photo` einer
   Netzwerkfreigabe. Dann öffnet die App Dateien direkt dort, statt sie zu laden.
4. **Programme (optional):** LibreOffice für die Vorschau von Office-Dateien,
   Tesseract und OCRmyPDF für OCR, Ghostscript. Die App lädt sie nur nach deiner
   Auswahl, aus den offiziellen Quellen, und prüft Herkunft und Signatur.
5. **Fertig.** Die Haken links zeigen, was eingerichtet ist.

Alles lässt sich später unter **Werkzeuge → Einstellungen** ändern. Die Seite
[Einstellungen](einstellungen.md) beschreibt jeden Bereich.

Unter **Werkzeuge → Einstellungen → Speicherorte** bleiben die zuletzt geprüften
Freigaben und Windows-Pfade beim erneuten Öffnen bis zu fünf Minuten sichtbar.
Bei Bedarf läuft die nächste Prüfung im Hintergrund. **NAS-Ordner aktualisieren**
startet sie sofort. **Erneut prüfen** prüft den gewählten Windows-Pfad.
