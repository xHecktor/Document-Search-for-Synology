# Mehrere Konten

[English](../manual/multiple-accounts.md)

Unter **Einstellungen → Konten** lassen sich mehrere NAS-Konten einrichten.
Jeder Eintrag erhält einen Anzeigenamen und eine Farbe. Die App verwendet
beim Start das Hauptkonto. Aus der Kontoliste in der Statusleiste oder über
**Datei → NAS-Konten** lässt sich ein anderes Konto aktivieren, anmelden
oder abmelden.

![Einstellungen, Seite Konten, mit zwei NAS-Konten](../images/de/settings-accounts.png)

Jedes Konto hat eine eigene Sitzung und eigene Zuordnungen unter
**Speicherorte** und **Netzwerkfreigaben**. Suchverlauf, gespeicherte Suchen
und der Download-Zwischenspeicher gehören ebenfalls zum jeweiligen Konto.
Beim Kontowechsel endet die laufende Suche. Downloads und OCR-Aufträge
laufen mit ihrem bisherigen Konto weiter und zeigen dessen Farbpunkt.

## Zugangswege

Die Einrichtungshilfe zeigt, welchem Konto der lokale Synology-Drive-Client
und die Windows-Netzwerkverbindung zugeordnet sind. Die App verwendet einen
bestätigten lokalen Drive-Ordner vor einem bestätigten SMB-Zugang. Für
weitere Konten steht der Download über deren eigene HTTPS-Sitzung zur
Verfügung. Zeigt die App „nicht erkannt“, kann sie der Windows-Verbindung
kein NAS-Konto zuordnen.

Unter **Einstellungen → Konten** lässt sich das Standardprofil des Browsers
einem Konto zuordnen. Andere Konten öffnen DSM in einem eigenen Profil.
Firefox zeigt beim ersten Öffnen eines neuen Profils seinen
Willkommensdialog. Bei einem fehlenden Browser verwendet die App den
Windows-Standard und zeigt einen Hinweis.

## Gemeinsam suchen

In der Kontoliste lässt sich **Alle Konten durchsuchen** für die nächste
Suche einschalten. Gemeinsam sichtbare Dateien stehen einmal in der Liste.
Die Spalte **Konto** nennt die Konten, die den Treffer geliefert haben. Nach
dieser Spalte lässt sich sortieren. Der Trefferfilter **Konto** grenzt die
geladenen Treffer auf die Sicht eines Kontos ein. Für das Öffnen und
Schreiben verwendet die App das im Treffer hinterlegte Konto.

Bei einem Anmeldefehler hält die App weitere automatische Anmeldeversuche
für dieses Konto an. Über die Kontoliste lässt sich die Anmeldung erneut
starten. Beim Entfernen eines Kontos fragt die App nach, bevor sie lokale
Kontodaten und von der App angelegte Browserprofile löscht.
