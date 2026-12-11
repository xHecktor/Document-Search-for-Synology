# Wiederholbare Windows-Abnahme mit lokalem NAS-Testprofil

Die 17 JSON-Vorlagen sind öffentlich teilbar und enthalten **keine echten
Dateinamen, Besitzer, Freigabeorte, Kennzeichnungsnamen oder Zugangsdaten**.
Die Vorlagen benutzen Platzhalter wie `{{PHOTO_NAME}}`. Die private Zuordnung
steht ausschließlich in einer lokalen `werte.privat.json` außerhalb des Repos.

## Einmalige Vorbereitung unter Windows

Das bisherige persönliche Planpaket bleibt erhalten. Aus seinem Ordner können
die zugehörigen privaten Testwerte ohne erneutes Eintippen übernommen werden:

```powershell
$repo = Join-Path $HOME 'Document-Search-for-Synology'
$tool = Join-Path $repo 'scripts\testlauf\planpaket'
py -3.12 (Join-Path $tool 'migrate_werte.py') --source (Join-Path $env:LOCALAPPDATA 'SynologyDocumentSearch\Abnahme') --output (Join-Path $env:LOCALAPPDATA 'SynologyDocumentSearch\Abnahme\werte.privat.json')
```

Die automatisch übernommene Angabe `PHOTO_FOLDER_HINT` steht zunächst auf
`__ORDNERTEIL_ERGAENZEN__` und muss durch einen eindeutigen Teil des
Freigabepfades ersetzt werden, damit gleichnamige Bilder nicht zufällig
verwechselt werden. Bereits bestehende private Wertedateien werden nicht
überschrieben. Für eine frische Testumgebung gibt es `werte.beispiel.json` als
**synthetische** Orientierung; seine Namen sind nicht als NAS-Treffer belegt.

## Gesamtabnahme ohne Zwischenbestätigungen

```powershell
$repo = Join-Path $HOME 'Document-Search-for-Synology'
& (Join-Path $repo 'scripts\testlauf\planpaket\alle-pruefen.ps1')
```

Der Aufruf erzeugt private Pläne in `%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme\generiert`
und verwendet den bestehenden `scripts\testlauf\alle-ausfuehren.cmd` im Repo.
Die 17 Einzeltests laufen nacheinander auch nach Fehlern durch. Der bestehende
Sammelstarter erzeugt einen ZIP-Bericht und liefert bei Fehlschlägen einen
Fehler-Exitcode. Das separate, bereits verwendete Testlauf-Profil wird nicht
gelöscht. Konkrete Berichtdateien und Screenshots können persönliche Daten
enthalten und gehören **nicht** ins GitHub-Repository.

Die neuen Pläne `g01-drive-einzel-download` (zweimal dieselbe PDF-Datei) und
`g02-drive-mehrfach-download` (zwei ausgewählte Drive-Dateien) werden vom
Sammelstarter **nur ausgeführt, wenn sie im Planordner vorhanden sind**.
Damit bleibt er mit älteren 15er-Paketen kompatibel. Die Downloads gehen nur
in den temporären Berichtsordner, nie schreibend auf das NAS. Bei G01 wird
geprüft, dass zwei unterschiedliche Zielnamen denselben SHA-256-Inhalt haben;
G02 verlangt zwei Dateien mit unterscheidbaren Zielnamen und gültigen Digests.
Die private Berichtsauswertung entsteht als `pruefergebnis-ohne-inhalte.json`
im **lokalen** Berichtsordner und enthält keine Originalnamen, Suchtexte oder
Pfade. Der Gesamtlauf meldet einen Fehler, wenn ein G-Nachweis fehlt.

Für zusätzliche isolierte Code-Regressionen gegen die aktuelle 0.31-Implementierung:

```powershell
& (Join-Path $repo 'scripts\testlauf\planpaket\alle-pruefen.ps1') -MitModultests
```

Diese zusätzlichen 14 Module prüfen Downloads, Zählungen, Updates und die
Zusatzprogramm-Einrichtung **mit simulierten Werkzeugen**. Sie verändern weder
WinGet-Programme noch NAS-Dokumente und ersetzen keinen praktischen Test.

Plan E startet standardmäßig keine externen Explorer-/File-Station-Fenster.
Eine einmalige bewusste Freigabe für diesen Lauf erfolgt durch
`-ExterneAktionen` am PowerShell-Aufruf; es gibt keine Zwischenabfragen pro
Test. Der vorhandene Testlauf-Adapter bleibt für wirklich unerwartete Dialoge
zuständig und erteilt keine globalen Schreibrechte.

## Nacharbeit 0.31.1: C sowie B04/G02

Der C-Massentreffer-Test wechselt und scrollt während des noch laufenden
Abrufs weiter, ohne dessen vollständigen Abschluss nach starren 120 Sekunden
als Voraussetzung zu verwenden. Nach dem Suchwechsel müssen die beiden
nachfolgenden begrenzten Suchen weiterhin vollständig enden.

