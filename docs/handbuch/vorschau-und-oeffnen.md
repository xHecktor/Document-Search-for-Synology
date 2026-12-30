# Vorschau und Öffnen

[English](../manual/preview-and-opening.md)

![Hauptfenster mit Trefferliste und Vorschau](../images/de/main-window.png)

## Ansicht der Treffer

Die Knöpfe über der Trefferliste wechseln zwischen **Details**, **Kacheln** und
**Karte**. Die Karte zeigt Fotos mit Aufnahmeort. In der Ansicht **Details** sortiert
ein Klick auf einen Spaltenkopf die Treffer.

![Treffer als Kacheln](../images/de/view-tiles.png)

In der Karte steht jedes Foto an seinem Aufnahmeort. Liegen mehrere dicht beieinander,
zeigt ein Bild ihre Anzahl.

- **Folgt Auswahl:** Die Karte rückt zum Foto, das du in der Liste auswählst.
- **Nur Ausschnitt:** Die Liste zeigt nur Fotos im sichtbaren Teil der Karte.
- **Alle zeigen:** Die Karte zeigt wieder alle Fotos.

![Fotos auf der Karte, links die Trefferliste](../images/de/view-map.png)

Die Kartenbilder kommen von OpenStreetMap, dafür ist eine Internetverbindung nötig.

## Vorschau

Ein Klick auf einen Treffer zeigt rechts die Vorschau, das Suchwort ist markiert.
F3 springt zur nächsten Fundstelle, F8 blendet die Vorschau aus,
Strg+Umschalt+P öffnet sie in einem eigenen Fenster.

- **PDF:** als **Bild**, als **Text** (Wörter an ihrer Position) oder **Beides**;
  Einzel- oder Doppelseiten, Zoom mit Strg+Plus und Strg+Minus.
- **Office:** über LibreOffice, falls eingerichtet. CSV und Excel als Tabelle.
- **Bilder, Text:** direkt. Bei Textdateien zeigt die Vorschau höchstens die ersten
  2 MB, mit Hinweis „Anfang der Datei“. Dateien ohne Endung werden geprüft und,
  wenn sie Text enthalten, als Text gezeigt.
- Der Reiter **Informationen** zeigt die Textstelle mit dem Suchwort, dazu Pfad,
  Größe, Datum und Speicherstatus.

![Reiter „Informationen“ mit Fundstelle und Dateiinformationen](../images/de/preview-information.png)

Große Dateien zeigt die Vorschau erst nach Klick auf **Vorschau laden**, siehe
[Größengrenzen](groessengrenzen.md).

## Speicherstatus

Das Symbol vor jedem Treffer sagt, wo die Datei liegt:

| Status | Bedeutung |
|---|---|
| Dauerhaft lokal | im Synology-Drive-Ordner, immer auf diesem PC behalten |
| Lokal | auf diesem PC vorhanden |
| Nur online | nicht auf diesem PC; wird beim Öffnen geladen (Drive bei Bedarf oder nur auf der NAS) |
| Netzwerkfreigabe | über eine Windows-Netzwerkfreigabe (SMB) erreichbar |
| Zwischenspeicher | schon einmal geladen, Kopie auf diesem PC |
| Unbekannt | noch nicht geprüft |

## Öffnen

Doppelklick oder Enter öffnet die Datei, Alt+Enter den Ordner. Was ein
Doppelklick tut, stellst du unter **Einstellungen → Dateien und Downloads →
Bedienung** ein.

- Liegt die Datei auf dem PC oder einer Netzwerkfreigabe, öffnet Windows sie
  direkt. Änderungen landen im Original.
- Muss sie erst geladen werden, landet eine schreibgeschützte Kopie im
  Zwischenspeicher. Änderungen daran kommen nicht auf der NAS an; dafür die Datei
  über Synology Drive oder die Netzwerkfreigabe öffnen.

Ein Rechtsklick auf einen Treffer zeigt alle Möglichkeiten: Datei oder Ordner öffnen,
herunterladen, kopieren, mit OCR verarbeiten, im Browser, in File Station oder in
Synology Drive anzeigen.

![Kontextmenü eines Treffers](../images/de/result-menu.png)

## Downloads

**Herunterladen** speichert eine Kopie in deinem Download-Ordner. Laufende
Übertragungen zeigt **Downloads: n** unten rechts, mit Fortschritt, voraussichtlicher
Dauer und Abbrechen je Datei.

## Synology Photos

Bei einem Bild aus **home/Photos** oder der Freigabe **photo** ergänzt die
App die Dateiinformationen im Hintergrund um Angaben aus Synology Photos.
Sie ruft dafür Metadaten zu Tags, Ort, Kamera, Objektiv, Personen, Bewertung
und Beschreibung ab. Das Originalbild bleibt auf der NAS.

Unter **Suchfilter hinzufügen → Tags, Orte und Personen** lässt sich die
Suche in Synology Photos einschalten. Die eingetragenen Filter gelten
für die Photos-Treffer. Ein zusätzlich eingegebener Suchtext wird auch in
Universal Search gesucht. Bei einem gemeinsamen Treffer erscheint die
Datei einmal. JPG und DNG derselben Aufnahme tragen denselben Hinweis.
Die geladenen Treffer können über den Trefferfilter **Fotos** weiter
eingegrenzt werden.

Bei fehlender Berechtigung oder leerem Bereich zeigt die App den
Photos-Status in den Ergebnisdetails. Universal Search läuft weiter.
