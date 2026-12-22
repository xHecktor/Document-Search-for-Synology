# Größengrenzen und Zwischenspeicher

[English](../manual/groessengrenzen.md)

Die App lädt nie ungefragt große Datenmengen über das Netz. Wie groß „groß“ ist,
stellst du unter **Einstellungen → Dateien und Downloads** ein.

![Einstellungen Größengrenzen](../bilder/einstellungen-dateien.png)

## Heimnetz und extern

Die App misst kurz nach dem Start, wie schnell die NAS antwortet, und erkennt so,
ob du zu Hause bist oder über VPN oder Internet verbunden. Der Verbindungsknopf
unten rechts zeigt **Heimnetz verbunden** oder **Extern verbunden**. Bis zur
ersten Messung gelten vorsichtshalber die Werte für extern.

## Die Tabelle

| Zeile | Bedeutung |
|---|---|
| Vorschau automatisch bis | größte Datei, die die Vorschau ohne Klick zeigt; darüber „Vorschau laden“ |
| Ohne Rückfrage öffnen bis | größte Datei, die ohne Rückfrage geöffnet wird; 0 MB: immer fragen |

Je eine Spalte für Heimnetz und extern, je eine Zeile für **Auf diesem PC**,
**Netzwerkfreigabe** und **Nur online**. Die Vorschau-Grenze kann nicht höher
stehen als die Öffnen-Grenze derselben Zeile; sonst würde die Vorschau still
laden, wonach das Öffnen gefragt hätte. **Standard wiederherstellen** setzt die
Tabelle auf die Vorgaben zurück.

Wer auf **Vorschau laden** klickt, hat den Download bestätigt; danach öffnet die
Datei ohne zweite Frage.

## Zwischenspeicher

Dateien, die nur auf der NAS liegen, lädt die App in ihren Zwischenspeicher und
verwendet sie beim nächsten Mal wieder. (Synology Drive lädt seine Dateien selbst
in den Drive-Ordner.)

- **Höchstens:** Wird es voll, fragt die App vor dem nächsten Laden, ob sie die am
  längsten nicht genutzten Dateien löschen soll.
- **Löschen, wenn nicht genutzt seit:** 1 Tag bis 1 Jahr oder Nie.
- **Dateien anzeigen …** öffnet das Fenster **Zwischenspeicher** (auch über
  **Datei → Zwischenspeicher …**): Belegung mit Füllbalken, Liste mit „Zuletzt
  genutzt“ und **Löschen ▾** für Ausgewählte, nicht genutzt seit 7, 30 oder 90
  Tagen oder Alle, jeweils mit der Angabe, wie viel danach belegt ist.