Bei B04/G02 hatte die bisherige kombinierte Kennzeichnungsabfrage eine der
fest eingetragenen Testdateien ausgeschlossen. Die Phase-2-GUI-Gegenprobe
bestätigte eine funktionierende Auswahl von zwei tatsächlich vorhandenen
Drive-Treffern. Deren ausschließlich **lokaler** Auswahlplan
`%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme\phase2\labor-d-auswahl.privat.json`
kann beim Erzeugen der B04-/G02-Pläne wiederverwendet werden. Der Renderer
übernimmt daraus nur die zwei geprüften Namen/Quell-/Ordner-Selektoren und
prüft die Übereinstimmung mit den privaten OR-Kennzeichnungen. Daten werden
nicht nach GitHub oder auf das NAS geschrieben.

`alle-pruefen.ps1` nutzt die lokale Datei am genannten Pfad, sofern
vorhanden; ein anderer Speicherort ist über den Parameter
`-DriveAuswahlplan` möglich. Ohne eine geeignete Datei bleiben die alten,
nicht zuverlässig erfüllbaren Referenzen aktiv, und es erscheint eine
Warnung. G02 muss nach dieser Korrektur weiterhin zwei **tatsächlich
unterschiedliche** Dateien lokal herunterladen und prüfen. Die bestätigte
Mehrfachauswahl allein ersetzt diesen Downloadnachweis nicht.

## Änderungen gegenüber der Abnahme 0.26

- In A04–A08 wird die **erwartete** Unvollständigkeit bei nicht nach Drive
  übertragbaren NAS-Filtern geprüft. Ein korrekt ausgeschlossener Drive-Anteil
  ist kein pauschal fehlgeschlagener Suchtest.
- Die im Protokoll unzulässige `AND`-Suchform in A01 wird nicht erneut als
  erfolgreiche Abfrage erwartet. Für ungültige Suchsprache ist ein separater
  UI-Validierungstest notwendig.
- B01/D/E nutzen einen eindeutigen Foto-Ordnerteil; B04 verwendet einzelne
  Quellreferenzen für Mehrfachauswahl.
- Die nicht mehr vorhandene Kontextmenüaktion „Spalten auswählen“ wird nicht
  länger als Dateikontextaktion erwartet. Die echte Spaltensteuerung wird mit
  der vorhandenen Aktion `spalten` geprüft.
- Ein expliziter PDF-/Datei-Vorschaustart erfolgt über `vorschau_laden` statt
  eines nicht mehr vorhandenen Dateikontextmenüeintrags.
- Der Bild-/Kachel-Stresstest arbeitet bei umfangreichen Ergebnismengen nach
  Erreichen einer Mindestzahl bereits während des Nachladens weiter. Ein
  API-404 beim Thumbnail und ein später nicht bestätigtes Abrufende sind
  weiter als eigenständige Diagnosebefunde auszuwerten und nicht wegzufiltern.

## Datenschutz und Sicherheitsgrenzen

Die Werte werden ausschließlich lokal zur Laufzeit eingesetzt. Der Renderer
verweigert ein Zielverzeichnis innerhalb eines Git-Checkouts. Keine Rohberichte,
Originaldateien, Bildschirmfotos, Netzwerkmitschnitte oder private Wertedateien
einchecken. Vor späterer Veröffentlichung des Repos trotzdem Commit-Historie
und offene PRs auf Altbestände prüfen; `.gitignore` entfernt bereits
veröffentlichte Geheimnisse nicht rückwirkend.

Die JSON-Testlauf-Schnittstelle von 0.31 ermöglicht **abgeschlossene** Einzel-
und Mehrfachdownloads. Sie enthält noch keinen Schritt zum Drosseln eines
bereits laufenden Transfers, zum Anklicken seines Abbruchknopfs oder zum
Auslösen echter Drittanbieter-Installationen. Diese Punkte sind ausdrücklich
in [der Windows-Abnahmematrix](abnahme-windows-0310.md) dokumentiert und
bleiben bis zum echten Test auf Laptop und PC offen. Insbesondere wird für
einen Code-Regressionserfolg kein tatsächlicher WinGet-/uv-Installations-
oder NAS-Netzwerktest behauptet. Der letzte veröffentlichte Windows-Installer
ist weiterhin 0.18.0, obwohl die Nacharbeit auf dem Quellstand 0.31.1 basiert.

Ab 0.36.0 die Testlauf-Schnittstelle unter Einstellungen → Diagnose und Entwicklung
zulassen und speichern. Jeder gestartete Lauf benötigt zusätzlich deine
Bestätigung innerhalb von 60 Sekunden. Ohne Zustimmung wird keine Sitzung gelesen.
