# Wenn etwas nicht klappt

[English](../manual/troubleshooting.md)

**Die lokale Einstellungsdatei kann nicht gelesen werden.** Die App zeigt den
Hinweis beim Start und verwendet Standardeinstellungen für diese Sitzung.

**Eine Datei wird nicht gefunden.** Liegt sie in einem Ordner, den Universal Search
indexiert (DSM → Universal Search → Indexierte Ordner)? Neue Dateien erscheinen
erst nach der Indexierung auf der NAS. Bei gescannten PDFs hilft die
[PDF-Prüfung](pdf-pruefung.md).

**Keine Verbindung.** Der Verbindungsknopf unten rechts zeigt den Zustand und bietet
Anmelden an. DSM-Adresse mit `https://` und Port prüfen. Über **Werkzeuge →
Einstellungen → Diagnose und Entwicklung** prüft „NAS prüfen“ Erreichbarkeit und
Antwortzeiten.

**„Extern verbunden“, obwohl ich zu Hause bin.** Die erste Messung kann während
einer großen Suche zu hoch ausfallen; die App misst dann nach. Bleibt es dabei, ist
die NAS über einen Umweg erreichbar (etwa über die öffentliche Adresse), dann
greifen die strengeren Grenzen für extern.

**Vorschau zeigt „Vorschau laden“.** Die Datei liegt über der eingestellten
[Größengrenze](groessengrenzen.md). Klick lädt sie.

**Die Datei wurde verändert.** Wähle den Treffer erneut aus und fordere die
Vorschau neu an.

**Office-Dateien ohne Vorschau.** LibreOffice ist nicht eingerichtet: Einrichtungshilfe,
Schritt Programme.

**Fehler melden.** Unter **Diagnose und Entwicklung** lässt sich das Protokoll
einschalten und der Protokollordner öffnen. Das Protokoll enthält keine
Dateiinhalte und keine Zugangsdaten; Dateinamen können vorkommen, also vor dem
Weitergeben ansehen.
