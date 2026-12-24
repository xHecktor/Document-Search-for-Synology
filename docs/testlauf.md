# Lesender Oberflächentest aus Plandateien

`main.py --testlauf <datei.json> [--bericht <ordner>]` startet die echte
PySide6-Oberfläche mit einem reproduzierbaren Ablauf. Zuerst normal in der
Anwendung anmelden und sie schließen. Der Test verwendet die gespeicherte SID;
eine neue Anmeldung oder Passwortabfrage wird nicht automatisch gestartet.

Ab 0.36.0 zuerst **Einstellungen → Diagnose und Entwicklung →
Testlauf-Schnittstelle zulassen** aktivieren und speichern. Vor **jedem** Lauf
muss die Frage „Ein Testlauf will die App mit deiner NAS-Sitzung steuern.
Zulassen?“ innerhalb von 60 Sekunden am Bildschirm bestätigt werden. Ablehnung,
Schließen oder Fristablauf beenden den Lauf vor Sitzungszugriff und NAS-Aufrufen.
Mehrere Pläne im gleichen Prozess teilen sich diese Bestätigung. Die Frage
wird weder vom Plan noch vom automatischen Dialogrekorder beantwortet.
Das gilt für Git- und Installer-Ausgaben.
Steht die Qt-Plattform auf `offscreen` oder `minimal` (etwa `QT_QPA_PLATFORM`
aus einem Modullauf in derselben Shell), wäre die Frage unsichtbar: der Lauf
bricht dann sofort vor der Frage ab, nennt die Plattform auf stderr und im
Bericht (`fehler.meldung`) und endet mit 1 (Auftrag 44 K6). Abhilfe: ein neues
PowerShell-Fenster ohne `QT_QPA_PLATFORM`.
Begründung und Datenübernahme.
Ab 0.26.0 lassen sich auch Kontextmenüs, Öffnungswege, Filterdialoge,
Kachel-Cache und PDF-Suche messen.

Beispiel aus PowerShell im Quellcodeverzeichnis:

```powershell
.\start.cmd --testlauf .\docs\beispiele\abnahme-beispiel.json --bericht "$env:LOCALAPPDATA\SynologyDocumentSearch\Testlaeufe\abnahme"
$LASTEXITCODE
```

Mehrere Pläne laufen in der angegebenen Reihenfolge, etwa mit
`--testlauf a.json b.json` oder `--testlauf a.json --testlauf b.json`.
Ihre Schrittnummern und Protokollzähler beginnen pro Plan neu. Der gemeinsame
`bericht.json` enthält die Berichtsabschnitte unter `plaene`. Belege liegen
in `plan-01`, `plan-02` usw. Der Exitcode gilt für den gesamten Lauf.
Ein abgebrochener Lauf oder eine abgelaufene Sitzung beendet die Folge.

Relative Pfade gelten auch über `start.cmd` relativ zum aktuellen
PowerShell-Verzeichnis. `--testlauf=...` und `--bericht=...` sind ebenfalls erlaubt.
Ohne `--bericht` entsteht neben der Eingabedatei ein neuer Ordner
`testlauf-JJJJMMTT-HHMMSS`. Standardordner und `bericht.json` werden von Git ignoriert.
Eigene Berichtsordner außerhalb des Repositorys ablegen.

[Der kleine Suchplan](beispiele/testlauf.json) und
[der vollständige Aktionskatalog als Plan](beispiele/abnahme-beispiel.json)
verwenden ausschließlich synthetische Begriffe. Für die Abnahme Suchwort,
Dateinamen und gegebenenfalls Ordner an vorhandene Testdateien anpassen.
Der vollständige Plan setzt zwei lesbare Treffer voraus, darunter ein PDF mit
Textschicht und dem Wort „Beispiel“. Er ist eine Vorlage, kein voraussetzungsloser
Test beliebiger NAS-Daten.

## Dateiformat und Sicherheit

Eine einfache Schrittliste ist erlaubt; die ausführliche Form lautet:

```json
{
  "version": 1,
  "bei_fehler": "weiter",
  "schritte": [
    {"aktion": "suchwort", "wert": "Beispiel"},
    {"aktion": "suchen"},
    {"aktion": "warten_bis", "zustand": "fertig", "timeout_s": 120},
    {"aktion": "spalten"}
  ]
}
```

Alle 1 bis 1000 Schritte werden vor dem Start vollständig validiert.
Unbekannte Aktionen, unbekannte Parameter, Zugangsdatenfelder und ungültige
Grenzen werden abgewiesen. Die Datei ist kein ausführbarer Python-Code.
`bei_fehler` ist standardmäßig `abbrechen`. Mit `weiter` werden nach einem
fehlgeschlagenen Schritt weitere Schritte ausgeführt; das Gesamturteil bleibt
fehlgeschlagen. Abbruch und Timeout entziehen einer Dateiaktion die Erlaubnis
zum externen Öffnen, auch wenn ihr Worker verspätet zurückkehrt.

Der Transport erlaubt ausschließlich bekannte lesende Projektaufrufe.
Anmeldungen, Gerätevertrauen, NAS-Dateiveränderungen, Indexänderungen und
unbekannte Methoden sind gesperrt. Es entsteht kein zusätzlicher Suchindex.

Browser, Windows-Standardprogramm und Explorer werden standardmäßig durch den
zentralen Öffnungsrekorder abgefangen. Das gilt auch für Worker, lokale
Browseröffnungen und die native Shell-Markierung. Nur die Aktionen `im_ordner_zeigen` und `in_file_station` dürfen mit
`"ausfuehren": true` tatsächlich ausgeführt werden. Andere Aktionen mit dieser
Freigabe werden bereits bei der Planprüfung abgewiesen. Nach dem Lauf
wird der Rekorder entfernt. Ein aufgezeichnetes Ziel bestätigt noch nicht,
dass Windows dieses Ziel erfolgreich öffnen würde.

Download-Bestätigungen der normalen Einzel- und Mehrfachaktionen werden im
Testlauf automatisch bejaht und protokolliert. Es gelten dieselben Größen-,
Pfad- und Berechtigungsprüfungen. Andere Dialoge werden abgebrochen und als Fehler
protokolliert; ein Test darf dadurch nicht unbemerkt eine Einstellung ändern.
Herunterladen schreibt immer nach `<bericht>/downloads`. Die Ablage bleibt die
normale gemeinsame Ablage und ist selbst Prüfgegenstand. Bereits vorhandene
Downloads werden nicht überschrieben. Einstellungen werden nur zur Laufzeit
geändert; die temporäre Download-Umleitung wird am Ende zurückgenommen.
Layoutdaten wie Spaltenbreiten und Vorschauposition werden wie sonst gespeichert.

## Suche und Auswahl

| Aktion | Parameter, Messwerte und Beispiel |
| --- | --- |
| `suchwort` | `wert`: Text im echten Suchfeld. Beispiel: `{"aktion":"suchwort","wert":"Beispiel"}`. |
| `modus` | `wert`: `all`, `name` oder `content`. Beispiel: `{"aktion":"modus","wert":"name"}`. |
| `filter_hinzufuegen` | `feld`: Synology-Feldname, `operator`: gespeicherter Operator, `wert`, optional `bis`. Verwendet die NAS-Validierung und den normalen Filterzustand. Beispiel: `{"aktion":"filter_hinzufuegen","feld":"SYNOMDExtension","operator":"exact","wert":"pdf"}`. |
| `kennzeichnung` | Genau eine Liste `namen` oder `ids`, optional `verknuepfung`: `oder` oder `und`. Namen werden über die Sitzung aufgelöst, fehlende oder mehrdeutige Namen sind Fehler. Beispiel: `{"aktion":"kennzeichnung","namen":["Synthetisch"],"verknuepfung":"oder"}`. Aufgelöste Namen/IDs stehen zusätzlich im Schrittbericht. |
| `speicherort` | `pfad`: NAS-Präfix des lokalen Ergebnisfilters, leer hebt ihn auf. Beispiel: `{"aktion":"speicherort","pfad":"/home/Drive/Beispiel"}`. |
| `suchen` | Betätigt den echten Suchknopf; ungültige Suchentwürfe sind Fehler. Beispiel: `{"aktion":"suchen"}`. |
| `warten_bis` | `zustand: "fertig"` wartet auf Suche, Drive, Vorschauen und Thumbnail-Worker. Alternativ `treffer_mindestens: n`. `timeout_s`: größer 0 bis 3600, Standard 120. Unterbrochene oder unvollständige Abrufe sind kein erfolgreiches Ende. Beispiel: `{"aktion":"warten_bis","zustand":"fertig","timeout_s":120}`. |
| `markiere_treffer` | `name`: exakter Dateiname; optional `quelle`: `universal`/`drive` und `ordner_enthaelt`: Teil des enthaltenden NAS-Ordners zur eindeutigen Auswahl. Markiert die echte Zeile in Tabelle oder Kacheln und wartet auf die Vorschauauswahl. Messwert `auswahl`. Beispiel: `{"aktion":"markiere_treffer","name":"Beispiel.pdf","ordner_enthaelt":"/Beispiel"}`. |
| `markiere_mehrere` | Entweder `namen`: 1 bis 1000 unterschiedliche exakte Namen, optional gemeinsame `quelle`, oder `treffer`: Liste eindeutiger Referenzen mit `name`, optional `quelle` und `ordner_enthaelt`. Mehrdeutige Namen sind Fehler. Messwert `auswahl` entspricht der tatsächlichen Mehrfachauswahl. Beispiel: `{"aktion":"markiere_mehrere","namen":["Beispiel.pdf","Zweite Datei.pdf"]}`. |

## Kontextmenü und Dateiaktionen

`kontextmenue` baut das echte Kontextmenü des markierten Treffers oder der
Mehrfachauswahl auf, wartet auf notwendige Drive-Lookups und schließt es wieder.
`messwerte.eintraege` enthält rekursiv `text`, `aktiv`, `fett`, `tooltip`,
`trenner`, `untermenue`. Optional prüft `erwartet` die **vollständige oberste
Menüebene ohne Trenner** in exakter Reihenfolge. Untermenüs bleiben separat
aufgezeichnet. Beispiel: `{"aktion":"kontextmenue"}`. Für eine feste
Reihenfolge die Liste aus einem vorherigen Bericht übernehmen, etwa
`{"aktion":"kontextmenue","erwartet":["Öffnen","Herunterladen", "…"]}`,
wobei `…` durch die weiteren tatsächlichen Einträge ersetzt werden muss.

`aktion` benötigt `name` aus dieser Tabelle, optional `timeout_s` (Standard 120,
maximal 3600), `ausfuehren` (Standard `false`) und eine eindeutige `treffer`-Referenz. Die Aktion wird über den
wirklichen Menüeintrag beziehungsweise denselben Aktivierungs-Slot ausgelöst.
Nicht vorhandene oder deaktivierte Menüpunkte sind Fehler, kein stiller Ersatz.

| `name` | Wirkung und Beispiel |
| --- | --- |
| `oeffnen` | Standardprogramm, gegebenenfalls normale Ablage-Bereitstellung. `{"aktion":"aktion","name":"oeffnen"}`. |
| `herunterladen` | Kopie in den Berichtsordner, auch für Mehrfachauswahl. `{"aktion":"aktion","name":"herunterladen"}`. |
| `im_ordner_zeigen` | Explorer-Markierung der erreichbaren Auswahl. `{"aktion":"aktion","name":"im_ordner_zeigen"}`. |
| `in_file_station` | Echte File-Station-Adresse. `{"aktion":"aktion","name":"in_file_station"}`. |
| `in_drive` | Echte Drive-Adresse mit `file_id`, gegebenenfalls begrenzter Lookup. `{"aktion":"aktion","name":"in_drive"}`. |
| `im_browser_anzeigen` | Lokale/Ablage-Datei im Browser; nur unterstützte Dateitypen. `{"aktion":"aktion","name":"im_browser_anzeigen"}`. |
| `vorschau_laden` | Normaler Menüeintrag „Vorschau laden (…)“ einschließlich Bereitstellung und Bestätigung. `{"aktion":"aktion","name":"vorschau_laden"}`. Bei bereits lokal verfügbarer Datei fehlt dieser Menüeintrag; dann den bestehenden eigenständigen Vorschau-Schritt verwenden. |
| `doppelklick` | Aktivierung nach Einstellung, optional `taste: "umschalt"` (Browser) oder `"strg"` (Öffnen). `{"aktion":"aktion","name":"doppelklick","taste":"umschalt"}`. |

Messwerte jeder Dateiaktion:

- `weg`: `lokal`, `smb`, `ablage`, `download` oder `browser`, bei reiner
  Ordnernavigation gegebenenfalls `null`.
- `ziel`: vollständige erzeugte URL oder lokaler Pfad, keine abgeschnittene
  Anzeige. `%20` und `file_id` sind dadurch prüfbar. Geheimnisse werden geschwärzt.
- `oeffnungen`: alle abgefangenen beziehungsweise ausgeführten Ziele mit Art,
  Schrittnummer und `ausgefuehrt`; auch im Berichtkopf als `externe_aktionen`.
- `explorer_dateien`: alle zur Markierung übergebenen Dateipfade.
- `heruntergeladen`: nur die in diesem Schritt neu erzeugten Downloads mit
  `name`, `groesse` in Bytes und `sha256`.
- `bestaetigung`: ob ein Bestätigungsdialog erschien; `dialoge` nennt die
  automatisch beantworteten Dialoge. Unterhalb einer gespeicherten Freigrenze
  ist `bestaetigung` korrekt `false`.
- `statuszeile`: Ergebnistext der normalen Dateiaktion.

Echte Öffnung ausdrücklich einschalten:
`{"aktion":"aktion","name":"im_ordner_zeigen","ausfuehren":true}`.
Dies kann externe Programme öffnen und ist für die lokale Windows-Abnahme gedacht.

Der bestehende **eigenständige** Schritt `{"aktion":"vorschau_laden"}` bleibt
erhalten. Er liest die markierte Datei für die integrierte Vorschau, optional
mit `timeout_s`; die vorhandenen Größen- und Pfadprüfungen gelten. Eine bloße
Metadatenmeldung ohne Text, Bild oder PDF gilt nicht als geladene Vorschau.

## Filterdialoge und Ansichten

| Aktion | Parameter, Messwerte und Beispiel |
| --- | --- |
| `filterauswahl` | `suchtext` optional leer; optional `waehle`: Feldkennung oder sichtbarer Feldname. Öffnet „+ Filter“ und setzt das Suchfeld. `eintraege` protokolliert Reihenfolge, `gruppe`, `text`, `feld`, `synonym_hinweis`, `hinweis`; `scrollbalken` misst den sichtbaren vertikalen Balken. Mit `waehle` wird der Treffer per Enter gewählt, `filterdialog` misst Feld, Vergleich, Klartextwert und Wertfeldtyp; der echte Dialog wird abgebrochen. Beispiel: `{"aktion":"filterauswahl","suchtext":"format","waehle":"SYNOMDExtension"}`. |
| `alle_filter` | Öffnet „Alle NAS-Filter“ und schließt mit Abbrechen. `zeilen`: alle aktuell angelegten Zeilen mit Feld, Vergleich, Klartextwert, Hinweisen, `gruppierbar`, Widget-`rechtecke`, `ueberlappung`, `abgeschnitten`. `klartext` ist die echte Zeile „Gesucht wird mit …“. Beispiel: `{"aktion":"alle_filter"}`. Scrollbedingt außerhalb des Dialogs liegende Zeilen werden als abgeschnitten protokolliert; dies ist noch kein Layoutfehler. |
| `ansicht` | `wert`: `details`, `fundstellen`, `kacheln_mittel`, `kacheln_gross`; verwendet denselben Ansichts-Slot wie das Menü. Messwert `ansicht` ist der tatsächliche interne Modus. Beispiel: `{"aktion":"ansicht","wert":"kacheln_gross"}`. |
| `scrollen` | `richtung`: `runter`/`hoch`, `seiten`: 1 bis 50, `warten_ms`: 0 bis 10000, Standard 200 pro Seite. Bewegt den echten Scrollbalken. `zaehler` enthält die Differenzen für `nas_thumbnail`, `drive_get_thumbnail`, `windows_miniatur`, `pdf_renderer`, `cache_speicher`, `cache_datentraeger`, `bild_vor_ersatz_geleert`, `kachel_erstmals_sichtbar`, `lokale_kachel_anfrage`, `kachel_anfrage`; außerdem `wiederholte_kachelanfragen`, `kacheln_ohne_bild`, `ausstehende_miniaturen`. Wiederholungen beziehen zuvor im selben Lauf angefragte Kacheln ein. Beispiel: `{"aktion":"scrollen","richtung":"runter","seiten":3,"warten_ms":400}`. |
| `pdf_suche` | `wort`, optional `weiter`/`zurueck`: jeweils 0 bis 1000 Sprünge, `timeout_s` Standard 120. Benötigt ein geladenes PDF. Bedient das Suchfeld und die Vor-/Zurück-Schaltflächen. Die öffentliche Qt-Suchfunktion wird seitenweise vervollständigt, während Qt-Ereignisse weiterlaufen. `spruenge` enthält Startposition und jeden Sprung mit `zaehler`, `seite` (ab 1), Dokument-`rechteck`, `sichtbar` (vollständig im Vorschau-Viewport), `zoom` als Faktor. Ohne Fundstelle sind Seite/Rechteck `null`, sichtbar `false`. Beispiel: `{"aktion":"pdf_suche","wort":"Beispiel","weiter":2,"zurueck":1}`. |
| `spalten` | `spalten`: sichtbare Indizes, Kopftexte, Breiten und `kopf_vollstaendig_lesbar` anhand der wirklichen Header-Größenhinweise; außerdem `horizontaler_scrollbalken`, `tabellenbreite` des Viewports. Beispiel: `{"aktion":"spalten"}`. |
| `fenster` | `fenster`: aktuell sichtbare Top-Level-Fenster; `erschienene_fenster`: seit Laufbeginn erfasste Fenster, auch kurze Anzeigen bereits beobachteter Fenster. Je Fenster Titel, Modalität, Besitzer, Geometrie; unter Windows nativer Stil `windows_stil`, `besitzer_vorhanden` und `eigener_taskleisteneintrag`. Auf anderen Plattformen bleiben native Werte `null`. Beispiel: `{"aktion":"fenster"}`. |
| `screenshot` | PNG nur des App-Fensters, `name` als einfacher Dateiname ohne Verzeichnisse; steht zusätzlich unter `schritte[].screenshot`. Beispiel: `{"aktion":"screenshot","name":"01-app"}`. |
| `bildschirmfoto` | PNG des gesamten Desktops über alle Monitore mit virtueller Bildschirmgeometrie. `name`: einfacher Dateiname. Messwerte `bildschirmfoto`, `bildschirme`. Fehlende Berechtigung zur Bildschirmaufnahme ist ein Fehler. Beispiel: `{"aktion":"bildschirmfoto","name":"02-desktop"}`. |

Die Thumbnail-Zähler zählen **Aufrufversuche**, keine Erfolgsgarantie.
Speichertreffer entstehen auch beim Zeichnen und bei Sichtbarkeitsprüfungen.
`bild_vor_ersatz_geleert` zählt einen Wechsel von vorhandenem Bild zu fehlendem
Bild beim tatsächlichen Delegate-Zeichnen derselben Kachel. Das misst eine
mögliche Flackerursache, keine Dauer weißer Frames. Kalter und warmer Cache
bleiben unterscheidbar; der Testlauf leert den normalen Miniaturcache nicht.
Für die zweite Scrollrunde dieselben Ansichten und dieselbe Suchmenge verwenden.

## Einstellungen und Ablage

`einstellung` benötigt `schluessel` und `wert`. Freigegeben sind
`include_drive_shared`, `load_step` (0 = alles), `result_memory_mb`, `page_size`,
`preview_default`, `default_zoom`, `result_view`, `info_visible`,
`preview_information`, `timeout_seconds`, `doubleclick_action`, `hide_recycle`,
`preview_visible`, `expand_default`, `remember_related_choices`, `sections`,
die Größengrenzen der Vorschau, `download_cache_mb` und `download_keep_days`.
`preload_results`, `cache_limit` und `drive_max_hits` entfallen (Abnahme L, N Punkt 5). Die Konfiguration validiert die Werte wie im Einstellungsdialog.
`result_view`: `compact`, `snippets`, `tiles_medium`, `tiles_large`.
`doubleclick_action`: `open`, `preview`, `download`, `browser`.
`hide_recycle`: echtes JSON-Boolean für den lokalen Ergebnisfilter
`exclude_recycle`; verändert die NAS-Suche nicht.

Beispiele: `{"aktion":"einstellung","schluessel":"doubleclick_action","wert":"preview"}`
und `{"aktion":"einstellung","schluessel":"hide_recycle","wert":false}`.

`ablage` verwendet `vorgang: "liste"` oder `"leeren"`. Der Unterbefehl heißt
bewusst `vorgang`, weil der JSON-Schlüssel `aktion` bereits den Schritttyp
`ablage` bezeichnet. Die echten Aktionen des Ablagefensters werden verwendet.
`messwerte.eintraege` enthält Name, Quelle, Größe und `geladen_am` als Unixzeit.

```json
{"aktion":"ablage","vorgang":"liste"}
```

Leeren entfernt lokale Kopien aus der normalen Ablage, **keine NAS-Originale**.
Nur nach ausdrücklicher Bestätigung im Plan zulässig:

```json
{"aktion":"ablage","vorgang":"leeren","bestaetigt":true}
```

Der Bericht enthält zusätzlich `vorher`. Bei gesperrten Kopien zeigt die Liste
die verbliebenen Einträge, statt ein vollständiges Leeren zu behaupten.

## Prüfungen und Bericht

`pruefe` akzeptiert eine oder mehrere Bedingungen:

- `abschnitte`: Anzahl für `universal` und/oder `drive`, nach Ergebnisfiltern,
  unabhängig vom bloßen Einklappen.
- `name_enthaelt`: Teil eines tatsächlich gefilterten Dateinamens.
- `status_enthaelt`: Teil einer aktuellen Statuszeile.
- `oeffnen_ueber_enthaelt`: Teil des angezeigten Öffnungswegs der markierten Zeile.
- `groesse_text`: exakt angezeigter Größentext der markierten Zeile.
- `nas_aufruf_anzahl`: `api`, `methode`, `vergleich` (`gleich`, `hoechstens`,
  `mindestens`) und nicht negativer ganzzahliger `wert`. Zählt abgeschlossene
  Aufrufe seit dem vorigen `pruefe`, beim ersten seit Laufbeginn. Jeder
  `pruefe`-Schritt setzt diesen Bezugspunkt neu, auch wenn er fehlschlägt.

```json
{
  "aktion":"pruefe",
  "nas_aufruf_anzahl":{
    "api":"SYNO.SynologyDrive.Files",
    "methode":"search",
    "vergleich":"hoechstens",
    "wert":0
  }
}
```

`bericht.json` enthält Anwendungsversion, Windows-Version, Betriebssystem,
Bildschirmgrößen/Skalierung/DPI, Schriftgröße und eine feste Liste unkritischer
Einstellungen. Je Schritt: Parameter, ok/Fehler, Dauer und `messwerte`.
Allgemeine Messwerte (Abschnittszahlen, geladene Treffer, Statuszeilen,
Vorschauart) bleiben bei jedem Schritt erhalten. Aktionsmesswerte stehen daneben.
NAS-Aufrufe enthalten API, Methode, DSM-Code, HTTP-Status, Dauer und `schritt`.
Seit Auftrag 44 N steht bei jedem Aufruf `verbindung` mit `art` („neu“ oder „gehalten“),
`aufbau_ms` (Zeit bis die Anfrage gesendet werden kann) und `neu_gesendet`, wenn eine gehaltene
Verbindung geschlossen war und die lesende Anfrage einmal über eine neue ging.
`netzwerk_verbindungen` fasst das je Art zusammen (`anzahl`, `aufbau_ms_summe`, `aufbau_ms_mittel`);
damit lassen sich Läufe vor und nach N vergleichen (vorher fehlt das Feld).
Worker behalten die beim Start zugeordnete Schrittnummer, auch wenn sie später
enden. Ausnahmen enthalten bereinigte Tracebacks. Der Fensterbeobachter erfasst
Show-Ereignisse an bekannten Top-Level-Fenstern. Neue Fenster entdeckt er bei
Fokuswechseln, beim Blick in den Fensterbericht und durch eine Abfrage alle 50 ms.
Ein neues Fenster, das ohne Fokuswechsel zwischen zwei Abfragen auf- und wieder
zugeht, kann im `fensterverlauf` fehlen.

Während der Zeichenmessung (`zeichnen`) machen Qt-Warnungen von
`QBackingStore::endPaint` über einen aktiven Painter den Schritt rot.
Der Schrittbericht enthält die Anzahl unter `qt_end_paint_warnungen`.

SID, SynoToken, Passwort, OTP, Gerätekennung und Authentifizierungs-Header werden
nicht als Parameter gespeichert. Bekannte Geheimniswerte werden auch aus
Zieladressen und Fehlertexten entfernt. Private Dateinamen, vollständige Pfade,
Suchbegriffe und Dokumentinhalte können im **lokalen Bericht und Screenshot**
erscheinen, jedoch nicht im Diagnose-Log. Ein Bildschirmfoto erfasst ausdrücklich
auch andere geöffnete Programme. Berichte werden niemals automatisch hochgeladen.
Vor Weitergabe prüfen und bei Bedarf lokale Dateien anonymisieren.

Suchverlauf, Rechtschreibvorschläge, Keep-alive und Updateprüfung werden im
CLI-Testlauf nicht automatisch gestartet oder gespeichert. Die Oberfläche bleibt
während NAS-Anfragen bedienbar. „Testlauf abbrechen“ bricht kontrolliert ab;
eine laufende HTTPS-Abfrage endet mit ihrem Netzwerk-Timeout.
Exitcode `0`: bestanden; `1`: fehlgeschlagen, abgebrochen oder keine nutzbare
Sitzung. Bei Sitzungsablauf erscheint „Sitzung abgelaufen, neu anmelden“.
Auch bei ungültiger JSON-Datei entsteht ein Fehlerbericht, sofern der Ordner
beschreibbar ist.

## Was der Testlauf nicht prüft

- Sichtbares Flackern und die Dauer weißer Frames benötigen weiterhin eine
  Bildschirmaufnahme. Der Delegate-Zähler misst nur Bildverlust beim Zeichnen.
- Ohne `ausfuehren` wird nur die Adresse beziehungsweise Pfadliste geprüft,
  nicht echtes Explorer-/Browser-Verhalten, Dateiverknüpfungen oder Auswahl
  in einem externen Programm. Auch mit `ausfuehren` bestätigt der Rekorder nur
  die Übergabe; das externe Fenster ist anschließend lokal zu prüfen.
- Taskleisten-Vorschaubilder und Darstellung der nativen Windows-Taskleiste
  benötigen eine Windows-Abnahme. Das Stilbit-/Besitzerprotokoll ist ein
  technischer Hinweis und kein Bildschirmnachweis.
- Offscreen-Tests ersetzen keine reale NAS-Abnahme für Rechte, Laufzeiten,
  Drive-Bereitstellung und konkrete PDF-/Bilddateien. Eine bildlose Kachel
  während noch laufender Anfragen ist nicht automatisch ein Cachefehler.

## Lokale Regression

```sh
QT_QPA_PLATFORM=offscreen QT_STYLE_OVERRIDE=Fusion python -m unittest tests.test_testlauf tests.test_testlauf_erweiterung -v
QT_QPA_PLATFORM=offscreen QT_STYLE_OVERRIDE=Fusion python scripts/run_test_modules.py
```

Der Modul-Runner zeigt standardmäßig pro erfolgreichem Modul nur eine Zeile
mit Dauer und Testzahl. Bei Fehlern oder Zeitüberschreitungen folgt die volle
Modulausgabe; GitHub-Fehlerannotation und Abschlussliste bleiben erhalten.
`SDS_TEST_VERBOSE=1` stellt die ausführliche Ausgabe mit Modulüberschriften
wieder her. Die Gesamtdauer steht vor der unveränderten `Modules:`-Zeile.

Die Tests bedienen echte Qt-Widgets und verwenden Fake-Transporte. Sie prüfen
Planvalidierung, Auswahl, Menüreihenfolge, Filterdialoge, Öffnungsrekorder,
Downloads/Hash/Ablage, PDF-Fundstellen, Miniaturzähler, kurz gezeigte Fenster,
Aufrufzählung und die vorhandenen CLI-Exitcodes samt Fehler-/Tokenbereinigung.
Keine echte Windows-/NAS-Ausführung wird damit behauptet.


## Präzisierungen ab 0.27.1

Gezielte Vorlagen: Abnahme 0.27.1. Fünf kleine Pläne unter
[beispiele/abnahme-0271/](beispiele/abnahme-0271/) trennen Vorschau, Kennzeichnungen,
Miniaturen, Speicherstatus und den ausdrücklich erlaubten Desktopnachweis.
Die synthetischen Namen müssen lokal zu den vorbereiteten Testdateien passen.
Es wird keine Datei auf dem NAS erstellt oder geändert.

Eine absichtlich nicht übertragbare Drive-Bedingung kann ausdrücklich negativ
abgenommen werden. Diese Form wartet auf das Ende der laufenden Aufträge und
verlangt einen tatsächlich unvollständigen Zustand mit passendem Grund:

```json
{"aktion":"warten_bis","zustand":"unvollstaendig","grund_enthaelt":"gibt es in Drive nicht","timeout_s":600}
```

`fertig` bleibt streng: ein unvollständiger Abruf ist ein Fehler. `grund_enthaelt`
ist nur für `unvollstaendig` erlaubt; `treffer_mindestens` darf dabei nicht stehen.
Eine vollständige Suche erfüllt die negative Erwartung ebenfalls nicht.
Als erlaubter UND-Ausdruck dient etwa `Synthetisch AND Dokument`; eine Jahreszahl
ist wegen der separaten Datumsumschreibung kein geeigneter Ersatz.

Gleichnamige Treffer werden je Aktion eindeutig gewählt:

```json
{"aktion":"aktion","name":"oeffnen","treffer":{"name":"Synthetisch PDF.pdf","quelle":"drive","ordner_enthaelt":"/shared-with-me/Synthetisch"}}
```

Für Mehrfachauswahl steht dieselbe Referenzform als Liste unter `treffer` zur
Verfügung. Sie ersetzt dann `namen`. Bei verlorener Auswahl darf der Testlauf
nur die gesicherten vollständigen Identitäten derselben Suchgeneration
wiederherstellen. Mehrdeutige Treffer werden abgewiesen. Hintergrund-Pagination
bewahrt die Auswahl anhand Quelle, vollständigem Share-Pfad und Dokumentkennung.

`vorschau_laden` nutzt denselben Bereitstellungsweg wie die Bedienoberfläche.
Erfolg verlangt `vorschauzustand: geladen` und einen bereiten Text-, Bild- oder
PDF-Inhalt. `vorschau_details` enthält die anonymisierten Schlüssel `auswahl` und
`angefragt`, `cache_status`, `widget`, `zustand` sowie bei Fehler den bereinigten
Fehlertext. `cached` bezeichnet die geprüfte App-Ablage; andere Zustände weisen
lokale Daten oder Platzhalter aus. Der technische `ui_verlauf` nennt zusätzlich
Auftrag, Auswahlwechsel, Bereitstellungsweg und Widgetwechsel. Hashschlüssel
sind nur Korrelationswerte, keine exportierten Dateikennungen.

Bei Doppelklick ist `ereignisziel` die wirksame Einstellung einschließlich
Strg/Umschalt. Interne Vorschau und Herunterladen benötigen kein externes
Browser-/Explorer-Ereignis. Geprüft werden tatsächlicher Dokumentinhalt oder
eine neue Datei im Downloads-Unterordner. Ein bereits gesetzter Bool allein
bestätigt keine erfolgreiche Vorschau.

Die Desktopaufnahme kann unter Windows auf den Vordergrund warten:

```json
{"aktion":"bildschirmfoto","name":"file-station","vordergrund":"browser","fokussieren":true,"timeout_s":30}
```

Erlaubt sind `browser`, `explorer`, `app`. Browser werden über Fensterklasse
**und** bekannten Prozessnamen erkannt; eine Chromium-Fensterklasse allein
reicht nicht. `app` muss zum eigenen Prozess gehören. Eine Fokusanforderung
wird einmal versucht, danach wird bis zum Timeout auf den bestätigten
Vordergrund gewartet. Der Nachweis bestätigt den Fenstertyp, weder den richtigen
Browser-Tab noch die File-Station-Dateimarkierung. Deshalb bleibt
`file_station_markierung_bestaetigt` ausdrücklich `false`; das Bild ist manuell
zu beurteilen. Ohne Windows wird diese Zusatzprüfung klar abgewiesen.

`netzwerk_zeitgruppen` fasst Aufrufanzahl und Summen der HTTP-Dauern für Suche,
Miniaturen und Metadaten zusammen. Parallel laufende Dauern sind **keine**
Wandzeit. `ui_zeitgruppen` misst die kumulierte Wanddauer der UI-Abschlusscallbacks
für Finder, Drive und Miniaturen; sie ist keine CPU-Auslastungsmessung. Die
Schrittdauer bleibt die tatsächliche verstrichene Zeit einschließlich Warten.
Suchstatus und ausstehende Miniaturen bleiben getrennte Messwerte.

`kachel_erstmals_sichtbar` zählt neu sichtbare Schlüssel unabhängig vom Cache,
`lokale_kachel_anfrage` lokale Erzeugungsversuche und `kachel_anfrage`
NAS-Erzeugungsversuche nach verfehltem Cache. `wiederholte_kachelanfragen` zählt
identische NAS-Schlüssel erneut, auch über Schrittgrenzen hinweg. Ein neuer
Dateistand oder eine andere Quelle hat einen anderen Schlüssel. Das erneute
Zeichnen aus dem Cache ist keine NAS-Anfrage. API-Metadaten werden begrenzt und
thread-sicher pro Dienst/Sitzung geteilt. Bereits laufende Miniaturanfragen
werden durch Scrollen oder Größenwechsel nicht erneut gestartet.

`speicherstatus` enthält für ausgewählte Treffer Quelle, Pfadtyp, konfigurierte
Drive-Zuordnung, tatsächliche OS-Attribute soweit vorhanden, lokalen Inhalt,
Online-Merkmal, Pin-Strategie, Pin-Nachweis, exakte Asset-ID und technischen
Grund. Fehlender Nachweis ist kein Online- oder Anheftungsnachweis. Vollgrün
verlangt bestätigte Strategie, Drive-Zuordnung und widerspruchsfreie PINNED-
Attribute. Der alte `local_fallback` bleibt lesbar, erzeugt aber nur die grüne
Kontur für lokale Daten. Die fünf SVGs aus 0.27.0 bleiben unverändert.


## Speicherstatus und Herkunft ab 0.27.2

Die Speicherstatusregel aus dem vorigen historischen Abschnitt ist durch
Auftrag 12/Anhang 11 ersetzt. Vollgrün kann die **optische**
lokale Fallback-Darstellung sein; `pin_proven` bleibt dann `false`. Nur ein
nachgewiesener Cloud-Pin mit Drive-Zuordnung heißt „Dauerhaft lokal“.
Ein lesbarer API-Treffer ohne bevorzugten lokalen Weg hat die eigene Semantik
`nas_only`, Asset `online_cloud`, Text „Nur über NAS erreichbar“ und
`online_placeholder=false`. Das ist kein erfundener Windows-Platzhalter.

`speicherstatus` enthält zusätzlich fachlichen Zustand, Status-/Asset-ID,
Sync-Kontext, Methode, native Reparse-/Cloud-Werte, aktuelle logische und lokale
Datenmenge und PinState. Fehlgeschlagene oder widersprüchliche Belege sind
sichtbar unbestimmt. Die Oberfläche liest beim Zeichnen keine Dateimetadaten.
`ui_verlauf` kann blockierte Tooltips mit technischen Flächennamen und
Widget-Klasse nennen, enthält aber keinen Tooltip-Text.

`laufzeit` protokolliert die geladene Anwendungsversion, Herkunft
(Git-Arbeitsbaum/Python-Quellcode/gepackt) und soweit ermittelbar den Git-Commit.
Lokale Änderungen werden dadurch **nicht geprüft**. Eine andere Version oder
ein fehlender Herkunftsnachweis darf nicht als Abnahme von 0.27.2 ausgegeben
werden. Es werden weder Prozess-IDs noch ausführbare Pfade exportiert.
Zwei kleine schema-geprüfte [Pläne](beispiele/nacharbeit-0272/) und genaue
Windows-Vorbedingungen stehen in der Nacharbeit.


Die Statusvorlage schaltet die Dokumentvorschau mit
`{"aktion":"einstellung","schluessel":"preview_visible","wert":false}`
aus. Das bedient den vorhandenen Vorschau-Schalter und ist keine neue
Synology-/Synchronisations-Einstellung. So kann eine Metadatenabnahme Treffer
wählen, ohne dadurch automatisch lokale Dokumentinhalte zu laden. Die
expliziten Vorschau-Schritte bleiben getrennt.

### Oberflächenprüfung ab 0.39.12

`{"aktion":"oberflaeche","bereich":"suchhilfe"}` öffnet die echte Suchhilfe,
misst Inhalt, Kopf/Fuß, Popup und Bildlauf und speichert ein Bild. Weitere
Bereiche: `verfuegbarkeit`, `dateiinformationen`, `trennleiste`, `speicherorte`,
`speicherort`, `netzwerkfreigaben`, `diagnose`.

- `verfuegbarkeit`: optionale `werte` als Liste der Zustandskennungen;
  `entfernen: true` prüft das × des gemeinsamen Chips. Gemessen werden Chip,
  geöffneter Seitenleistenabschnitt, Suchfeld, Suchhilfe und Fortschritt.
- `dateiinformationen`: Rechtecke aller sichtbaren Zeilen, Überlappungen,
  vollständige Zeilenhöhe und Abstand im Seitenfeld; Fehler lassen den Schritt scheitern.
- `trennleiste`: vier Bewegungen mit je 180 ms Pause, Bilder und Zeilenrechtecke
  nach jedem Schritt. Widget-Zeichnen bleibt eingeschaltet. `splitter_drag`
  nennt Liste, PDF/Vorschau, Informationen, Werkzeugleiste und übrige Köpfe.
- `speicherort` und `netzwerkfreigaben`: optional `nas_ordner`, sonst der
  Ordner des markierten Treffers. Öffnet B/C, liest Windows-Zustände und
  misst Texte, Vorbelegung, Baumhöhe beziehungsweise Laufwerksliste. Schließt
  anschließend ohne Speichern. Keine Verbindung wird angelegt oder getrennt.
  Je Spalte stehen `breite`, `benoetigt` und `vollstaendig_lesbar` im Bericht,
  außerdem `waagerechte_bildlaufleiste`. Eine Bewegung der Trennleiste
  liefert `baum_vor_trennleiste`, `baumbreite` und `baum_waechst_mit`.
  `speicherort` wartet auch auf die verzögerte Pfadprüfung und nennt
  `erreichbar` und `uebernehmen_aktiv`. Mit
  `"zugriffsart":"netzwerkfreigabe"` wählt der Schritt ausdrücklich SMB;
  ein fehlender Netzwerkpfad oder eine erfolglose Prüfung lässt ihn scheitern.
  Für beide Bereiche schließt `"abbruch":true` den Dialog mit ausstehender
  Prüfung. Der Schritt wartet auf deren Ende und meldet
  `abgebrochene_pruefungen` und `abbruch_ohne_fehler`; dabei wird kein Bild
  des geschlossenen Dialogs gespeichert.
- `speicherorte` öffnet A; `diagnose` öffnet die Diagnose und betätigt
  „Ordner öffnen“. Externe Wirkung wird wie bei `aktion` aufgezeichnet.
  Diese Prüfung gibt keine externe Ausführung frei.

Jeder Bereich ohne Abbruchprüfung speichert ein Bild; `timeout_s` begrenzt das Warten (Standard
30 s). `vorschau_laden` wartet nun auf ein gezeichnetes Seitenbild und nennt
`erstes_seitenbild_gezeichnet`. `scrollen` zählt zusätzlich
`miniatur_nicht_verfuegbar_404` und `miniaturen_mit_platzhalter`.
Alle Schritte enthalten `diagnose_ereignisse` und `oberflaechenfehler`:
zugelassene technische Felder, keine Anfrage- oder Antwortinhalte.
Windows-Verbindungen ändern, Adressentscheidungen speichern und Beenden
bleiben Handprüfungen mit Diagnoseereignissen. Die Bestätigung des Testlaufs
am Bildschirm bleibt erforderlich und wird von keiner Aktion beantwortet.

## Ergebnisabschnitte und Protokoll prüfen (0.39.13)

`{"aktion":"abschnitt","quelle":"universal","zustand":"aus"}` klappt
„Deine Dateien“ ein; `zustand:"ein"` klappt wieder auf. `quelle:"drive"`
bedient den Drive-Abschnitt. Die Kopfzeile muss in der Abschnittsansicht
vorhanden sein. Der Schritt betätigt den vorhandenen Klickweg und misst
`sichtbare_seite` (`liste`, `leerseite`, `startseite`), `kopfzeilen` mit Text
und Einklappzustand, `trefferfilter_kopf`, `treffer_nach_filtern` und
`dargestellte_treffer`. Einklappen darf die Filterzahl nicht ändern oder
vorhandene Treffer hinter der Leerseite verstecken. Eine neue Suche öffnet
die Abschnitte wieder. Das automatische Aufklappen beim Markieren eines
Treffers erscheint als `automatisch_aufgeklappte_abschnitte` im Bericht.

`{"aktion":"protokoll_pruefen","ereignisse":["ui_exception"],"hoechstens":0}`
prüft die Summe der angegebenen Diagnoseereignisse seit Laufbeginn.
`ereignis_anzahlen` enthält die Einzelzahlen, `ereignis_anzahl` ihre Summe.
Die Zählung gilt auch nach Erreichen der Grenze für ausführliche
Diagnoseeinträge. Überschreiten der Grenze lässt den Schritt scheitern.
Der Grundplan prüft nach dem Ziehen der Trennleiste und am Laufende.
`preview_menu_action_removed` und `preview_menu_destroyed` nennen bei
entfernten Vorschau-Menüaktionen beziehungsweise einem gelöschten Popup
das betroffene Kommando und Aufrufstellen ohne Pfade oder Dokumentdaten.

Einrichtungshilfe (Auftrag 22): `{"aktion":"oberflaeche","bereich":"einrichtungshilfe","schritt":1}`
öffnet über den Hilfe-Aufruf das echte Fenster; `schritt` ist eine ganze Zahl von
1 bis 5. Erfasst Fenstergröße, Schrittliste samt Erledigung/Optionalität und
Anklickbarkeit, sichtbare Felder, Knöpfe mit Sperrgrund, Programmbestand und
Vorauswahl, Bildlauf, Überlappung, Abschneiden, Dauer und Bild. Passwort und
Zwei-Faktor-Code werden ausschließlich als „gesetzt ja/nein“ ausgegeben. Die
Aktion prüft keine Verbindung, meldet sich nicht an, installiert nichts und
schließt ohne Speichern. Der Plan 0399 (Grundprüfung)
erreicht alle fünf Schritte und prüft anschließend auf `ui_exception`.

### Zusätzliche lesende Prüfaktionen (21m)

- `trefferfilter`: `abschnitt` = `dateityp`, `nas_ordner`, `verfuegbarkeit`
  oder `quelle`, `werte` = Liste der Schlüssel aus den geladenen Treffern
  (leer setzt den Abschnitt zurück). Meldet sichtbare Treffer, Chips, den
  Satz unter den Filtern und Zeilenhöhen/Zählerkanten sowie ein Bild.
- `suchhilfe`: `zustand` = `oeffnen` oder `schliessen`. Beim Öffnen:
  `search_help_geometry`, Inhaltshöhe, Bildlauf und Bild.
- `dialog`: `name` = `netzwerkfreigaben`, `speicherort_hinzufuegen` oder
  `speicherort_bearbeiten`; optional `nas_ordner` und `timeout_s`. Wartet auf
  Baum und Windows-Verbindungen, meldet Dauer, Baumzustände, Formularwerte
  bzw. Laufwerksbuchstaben und schließt mit Abbrechen. Bearbeiten benötigt
  einen passenden gespeicherten Speicherort. Es wird keine Verbindung angelegt.
- `trennleiste_ziehen`: `trennleiste` = `liste_vorschau`, `filter_liste`
  oder `vorschau_info`; `pixel` = Verschiebung (−2000 bis 2000, ohne 0),
  `schritte` = 2 bis 100, optional `pause_ms` (0 bis 10000, Standard 100).
  Meldet `splitter_drag`, Bilder während/nach dem Ziehen und Pixelgleichheit
  außerhalb der betroffenen Trennleistenfläche. Die Leiste muss sichtbar sein.
- `vorschau_layout`: `wert` = `rechts` oder `unten`, optional `reiter` =
  `dokument` oder `informationen`; meldet Sichtbarkeit und Bild.
- `office_folge`: `namen` = 1 bis 100 eindeutige Namen geladener Dateien,
  optional `pause_ms` und `timeout_s`; lädt nacheinander die Vorschauen und
  meldet `office_convert` und Dauer bis zur fertigen Ansicht je Datei.
- `beenden`: nur als letzte Aktion. Schließt über den normalen Schließweg.
  `close_step`/`close_timeout` werden auch während des Schließens sofort im
  Bericht unter `schliessen` gesichert. Der bisherige Wächter beendet
  das Programm nach acht Sekunden. Ist auch sein Python-Thread blockiert,
  schreibt der native Wächter nach zwölf Sekunden in
  `logs/close-haenger.txt`. Unter Linux beendet er dabei den Prozess.
  Unter 64-Bit-Windows beendet ein Betriebssystem-Zeitgeber den Prozess
  nach vierzehn Sekunden über `TerminateProcess`.

Rückfragen werden als `MessageDialog` erkannt: Nur die bekannten
Ladefragen der Datei-/Vorschauaktion werden bestätigt. „Adresse der NAS“
wird mit „Später“ beantwortet (`adressfrage` mit Text und Antwort).
Unerwartete Fragen werden abgelehnt und als Schrittfehler gemeldet. Nach
Fehlern schließt der Testlauf neu geöffnete Fenster samt Rückfragen vor dem
nächsten Schritt (`geschlossen_nach_fehler`). Die Einwilligungsfrage vor
Beginn bleibt unverändert und wird von keiner Aktion beantwortet.

### Oberflächenprüfung der Baukasten-Umstellung (21m)

`oberflaeche` erreicht zusätzlich diese Bereiche:

| `bereich` | Parameter | Erreichbare Ansicht |
| --- | --- | --- |
| `hauptfenster` | – | Suchleiste, Chips, Trefferfilter, Liste, Vorschau |
| `einstellungen` | `seite`: `connection`, `storage`, `search`, `files`, `processing`, `programs`, `diagnosis` | Normale Einstellungsseite, mit Öffnungsdauer; Abbrechen |
| `meine_suchen` | `reiter`: `gespeichert`, `verlauf` | Beide Reiter, Schließen ohne Änderung |
| `suchbedingungen` | – | Alle NAS-Filter, Bedienelemente und Zeilendaten |
| `fenster_pruefen` | `name`: `ocr_sprachmodelle`, `ocr_sprachen`, `ocr_ablage`, `abbyy`, `pdf_pruefung`, `lizenzen`, `nas_pruefung`, `aehnliche_begriffe`, `uebertragungen`, `laufwerkszuordnung` | Normale Fenster bzw. eingebettete Bereiche ihrer Einstellungsseite; keine Start-/Installations-/Speicherknöpfe werden ausgelöst |

`ablageformular: true` misst bei `fenster_pruefen` mit `name: "ocr_ablage"`
und bei `pdf_pruefung` mit Vorschau die geöffneten Ablageoptionen. Der Bericht
enthält `trennlinien` je Option (Sollwert 0) und prüft die Zeilenzuordnung der
Ordneraktion sowie der Ordnerstruktur. In der PDF-Prüfung werden interne und
externe OCR erfasst. `markierungskopf: true` misst dort den leeren Kopftext,
Tooltip, zugänglichen Namen, Spaltenbreite und das Rechteck des Kästchens.
Das Kästchen muss vollständig sichtbar sein (`gekuerzt: false`).

Alle `oberflaeche`-Bilder enthalten `bedienelemente`: Klasse, Objektname,
Text, Baukasten-Kennung (`kit` und `baustein`), Rechteck relativ zum
geprüften Bereich, `abgeschnitten`, `ueberlappung` (Indizes derselben Liste).
`fremde_bedienelemente` zählt sichtbare Bedienelemente ohne Baukasten-Kennung;
Sollwert 0. Verschachtelte Container gelten nicht als Überlappung.

Qt-interne Teile werden ausgenommen: Bildlaufleisten, Reiterleisten und
Kopfzeilen, deren interne Knöpfe sowie eingebettete Zahl-/Datumseditoren
und Popups/Editoren von `Choice`, Aktionsknöpfe innerhalb von `TextField`
sowie die internen Knöpfe einer `SegmentedGroup` oder eines `SplitButton`. Die zusammengesetzten
Bedienelemente selbst werden mit ihrer Baukasten-Kennung erfasst. Die umgebenden Baukasten-Bausteine werden
weiter erfasst. Normale Beschriftungen sind keine Bedienelemente.

Bei `oberflaeche`/`speicherort` wählt `nas_ordner: "verbunden"` den ersten
NAS-Ordner mit bestehender Windows-Verbindung. Ohne passende Verbindung
wird der Schritt als `uebersprungen` mit Grund gemeldet. Damit können die
Schritte 45 und 48 des Grundplans auf verschiedenen Rechnern laufen.

Auftrag 27: `oberflaeche` mit `bereich: "fenster_pruefen"` und
`name: "pdf_freigabe"` öffnet die ausgelagerte PDF-Freigabe mit synthetischen
Metadaten. Kein Dokument wird gelesen, kein Kennwort gesetzt und keine
Freigabe bestätigt. `office_folge` wartet vor jeder Vorschau auf den Abschluss
der Auswahl und eine stabile markierte Datei. Die Messung `ueberlappung`
berücksichtigt auch die Textrechtecke sichtbarer Beschriftungen.

Auftrag 28: `{"aktion":"oberflaeche","bereich":"trefferfilter"}` misst nach
abgeschlossener Suche die sichtbaren `CheckRow`-Zeilen je Abschnitt:
`kaestchen_x`, `zaehler_rechts`, `aktion_x`, `aktion_sichtbar`, `hoehe` und
`ueberschriften` (Panelkoordinaten). `spalten_buendig` prüft Zähler-/Aktionsspalte
der obersten Zeilen, `abschnitte_buendig` die Überschriften. Unterordner bleiben
absichtlich eingerückt. Abweichungen lassen den Schritt fehlschlagen; das Bild
steht im Bericht. Auch `trefferfilter` liefert diese Messwerte.

Auftrag 23 / 0.40.0:

- `{"aktion":"suche_abbrechen","timeout_s":60}` wartet zunächst auf Ruhe,
  startet die eingegebene Suche über die normale Suchschaltfläche und klickt
  sie unmittelbar erneut als „Abbrechen“. Gemessen werden `knopf_laufend`,
  `knopf_danach`, `abgebrochen`, `status`, `dauer_ms` und nach Ende aller
  Anfragen `verspaetete_treffer_verworfen`. Anschließend kann `suchen` die
  Wiederaufnahme prüfen. Keine Downloads oder OCR-Aufträge werden gestartet.
- `{"aktion":"oberflaeche","bereich":"trefferstatus"}` öffnet über „Details“
  den normalen Ergebnisdialog, misst Status-/Detailtexte, Knopf-/Textgeometrie,
  Fortschrittsbereich und Sichtbarkeit, speichert ein Bild und schließt ihn.
- Der gemeinsame Plan 0400 enthält Grund-
  und Einstellungsprüfung sowie Download einer synthetischen Referenz in den
  Berichtsordner, Ablageliste, Abbruch/Neustart, Phrase, Namensmuster und Foto.
  Die Zulassungsfrage beim Start bleibt unverändert und muss am Bildschirm
  bestätigt werden. Der Plan führt keine externen Öffnungen aus.
- Temporäre OCR-Verzeichnisse melden nach vergeblichem Aufräumen
  `private_temp_cleanup` mit `code: locked|failed`, Versuchszahl und Dauer;
  nach einem erfolgreichen Wiederholungsversuch `code: recovered`.
  Diese Diagnose ersetzt den fachlichen OCR-Status nicht. Im Testlauf werden
  solche Ereignisse wie die übrigen Diagnose-Ereignisse aufgezeichnet.

`einstellung` mit `schluessel: "expand_default"` und booleschem `wert` bedient
das Kästchen „Ähnliche Begriffe“, damit `0400.json` auch bei ausgeschalteter
Nutzervorgabe diesen Abschnitt erreicht. Kein Wörterbuch wird installiert.

Auftrag 29 (Handprüfung 0.40.0):

- `aktion` mit `name: "oeffnen"` oder `"doppelklick"` akzeptiert
  `erwarteter_weg: "file_station"|"abbrechen"`. File Station muss die
  aufgezeichnete URL des markierten Ordners sein; echte Ausführung ist für
  diese Prüfungen verboten. Abbrechen verlangt die neue Größenrückfrage und
  darf kein externes Öffnen oder Herunterladen bewirken.
- Die Rückfrage „Herunterladen und öffnen?“ wird stets mit Abbrechen
  geschlossen, auch bei einem Aufzeichnungsfehler. Der Bericht enthält
  `dialoge` (Text, Antwort), `rueckfrage_knoepfe`, `rueckfrage_bild` und
  `oeffnen_rueckfrage` (Anzahl, bekannte Bytes, unbekannte Größen, Grenze in MB).
  Die Zulassungsfrage beim Start bleibt unverändert.
- `oberflaeche`, `bereich: "fenster_pruefen"`, `name: "oeffnen_rueckfrage"`
  zeigt denselben Produktionsdialog mit synthetischen Metadaten, ohne NAS-
  Anfrage. Die Referenzgröße liegt über der aktuell eingestellten Grenze.
- `trefferfilter` unterstützt `zuruecksetzen: true` (normaler Rücksetzknopf)
  und `chips_leer: true` (verlangt leere Chips). Seine Zeilen enthalten
  `text` und `angekreuzt`, auch für „Papierkorb einblenden“. Das gespeicherte
  `exclude_recycle` und die Einstellung `hide_recycle` behalten ihre Bedeutung.
- Die zulässige Einstellung `open_download_confirm_mb` setzt nur für diesen
  Lauf die Rückfragegrenze. Vorgabe 50 MB, 0 bedeutet immer fragen.
- `dateiinformationen` wartet auf zwei unveränderte Geometrie-Takte vor Bild
  und Prüfung; `layout_stabil` und `layout_takte` stehen im Bericht.
- Gemeinsamer Plan: `tests/fixtures/pruefplaene/0400-handpruefung.json`.
  Vorbereitung der rein synthetischen NAS-Referenzen und native Explorer-
  Handprüfung beschreibt die Nacharbeit 0.40.0.


### Ladezeiten und Fenstergrößen (Auftrag 30)

`oberflaeche` unterstützt `"hoechstens_ms": 300`: geprüft wird ausschließlich
`oeffnen_ms` vom Beginn des Öffnens bis zum ersten Paint. Die eigentliche
Messung und das Bildschirmfoto zählen weiter separat zu `dauer_ms`.
`aufbau_ms` endet bei `show`, `nachladen_ms` nach dem Aufbau und den beim
Öffnen gestarteten Hintergrundprüfungen. `ui_open` schreibt dieselben Zeiten
mit dem Seiten-/Fensternamen ins Diagnoseprotokoll. Beim Nachladen erscheint
„Wird geprüft …“; die Seite meldet Fehler über die bestehenden Diagnoseereignisse.

Testlauf-Schritte warten seit der Runde nach 0461b (Punkt 7) über
`testlauf_wait.wait_ms` (eigene `QEventLoop` mit Timer) statt mit
`QTest.qWait`. `qWait` gibt die GIL kaum frei und bremste Hintergrund-Threads
(Laden der Treffer, Rechtschreibung) auf etwa ein Fünftel; Zeiten aus
Testläufen davor sind deshalb zu hoch. Ein Wächter-Test
(`tests/test_testlauf_wait.py`) verbietet `qWait(` in `document_search/`.

Der Hängerwächter läuft auch ohne Testlauf. `ui_stall` enthält Dauer und zwei
Stapelauszüge (höchstens zwölf Stellen, nur Dateiname:Funktion:Zeile).
Seit der Runde nach 0461 schreiben `ui_stall` (seit 0461b schon ab 200 ms,
also immer) und `ui_stall_ongoing` (ab 5 s, während des Hängers) zusätzlich
`thread_frames`: je anderem Thread eine Zeile „Kennung: drei Stellen“ wie
`ui_startup_stall`, ohne den Wächter selbst.

Plan `0500a-haenger-messung.json` (Auftrag 42 Q-a):

- `ui_stall` und `ui_startup_stall` führen `art`. `gil` bezeichnet einen
  verspäteten Wächter, `qt` einen Hänger an der nativen
  Ereignisschleife mit ausgebliebenem GUI-Takt und `python` einen
  abgetasteten Python-Aufruf. `gil_wait` erfasst eine Wächter-Verspätung
  über 100 ms mit der Dauer und den Stapeln der anderen Threads, höchstens
  einmal pro Sekunde.
- `qt_dispatch_cycle` protokolliert im Testlauf Abstände ab 100 ms zwischen
  `aboutToBlock` und `awake` des Qt-Dispatchers. `dispatch_from` und
  `dispatch_to` nennen die beiden Signale, `elapsed_ms` enthält den
  Abstand einschließlich möglicher Wartezeit. Für die Hängerbewertung
  gelten die Takte und Stapel des Wächters. Zeichenzeiten der Trefferliste
  kommen über `paintEvent` als `result_table_paint`.
- Nur für gezielte Fehlersuche lässt sich `SDS_QT_EREIGNISSE=1` vor dem
  Start setzen. Dann erfasst der globale Filter innerhalb und außerhalb
  des Testlaufs ab 50 ms `qt_ui_event` mit Ereignistyp (`kind`),
  Empfängerklasse (`widget`), `object_name` und Fenstertitel (`window`).
  Der Titel des Dialogs „Ordnerinhalt“ wird durch die feste Bezeichnung
  ersetzt. `ChildAdded`, `ChildPolished`, `Create`, `Polish` und
  `PolishRequest` werden von der Messung ausgenommen. PySide kann den
  Empfänger vor Eintritt in den Filter trotzdem als generisches QWidget
  erzeugen. Das kann beim Aufbau von Python-Widgets Signalverbindungen
  und damit Klicks stören. Für reguläre Testläufe die Variable weglassen.
  Im Bericht zeigt `qt_widgetmessung`, ob der Filter aktiv war.
- `haenger_art` hält für `dauer_ms` den GIL in einem Hintergrund-Thread
  (`fall: gil`), blockiert einen Qt-Timer (`fall: qt`) oder wartet in einer
  Python-Funktion (`fall: python`). Der Schritt prüft `art`, für den
  GIL-Fall den Halter in `gil_wait` (`halter_in_bericht`) und für Python die
  Funktion im Stapel (`rahmen_enthaelt`). `qt_ereignis: true` prüft den
  konkreten Timer bei eingeschalteter Widgetmessung. Der Bericht weist über
  `qt_ereignis_geprueft` aus, ob diese zusätzliche Prüfung lief.
- `echt_haenger` tippt `tippen` ins Suchfeld, startet die echte Suche
  und lädt bei `alle_seiten: true` alle Seiten. Danach wählt der Schritt
  über „Ansicht → Sortieren nach“ die Einträge in `sortieren`. Bei
  `bericht_haenger_nach_art: true` enthält der Bericht die Anzahl je Art,
  Stapel, `gil_wait` und Dispatcher-Zeiten. Widget-Zeiten kommen bei
  eingeschalteter Fehlersuche hinzu. In 0500a gilt für diese
  Messung keine Hängergrenze. In 0500b prüft `kein_haenger_python_ueber_ms`
  die Stellen in Suchleiste, Trefferfilter und Sortierung.
  `kein_haenger_import` prüft die Stapel des Hauptthreads auf
  `_find_and_load`. Nach dem ersten Anzeigen lädt ein Arbeiter die Module
  für die erste Suche und Vorschau nach der Ruhezeit der Netzlagenmessung.
  `suchleiste_neu_gemessen_hoechstens` begrenzt die Neumessungen während des
  Schritts. `kein_haenger_qt_an: {"update_load_controls": 100}` prüft
  Qt-Hänger an dieser Funktion in Millisekunden. Der Bericht enthält
  die Zahl der Neumessungen und die Qt-Hänger über der Grenze.
- `schliessen_unterprozess` startet ein eigenes Hauptfenster mit temporären
  Einstellungen. `karte_laedt` öffnet die native Windows-Karte mit
  synthetischen Treffern und schließt `schliessen_nach_kartenstart_ms`
  nach dem gemeldeten Kartenstart. Der Schritt prüft
  `prozess_endet_hoechstens_ms` und das Ausbleiben von `close-haenger.txt`.
  Ohne sichtbares Windows-Fenster überspringt der Schritt die Kartenprobe.
  `haupt_thread_blockiert` hält den GIL beim Schließen für `blockieren_s`,
  prüft `prozess_endet_hoechstens_s` und sucht
  `stapel_enthaelt_funktion` im Hauptthread-Stapel aus `close-haenger.txt`.
  Der Bericht nennt die Dauer ab Schließbeginn, den Exitcode und das
  Ergebnis der Dateiprüfung.
  Vor dem Aufräumen kopiert der Testlauf die vorhandenen Dateien
  `diagnostics.log`, `close-haenger.txt` und `stderr.txt` nach
  `schliessen_<fall>/` im Berichtsordner. Das gilt auch bei Fehler oder
  Abbruch. Beim Aufräumen beendet er den Prozessbaum und meldet übrig
  gebliebene Dateien unter `unterprozess_aufraeumreste`. Aufräumfehler stehen
  beim Schritt und der Plan folgt weiter `bei_fehler`.
  Schließt das Hauptfenster unerwartet, schreibt der Testlauf unter
  `unerwartetes_schliessen` das Qt-Ereignis, dessen Herkunft laut Qt,
  den Hauptthread-Stapel sowie den aktiven Schritt und schließt den Bericht ab.

`search_batch_ready` (je Block von 100 Treffern) nennt seit der Runde nach
0461b, wo die Zeit nach der Antwort der NAS liegt: `own_ms` (Treffer dem
Konto zuordnen), `route_ms` (Wege aller Treffer), `route_max_ms` (langsamster
Weg), `route_state` und `route_reason` des langsamsten Wegs (wie
`storage_route_summary`, kein Pfad), `route_part` und `route_part_ms` (sein
teuerster Unteraufruf: `freigabe_pruefen`, `laufwerkstyp`, `pfadpruefung`,
`drive_client`, `ablage` oder `einordnung`) und `route_parts` (alle
Unteraufrufe dieses Wegs in ms). Nur gemessen, nichts geändert.

Seit Punkt 5 der Runde nach 0461b prüft der Resolver die Wurzel eines
Laufwerks bzw. einer Freigabe einmal je Abruf (`freigabe_pruefen`). Ist sie
nicht erreichbar, schreibt er `storage_share_unreachable` (`freigabe`
„laufwerk“ oder „unc“, `letter`, `elapsed_ms`, kein Pfad), und die übrigen
Treffer dieser Freigabe bekommen ohne neuen Zugriff den Weg ohne Freigabe
(Browser bzw. Download). Neu geprüft wird bei der nächsten Suche (Seite 0)
und nach erfolgreichem „Verbinden“; dann bestimmt `storage_reroute` die Wege
der geladenen Treffer neu (`hits`, `count` = geänderte Wege). Die frühere native Ausgabe nach `ui-stall-stacks.log`
(`faulthandler.dump_traceback_later`) ist entfallen; sie las fremde Stapel
ohne Sperre und beendete das Programm.
`protokoll_pruefen` kann `ui_stall` wie jedes andere Ereignis zählen;
`"zuruecksetzen": true` startet vor dem Prüfblock einen neuen Zählabschnitt
für die angegebenen Ereignisse. Der abschließende Schritt ohne Zurücksetzen
prüft diesen Abschnitt.

```json
{"aktion":"fenstergroesse","fenster":"einstellungen","seite":"processing","breiten":[1200,900,760,640],"hoehen":[800,560]}
```

Die Aktion misst jede Kombination, speichert ein Bild
`<nr>-<fenster>-<breite>x<hoehe>.png` und stellt die ursprüngliche Größe wieder
her. Fenster: `hauptfenster`, `einstellungen` (mit `seite`), `speicherort`,
`netzwerkfreigaben`, `laufwerkszuordnung`, `pdf_pruefung`, `ocr_sprachen`,
`ocr_ablage`, `abbyy`, `lizenzen`. Die Messwerte enthalten angeforderte und
wirkliche Größe, `mindestgroesse`, `bildlauf_waagerecht`, `abgeschnitten`
(Name, gekürzter Text, Pixel) und `text_gekuerzt`. Inhalte, die sich regulär
in einem Bildlaufbereich erreichen lassen, gelten als erreichbar; fehlender
Bildlauf, Überdeckungen durch Geschwister und unbeabsichtigt gekürzte Labels
werden beanstandet. Unterhalb der Mindestgröße wird nur aufgezeichnet,
oberhalb führen Befunde zum Fehler. Alle Kombinationen bleiben im Bericht,
auch wenn eine davon fehlschlägt.

`{"aktion":"oberflaeche","bereich":"speicherort","ordnerklicks":3}` wählt
drei bereits geladene Ordner über den echten Baum aus. Keine Verbindung wird
angelegt oder getrennt. `groessenwechsel` enthält alle Änderungen nach dem
ersten Anzeigen (Breite/Höhe); erwartet werden null `breitenwechsel` und
höchstens ein `hoehenwechsel`. Mindestens zwei NAS-Ordner müssen lesbar sein.

Der Plan `tests/fixtures/pruefplaene/0400-handpruefung.json` enthält die
Öffnungsgrenzen, einen gesonderten Hänger-Prüfabschnitt sowie die Größenläufe.
Die Bildschirmbestätigung bleibt unverändert.
Bei `oberflaeche` → `einstellungen`, `seite: processing`, wird zusätzlich
auf Verbindung und zurück zur vorbereiteten Dokumentenverarbeitung gewechselt.
`klick_ms` misst bis zum ersten Paint der Seite; mehr als 150 ms ist ein Fehler.


### Nacharbeit Ladezeiten: zusätzliche Fensterprüfung

Jeder Schritt `oberflaeche` und jede Kombination von `fenstergroesse`
enthält `fremde_fenster`: sichtbare zusätzliche App-Fenster, die weder
Hauptfenster, geprüfte Dialoge noch Menüs, Tooltips oder Popups sind.
Aufgezeichnet werden nur Klasse, Titel, Breite und Höhe, keine Inhalte.
Eine nicht leere Liste ist ein Fehler.

Bei Einstellungsseiten wird außerdem `oberer_leerraum` in Pixeln gemessen:
vom oberen sichtbaren Seitenrand bis zum ersten sichtbaren Abschnitt oder seiner Überschrift.
Bei 1200 × 800 (oder größer) und maximiert sind mehr als 24 px ein Fehler.
`fenstergroesse` akzeptiert zusätzlich `"maximiert": true`; nach den
angegebenen Größen folgt eine maximierte Aufnahme. Danach werden Größe und
Fensterzustand wiederhergestellt. Der Plan `0400-handpruefung.json`
prüft dies für alle Einstellungsseiten (Schritte 169–175).

In einem per Teilergriff eingeklappten Bereich (0 bis zur bausteineigenen
Mindestgröße von 40 px) prüft die Geometriemessung keine Inhalte. Die
Kopfzeilen und Trefferzahlen verwenden bewusst kürzende Baukasten-Labels;
vollständige Beschriftungen bleiben über zugängliche Beschreibungen und
die bestehenden Detailaktionen verfügbar. Die Trefferanzeige behält ihre
bisherige Regel ohne Tooltip-Dump. Sichtbare, ausgeklappte Inhalte werden weiterhin geprüft.

Der Hängerwächter pausiert nur während eigener synchroner Bild-, Geometrie-
und Berichtsarbeit des Testlaufs. App-Aufbau und App-Ereignisse bleiben
überwacht; bestehende App-Hänger werden vor der Pause abgeschlossen. Eine
verschachtelte Pause wird auch bei Ausnahmen beendet. `protokoll_pruefen`
zählt App-Hänger; ausdrücklich mit `quelle: testlauf` markierte Hänger
zählen nicht dazu. Die Grenzwerte 300/250 ms bleiben bestehen.

### Ereignisfilter und ruhiger Aufbau (Auftrag 32)

`pruefe` mit `anwendungsfilter` prüft die Anzahl der an `QApplication`
installierten Python-Filter. Der Messwert steht in jedem Schritt. Der Wert
`1` in 0400-handpruefung Schritt 1 stammt aus der Zeit des globalen
Fensterbeobachters. Bei diesem Sollwert erwartet der Prüfschritt seit
Runde A2 im regulären Testlauf null Filter und bei eingeschalteter
Widgetmessung einen. Der Bericht nennt den Planwert und den geprüften
Sollwert.

`oberflaeche` / `einstellungen` erfasst die ersten drei sichtbaren Abschnitte
beim ersten Bild und eine Sekunde später (`abschnitte_erstes_bild`,
`abschnitte_nach_1s`). `verschiebung` ist der größte Unterschied ihrer x-/y-
Positionen; über 2 px gilt als Fehler. `inhalt_links` nennt die erste
Kartenkante; bei gleicher Fensterbreite und Schriftgröße müssen alle Seiten
übereinstimmen. Seiten erscheinen vollständig, der Dialog wird je Sitzung
wiederverwendet; ein verborgenes Gerüst wird nicht mehr sichtbar nachgeladen.

`vorschau_layout` akzeptiert zusätzlich `informationen: "beside" | "tabs" |
"auto"` und `breite` (320 bis 2000 px). Beispiel:
`{"aktion":"vorschau_layout","wert":"rechts","informationen":"tabs","breite":600}`.
Diese lesende Prüfung ändert keine gespeicherte Einstellung. Sie meldet
`reiter` als Liste der vorhandenen Reiter, `vorschaubreite` und
`abstand_oben` zwischen Werkzeugleiste und erstem Inhalt (höchstens 8 px).
Bei 600 px werden für `beside` keine Reiter, für `tabs` und `auto` jeweils
„Dokument“ und „Informationen“ erwartet. Die vorherige Anordnung und die
Breitenbegrenzung werden anschließend wiederhergestellt. Der ältere
Parameter `reiter` fordert für diesen Schritt ausdrücklich eine Reiteransicht an.

`protokoll_pruefen` unterstützt `erstes_bild_ms`, z. B.
`{"aktion":"protokoll_pruefen","ereignisse":["ui_stall"],"hoechstens":0,"erstes_bild_ms":300}`.
Die Grenze gilt für die aufgezeichneten `ui_open`-Ereignisse des Laufs.
Der gemeinsame Plan `tests/fixtures/pruefplaene/0400-handpruefung.json`
enthält diese Prüfung nach den Fenstergrößenläufen sowie die drei
Vorschauprüfungen und die Filterzählung als ersten Schritt.

### Nacharbeit zu Auftrag 33

- `oberflaeche` mit `bereich: "pdf_pruefung"` prüft bei 900 px die sichtbaren
  Spalten Markierung, Datei und Ordner. Mit `vorschau: true` erfasst der Schritt
  `ungezeichnet` als Anteil des Fensters in Prozent, `oberkanten` vor und nach
  Dateiauswahl sowie `verschiebung` des OCR-Kopfs im ersten Bild und nach 1 s.
  `vorschau_ueberstand_px` misst den Überstand der Vorschau über den rechten
  Rand des sichtbaren Bereichs. Der Sollwert ist 0.
  Mit `vorschau: false` misst er `vorschau_sichtbar` und `liste_breite` beim
  Ausblenden und nach dem Wiederherstellen. Die Beispieldatei und die
  Layout-Einstellungen für diese Prüfung liegen im Berichtordner.
- `oberflaeche` mit `bereich: "speicherpruefungen"` zählt in
  `speicherpruefungen` die Aufgaben beim Öffnen der Einstellungen und nach
  zwei Wechseln zu „Speicherorte“.
- `einstellung` mit `schluessel: "sections"` und einem booleschen `wert`
  ändert die Abschnittsansicht für den Testlauf. `oberflaeche` mit
  `bereich: "papierkorb"` prüft Zähler, Tooltip und Zuordnung der sichtbaren
  Papierkorb-Treffer. Fehlen solche Treffer in der NAS-Suche, meldet der Schritt
  `synthetische_treffer: true` und prüft mit Beispieldaten. `pruefe.abschnitte`
  versteht zusätzlich `papierkorb`.
- `oberflaeche` mit `bereich: "suchkopf"` prüft `suchkopf_hoehe` und
  `satz_zeilen` sowie die Ausrichtung neben den Suchfilterknöpfen.
  `gekuerzt: true` erwartet zwei Zeilen, Auslassungspunkte und einen Tooltip.
  Seit Teil R7 misst der Schritt die Zeile „Gesucht wird:“ (kit.WordLine):
  `satz_zeilen` (höchstens 2), `satz_zeilen_ungekuerzt` (gebrauchte Zeilen),
  `woerter`, `gekuerzt` (Tooltip mit dem ganzen Satz). Wörter werden nie
  gekürzt. Rot, wenn mehr als zwei Zeilen gebraucht werden und der Tooltip
  fehlt; `gekuerzt: true` erwartet zwei Zeilen und den Tooltip.
- `oberflaeche` mit `bereich: "speicherprotokoll"` prüft die
  Speicherweg-Zusammenfassungen und die Obergrenze je Vorgang für
  `storage_route`-Abweichungen.
- `protokoll_pruefen` akzeptiert `ab_ms`. Mit diesem Filter zählen nur
  Ereignisse mit einem numerischen `elapsed_ms` ab der angegebenen Dauer.
  Der Handprüfplan zählt `ui_stall` ab `1000` ms.

### Sortierung, Nachladen und Fenster-Vorbau (Auftrag 34)

- `sortieren` verwendet `spalte` (`name`, `datum`, `groesse`, `typ`,
  `relevanz`, `keine`) und `absteigend` (wahr oder falsch). `keine`
  verwendet die ursprüngliche Reihenfolge. Jeder Schritt meldet
  `abschnittskoepfe` und `sortierung`.
- Der Bericht hält Sortierung, Ansicht und Abschnittseinstellung im
  `ausgangszustand` fest. Der Lauf startet mit Standardsortierung,
  Listenansicht und der automatischen Abschnittseinstellung. Anschließend
  stellt er den Ausgangszustand wieder her.
- `pruefe` mit `sortierte_abschnitte` prüft die Reihenfolge der Treffer
  innerhalb der erwarteten Abschnitte (wahr) oder der flachen Liste (falsch).
  `nachgeladene_seiten_mindestens` verlangt seit dem letzten `suchen` die
  angegebene Zahl von eingefügten Seiten bei aktiver Sortierung und null
  `modell_resets_beim_nachladen`.
- `oberflaeche` für `einstellungen` wartet mit `vorbau_abwarten: true`
  höchstens 15 Sekunden vor dem Öffnen auf alle Seiten. Die Wartezeit
  erscheint als `vorbau_ms`. Der Standardwert ist falsch.
- `oberflaeche` für `pdf_pruefung` prüft die gespeicherte Vorschauwahl
  bereits im ersten Bild. `werkzeugleiste_menue` meldet, ob „Ansicht →
  Vorschau-Werkzeugleiste“ beim Öffnen aktiv ist.

### Sichtung 0.40.0

- `pruefe` mit `vorschau_kopf: true` erfasst an einer geladenen Datei im
  Hauptfenster die Kopfhöhe, die sichtbaren Symbole und die beiden linken
  Kanten. `oberflaeche` `pdf_pruefung` übernimmt eine synthetische PDF über
  denselben Ablauf wie „Mit OCR verarbeiten …“ und misst Auswahl, Markierung,
  Vorschauseiten und Dauer der Übergabe. Der Schritt vergleicht den Kopf
  nach Laden der PDF-Vorschau mit diesen Werten und misst die Oberkanten
  der drei Bereiche. Mit `unlesbarer_text: true` prüft er eine synthetische
  PDF ohne ToUnicode auf Dateiergebnis, Ergebnisfilter, Seitenzustand und
  Umfang der OCR. Wenn Tesseract mit englischem Sprachpaket und
  `textonly_pdf` verfügbar ist, prüft er auch Ergebnisreiter, Öffnen des
  eingeklappten Ergebnisabschnitts, Textmodus und sichtbaren OCR-Text.
  Der Schritt misst außerdem die Seitenzustände und OCR-Vorauswahl bei
  einem Bild im Seitenstrom, einer Grafikseite und einem Scan mit Kopfzeile.
  Er prüft Hinweise, Filter, XFA, PDF-Mappen und den unveränderten
  XML-Anhang der synthetischen OCR-Ergebnisdatei. Er prüft außerdem den
  Textabgleich an einer vertauschten Schrift und zusätzlichem Bildtext
  sowie Schätzung, Fortschritt und Abbruch der gründlichen Prüfung.
- `oberflaeche` mit `bereich: fenster_pruefen` und `name: pdf_freigabe`
  prüft die gemeinsame OCR-Rückfrage für unlesbaren Text und drei
  Schutzarten, den Abschnitt für Anhänge bei Originalersatz sowie die
  Vorauswahl „Textebene darüberlegen“.
- `oberflaeche` `suchkopf` vergleicht `suchkopf_hoehe` bei leerem und
  einzeiligem Suchsatz und prüft den unteren Rand mit `abstand_unten`.
- `oberflaeche` `fenster_pruefen` mit `name: einrichtungshilfe` meldet
  `schritt_zustaende` und die Zustandsgrundlage für Verbindung, Anmeldung,
  Speicherorte und ausgewählte Programme.
- `pruefe` mit `fehlende_endung` prüft nach einer Folgesuche, dass eine
  ausgewählte Endung mit null Treffern weiterhin wirkt und der zugehörige
  Haken sichtbar ist. Der Bericht enthält `filter_sichtbar`. Am Ende des
  Testlaufs werden lokale Trefferfilter zurückgesetzt.
- `oberflaeche` `hauptfenster` mit `menue_ansicht: true` und
  `oberflaeche` `pdf_pruefung` erfassen `menue_ansicht` mit Ebene,
  Eintragsart und Häkchen. `beenden` prüft auf Ausnahmen während des
  Schließens.

### Nachprüfung Auftrag 35

`pruefe` mit `trefferfilter_leer: true` kontrolliert den Anfangszustand
einschließlich des freien Endungsfelds. `trefferfilter` mit
`abschnitt: dateityp`, leerer `werte`-Liste und
`endung_eingeben: doc` tippt die Endung in das freie Feld. Der Bericht
enthält den Feldinhalt und die wirksamen Endungen nach der Entprellung.

### Nacharbeit 0.40.1

`pruefe` mit `start_ohne_suchhilfe: true` prüft den noch nicht gebauten
Suchhilfe-Dialog und zählt UI-Hänger ab 1000 ms seit dem Fensteraufbau.
`suchkopf` erfasst die Höhe sowie den oberen und unteren Rand.
`einstellung` setzt die Vorschau- und Öffnungsgrenzen in MB über
`preview_local_mb`, `preview_smb_mb`, `preview_online_mb` und
`open_download_confirm_mb`.

`nacharbeit_36` benötigt `fall`. Die Prüfdaten liegen im Berichtsordner.
Die Fälle `verfuegbarkeit` und `groessengrenzen` messen Statuswechsel,
Teilzustand, Neuanwendung und die vier Grenzwerte. Die Öffnen-Rückfrage
für den Drive-Platzhalter wird abgebrochen. `zwischenspeicher` und
`pdf_ordner` zeichnen die Ziele der Fensteraktionen auf. `ocr_fortsetzen`
prüft die verbliebene Warteschlange, den Ort der Zwischendatei, den
Schutz einer Sicherung und den Datei-, Seiten- und Gesamtfortschritt. `abbyy_zustaende` prüft die vier Dateizustände,
die Rückgabe-Anzeige und „Jetzt prüfen“. `programme` misst den
Programmzustand der Einrichtungshilfe bei synthetisch vorhandenen Programmen.

### Größengrenzen und Downloadfenster ab 0.41.0

- `pruefe` mit `vorschau_laden_sichtbar` misst Sichtbarkeit, Aktivierung und
  Text des Knopfes nach Ende der automatischen Vorschau.
- `nacharbeit_37_38` mit `fall: groessengrenzen` prüft die Einstellungsmatrix,
  die Sperre, die Vorgaben, den Statushinweis bei 80 ms und die Vorschau
  für Auf diesem PC, Netzwerkfreigabe und Nur online. Im Heimnetz prüft der
  Fall außerdem die Vorschau bei einer Öffnen-Grenze von 0 MB.
- `voller_zwischenspeicher` prüft in derselben Aktion die gemeinsame Rückfrage
  und ihren Abbruch an einer isolierten Ablage im Berichtsordner.
- `zwischenspeicher` prüft den Einstieg über die Einstellungen und das Menü
  „Datei“ sowie das Löschmenü, den Füllbalken und die Maximierung mit
  synthetischen Dateien im Berichtsordner.
- `downloads` prüft Spalten, Zeilenaktion, Sichtbarkeit von „Alle abbrechen“,
  Maximierung und Bereinigung nach Fensterschluss mit synthetischen Aufträgen.

`einstellung` kann die neun Werte aus der Tabelle und die Zwischenspeicherregeln
für die Dauer des Testlaufs ändern. Danach gelten wieder die Ausgangswerte.
Der CLI-Testlauf legt seine lokale Ablage im Berichtsordner an.

### Nacharbeit 0.41.1

`nacharbeit_41` prüft den TCP-Verbindungsaufbau und die Beschriftung des
Verbindungsknopfs mit `netzlage_tcp`. `suchverlauf_alt` prüft die Bereinigung
eines isolierten Altverlaufs sowie Enter im Suchfeld bei geöffneter Liste.
`vorschau_ohne_endung` prüft den auf 2 MB begrenzten Textanfang lokal und
über einen simulierten SMB-Zugriffsweg sowie den Hinweis für eine Binärdatei.
`pruefe` mit `vorschau_laden_oder_textanfang` akzeptiert bei Online-Text
den Textanfang oder den aktiven Ladeknopf, abhängig von der Range-Unterstützung.

### Wortformen

`wortformen_ohne_woerterbuch` prüft die produktive Wortformenfunktion mit synthetischen Suchbegriffen. Der Bericht enthält die erzeugten Formen je Begriff und die Dauer in Millisekunden.

### OCR-Automatik, Zeichenzuordnung und LibreOffice-Thesauri

`ocr_automatisch` prüft die Engine-Auswahl mit synthetischen
Bereitschaftszuständen. `ocr_zeichenzuordnung` erzeugt PDF-Schriften mit
defekter Zeichenzuordnung und führt den produktiven OCR-Weg in einer
separaten Testablage aus. Der Schritt meldet je Fall die reparierten
Seiten, Zeichenabweichung, Dauer und den Größenzuwachs. Er braucht Tesseract
mit `textonly_pdf` und dem englischen Modell.

Bei der Reparatur muss der häufigste Zeichenwert mindestens 80 Prozent der
räumlich zugeordneten Beobachtungen erreichen. Die Stichprobe braucht
mindestens 20 OCR-Zeichen. Die Ausgabe muss mit der OCR zu mindestens
96 Prozent übereinstimmen. Sind die Zeichen auch als Wörter in der OCR-
Textebene verfügbar, gilt dieselbe Schwelle unter Berücksichtigung der
Wortabstände. Seiten unter der Schwelle erhalten eine zusätzliche Textebene.

`libreoffice_thesauri` erfasst die gefundenen Sprachpakete, ihre Aktivierung
und die Verfügbarkeit lokaler Lizenztexte. Der Plan
`tests/fixtures/pruefplaene/0430-auftrag-41.json` enthält außerdem die
Einstellungen und dreimal die Prüfung der wiederhergestellten
Vorschauaufteilung. Für die Prüfung des Stylesheets den vorhandenen Plan
`0400-handpruefung.json` jeweils mit heller und dunkler Oberfläche starten.

Unter Windows sucht die App in den registrierten LibreOffice-Installationen
und den üblichen Programmordnern. Die Installationskonfiguration von
LibreOffice definiert `BUNDLED_EXTENSIONS` unter `share/extensions`.
[LibreOffice-Installationskonfiguration](https://github.com/LibreOffice/core/blob/bbb8ea3bc3a1effcd87079572b19df9a41dfb357/instsetoo_native/CustomTarget_setup.mk#L96)

### Nachtrag zu Auftrag 41

Der Plan 0430 führt die PDF-Schritte 224 und 225 als Paar aus. Die
Vorschauprüfung übernimmt den PDF-Anzeigemodus und die Höhe des
Ergebnisbereichs aus dem vorausgehenden Schritt. Die Messung nennt die
übernommenen Einstellungen und die Abweichung in Bildschirmpixeln.

`woerterbuch_vorschlaege` prüft die Sprachauswahl und Quellenpriorität,
MyThes-Bedeutungen, ausgeschlossene Kennzeichnungen, gespeicherte
Anhakungen und WikDict-Übersetzungen in beiden Richtungen mit lokal
erzeugten Dateien. Die Begriffe im Bericht stammen aus diesen Beispieldaten.

WikDict veröffentlicht je Sprachpaar zwei gerichtete SQLite-Datenbanken.
Die App lädt beide Dateien für ein Paar, prüft die Tabelle
`translation` und installiert das Paar atomar. Sie sortiert Bedeutungen
nach `score` und behält die Reihenfolge in `trans_list`. Gemerkte
Anhakungen haben Vorrang.

[WikDict-Downloadseite](https://www.wikdict.com/page/download) ·
[Export und SQLite-Datenlayout](https://github.com/karlb/wikdict-gen/blob/21d067f/src/generic.py) ·
[Downloadpfad im Build](https://github.com/karlb/wikdict-gen/blob/21d067f/Makefile#L119)

Für die Handprüfung auf Windows ein englisches LibreOffice-Sprachpaket
aktivieren, unter „Ähnliche Begriffe“ das Paar Deutsch – Englisch laden,
die Datenquelle und Lizenz in „Lizenzinformationen“ prüfen und danach
offline „Rechnung“ und „invoice“ eingeben. Im Suchpanel muss die Gruppe
„Weitere Vorschläge“ beide Richtungen aus der lokalen Datenbank bereitstellen.

### Reaktionszeit der Wörterbücher nach dem Nachtrag

Plan 0430 misst direkt nach dem Start fünf Suchen mit aktivierten ähnlichen
Begriffen. Vor Suche 1 und 5 werden die Ereigniszähler zurückgesetzt.
`ui_stall` ab 200 ms und `vocabulary_foreground` ab 50 ms müssen jeweils
bei null bleiben. Danach prüft der Plan „Ähnliche Begriffe verwalten“ und
„Programme und Updates“ mit jeweils 800 ms bis zum ersten Bild.

Die App lädt die installierten LibreOffice-Wörterbücher nach dem ersten
Bild im Hintergrund. Der lokale Hunspell-Cache wird bei Änderungen an
Pfad, Größe oder Änderungszeit der Wörterbuch- oder Affixdatei neu aufgebaut.
Während des Ladens stehen die bereits verfügbaren deutschen Begriffe zur
Verfügung. LibreOffice-Pakete und WikDict-Installationsdaten werden im
Programmfenster aus dem letzten Hintergrund-Ergebnis angezeigt.

### OpenThesaurus und Treffer-Nachladen

Plan 0430 prüft bei „Rechnung“ die ersten sichtbaren Treffer mit einer
Grenze von drei Sekunden. `warten_bis` mit `nur_messen` protokolliert die
erste sichtbare NAS-Seite, die Gesamtdauer, die Trefferzahl sowie die
Suchausdrücke, Offsets und Dauern je NAS-Anfrage im lokalen Bericht.
`vergleich: "basis"` merkt die NAS-Dateizahl aus der Anzeige „Universal Search“,
die sichtbare Trefferzahl und ob die Ladung vollständig war.
`vergleich: "erweitert"` erwartet mindestens die NAS-Dateizahl der Basis,
wenn beide exakten NAS-Dateizahlen vorliegen. Liegt nur eine oder keine
exakte Zahl vor, werden sichtbare Treffer erst nach zwei vollständigen
Ladungen verglichen. Ansonsten stehen beide Messwerte und der Grund für
das fehlende Urteil im Bericht unter `vergleich_hinweis`. Das Feld
`vergleich_massstab` nennt die jeweils angewandte Regel.
Das 60-Sekunden-Fenster läuft ab dem Suchstart. Wenn das Beobachtungsfenster abläuft, meldet der
Schritt die beobachtete Zeit und beendet diese Suche für den nächsten
Planschritt. Die Gesamtdauer hat dabei keine Bestehensgrenze.

`openthesaurus_synonyme` installiert eine synthetische Datei und prüft
die Synonyme und ihre zunächst leeren Kästchen sowie identische Quelldaten
für „Installiert“ und „Verfügbar“. `treffer_nachladen_3000` speist 30
synthetische Seiten in das gruppierte Treffermodell ein. Der Bericht
enthält Einfügesignale, neu berechnete Projektionen, die längste
Seitenverarbeitung und Hänger ab 200 ms.
Mit `suchleiste_neu_gemessen_hoechstens` prüft der Schritt auch, wie oft
die Suchleiste während der 30 Seiten ihre Bedienelemente neu misst.
Mit `trefferfilter_neu_aufgebaut_hoechstens` zählt er die Aufbauten des
Trefferfilters und prüft nach der letzten Seite die vollständige PDF-Zahl
von 3.000. `kein_haenger_python_ueber_ms` und `kein_haenger_qt_ueber_ms`
setzen die Hängergrenze je Art in Millisekunden. Ohne Vorgabe gelten
200 ms. Die Einzelfunde stehen unter `python_haenger` und `qt_haenger`.
`qt_anteile` gibt je Anteil Aufrufzahl, Summe und größte Einzeldauer an.
Darin stehen Modell-Einfügen und -Reset, Proxy-Einfügen, -Projektion,
-Reset, -Filter und -Sortierung, Kopfzeile und Spaltenbreiten,
Ansichtslayout und -geometrie, Abschnittsköpfe, Zeichnen und Facetten.
Die Zeit eines äußeren Aufrufs enthält die Zeiten darin aufgerufener
Anteile. Ein Anteil ohne Aufruf in diesem Schritt erscheint mit 0.
`sortieren_last` misst bei der vorgegebenen Anzahl `zeilen` jeden Eintrag in
`spalten` in beiden Richtungen. Der Schritt prüft die tatsächliche
Reihenfolge der Treffer und die Grenze `hoechstens_ms`.
`tls_kontext` zählt die in `anfragen` gestellten HTTPS-Aufrufen verwendeten
TLS-Kontexte. `kontexte_hoechstens` gibt die Obergrenze an.
`netzlage` startet in Heimnetz und prüft die Folge in `messungen_ms` mit
jeweils fünf gestellten Verbindungsaufbauten (`aufbauten_je_messung`).
Der Bericht zeigt je Messung den kleinsten Wert, die Netzlage und ob eine
Wiederholung nach fünf Sekunden geplant wurde. `ohne_last_bestaetigung`
prüft, dass ein niedriger Bestätigungswert den Wechsel zu Extern verhindert.
`unter_last` prüft das Verschieben bei belegtem NAS-Anfrageplatz.
`schnittstellen_langsam` hält die Abfrage im Arbeiter an und prüft, dass
die geänderte Adresse erkannt wird und ein GUI-Hänger unter der
vorgegebenen Grenze bleibt.

`woerterbuch_programme` prüft die Gruppen und Details unter „Programme und
Updates“. Eine erzeugte WikDict-Datenbank prüft Laden, Ausschalten,
Entfernen und Spracherkennung. Die Updatesuche verwendet erzeugte
Quellstände für geladene und ungeladene Sprachpaare. Der Bericht hält
die Sprachanzahl von LibreOffice, die Position und Breite der Sprachspalten
und die Feldbeschriftung „Auswahl“ fest. Plan 0430 misst beide
Einstellungsseiten mit einer Grenze von 800 ms.

`rechtschreibkorrektur` prüft mit erzeugten Hunspell-Dateien den Hinweis bei
null Treffern, beide Suchaktionen und ein bekanntes Wort ohne Hinweis.
`woerterbuch_vorschlaege` prüft die einzige Vorschlagsgruppe, gemerkte Auswahl
und die Position von „+ Begriff“ beim Nachladen. Der Programmschritt protokolliert
Breite und Abstand der Sprachspalten.
Mit `SDS_QT_EREIGNISSE=1` erfasst `qt_sidebar_event` bei Layout-, Größen-
und Zeichenereignissen ab 12 ms den Bereich der linken Spalte und die
Größe der betroffenen Fläche in Quadratpixeln.


### Zeichnen, Eingabe und Bedeutungsgruppen

Plan 0540 (`zeichnen`) lädt `treffer` erfundene Dokumente seitenweise
über die Suche der App. `fenster` gibt Breite und Höhe in Pixeln an.
`ansicht` wählt `snippets` (Details mit Fundstellen) oder `compact`
(Details). Ein Plan mit ausschließlich `zeichnen`-Schritten läuft
nach der üblichen Bestätigung ohne DSM-Sitzung und NAS-Anfragen.

Der Bericht enthält die ersten Bilder beim Laden, darunter die Zeiten
für Proxy, Zellwerte, App-Delegate und Baukasten im ersten Bild. Danach
misst der Schritt `bilder` vollständige Neuzeichnungen in Ruhe und bei
`scrollen: true` genauso viele beim seitenweisen Scrollen. Jede Serie
meldet die Einzelzeiten, den Median und das Maximum. Voreinstellungen
sind 40 Bilder, ein Median von höchstens 20 ms mit Fundstellen und
30 ms in der kompakten Ansicht sowie maximal 50 ms je Bild. Die Felder
`median_hoechstens_ms` und `hoechstens_ms` setzen die Grenzen. Der
Schritt `messhuelle_ausserhalb_testlauf: false` prüft in einem eigenen
App-Prozess, ob die Methoden außerhalb des Testlaufs direkt aufgerufen
werden.

`treffer_nachladen_3000` protokolliert unter `paint_je_bild` die Zeiten je
Tabellenbild einschließlich Proxy, Zellwerten, App-Delegate und Baukasten.
`suchfeld_tippen` gibt „Rechnung“ mit 80 ms Abstand ein und misst jedes
Zeichen bis zum nächsten Bild sowie den längsten GUI-Takt.
`bedeutungsgruppen` erzeugt OpenThesaurus- und WikDict-Dateien. Es prüft
im Menü je Wort der Zeile „Suchwörter“ die Unterüberschriften der Gruppen
(Teil M3), Reihenfolge, Duplikate, die drei Auswahlzustände und die
gespeicherte Abwahl. Ältere installierte WikDict-Paare liefern ihre bisherigen
Übersetzungsgruppen. Beschreibungen und Sachgebiete stehen nach einem erneuten
Laden aus dem neuen Export zur Verfügung.


`start_eingabe` misst den Beginn eines Testplans. Sobald das Hauptfenster
sein erstes Bild gezeichnet hat, tippt der Testlauf „rechnung“ mit 100 ms
Tastenabstand. Vom ersten Bild bis zur Eingabebereitschaft gelten 250 ms.
Danach misst ein GUI-Takt zehn Sekunden lang. Der Schritt schlägt bei
fehlenden Zeichen oder einer Taktpause über 100 ms fehl. Der Entwurf wird
danach wiederhergestellt.

### Auftrag 42

`konten_bestand` prüft mit einer temporären Konfiguration die Übernahme des
Hauptkontos, getrennte Ablage für Verlauf und gespeicherte Suchen, eindeutige
`/home`-Pfade sowie die verifizierte Übernahme eines erzeugten Anmeldewerts.
Der Bericht enthält Anzahlen und Dauer.

`konten_sitzungen` prüft mit zwei erzeugten Konten, dass ein Anmeldefehler
keine weitere Anmeldung auslöst und die andere Sitzung gültig bleibt.
Sechs gleichzeitige synthetische HTTP-Aufrufe, darunter eine Hauptsuchseite,
prüfen das gemeinsame Limit von vier Anfragen pro NAS.

`konten_bindungen` prüft erzeugte Drive-Aufgaben und SMB-Anmeldeziele für
dieselbe NAS, die Anzeige „nicht erkannt“ und den erneuten Leseversuch
nach Freigabe einer gesperrten Drive-Datenbank.

`konten_oeffnungswege` prüft die Reihenfolge Drive, SMB und HTTPS sowie
die Ablehnung bei nicht bestätigtem Schreibrecht. Der Schritt lädt außerdem
eine gespeicherte OCR-Aufgabe und prüft den NAS-Zielordner mit dem
gespeicherten Trefferkonto. Der Test verwendet erzeugte Pfade und
Antworten ohne NAS-Zugriff.

`konten_browserprofile` zeigt Aufrufzeilen für Chrome, Edge und Firefox mit
einem erzeugten Standard- und Trefferkonto. Geprüft werden die
Firefox-Profilanlage und der Rückfall bei fehlender Installation.

`konten_wechsel` aktiviert ein zweites vorhandenes Konto und kehrt danach
zum bisherigen Konto zurück. Gemessen werden getrennte Ablage und
Kontofarbe. Ein einzelnes Konto reicht für diesen Schritt nicht aus.

`konten_suche` misst mit erzeugten Antworten den parallelen Abruf, das
Nachladen, die Zusammenführung und den Kontofilter. Für die Prüfung an
der NAS den Suchbegriff der gemeinsamen Testdatei als `suchtext` angeben.
Mit weniger als zwei Konten oder ohne diesen Suchbegriff wird die
NAS-Prüfung übersprungen. Der Bericht enthält dafür nur Anzahlen und Zeiten.

`konten_berichte` prüft mit einem erzeugten Konto, dass im Bericht das
Kontokürzel steht und Dateinamen anderer Konten ausgeblendet werden.

`photos_zuordnung` prüft mit erzeugten Antworten den Kaltabruf und den
Ordnerzwischenspeicher in beiden Photos-Bereichen. Für die NAS-Messung den
Pfad eines Bilds aus dem Test-Album als `dateipfad` angeben. Der Bericht
enthält die Anzahl der Einträge und die Dauer der ersten und zweiten
Zuordnung. Ohne Test-Album oder Synology Photos wird die NAS-Messung
übersprungen.

`photos_dateiinformationen` prüft mit erzeugten Antworten alle sieben
Photos-Angaben. Mit `dateipfad` aus dem Test-Album misst der Schritt die
Anzahl vorhandener Angaben und die Abrufdauer. Die Angaben selbst bleiben
außerhalb des Berichts.

`photos_suche` prüft Photos-Suchfilter für Tags, Orte und Personen. Der
synthetische Durchlauf führt einen Universal-Search-Treffer zusammen und
erkennt zwei JPG/DNG-Paare. Für die NAS-Messung den `tag` des Test-Albums
angeben. Berichtet werden Anzahlen und Zeiten.

`photos_fehlerfaelle` prüft die Hinweise für eine fehlende Installation,
fehlende Leseberechtigung und leere Photos-Bereiche mit erzeugten Antworten.

`trefferfilter_seitenleiste` prüft mit erzeugten Konten die Reihenfolge der Abschnitte, den gespeicherten Einklappzustand, die Quell- und Kontenauswahl sowie den Zurücksetzen-Knopf und den Feldabstand; außerdem, dass die Dateityp-Gruppen halbfett (`CheckRow(group=True)`) und ihre Untertypen normal sind (`dateityp_gruppen_halbfett`).

`karten_auskoppeln_beim_laden` fordert das Auskoppeln während des Kartenstarts an und prüft, dass das Fenster erst nach der Lademeldung ausgekoppelt wird.

`karten_start` stellt den Programmstart in der Kartenansicht nach: ohne
Treffer steht die Startseite, die Karte startet WebView2 noch nicht. Nach
dem ersten erzeugten Paket (sechs Fotos, zwei Orte) müssen Karte und
Trefferliste statt „Suche läuft“ erscheinen; unter Windows meldet die Karte
danach Markierungen. Bericht: `karte_neu`, `kartenpunkte`, `listenzeilen`,
`markierungen`.

`karten_waehrend_suche` lädt drei erzeugte Pakete bei laufender Suche.
Nach dem ersten Paket wird ein Treffer in der Liste angeklickt (Auswahl und
Vorschau), dann in der Karte eine Gruppe gewählt; nach den weiteren Paketen
bleibt die Auswahl erhalten und die Karte zeigt mehr Punkte. Bericht:
`kartenpunkte_erstes_paket`, `kartenpunkte_ende`, `auswahl_erhalten`,
`laedt_noch`.

Bei `oberflaeche` mit `bereich: "netzwerkfreigaben"` und
`schreibrecht_pruefen: true` muss File Station das Schreibrecht bestätigen
oder verneinen. Der Bericht enthält den angezeigten NAS-Zugriff.

`rechtschreibhinweis` überprüft mit synthetischer Eingabe die markierten
Wörter, Wortersetzung (ein Haken), ODER-Suche (zwei Haken) und „als richtig
merken“ im Menü je Wort (Teil M2). Der Schritt sendet keine Suchanfrage an die NAS.

`rechtschreibung_start` stellt eine Rechtschreibprüfung zurück, solange die
Wörterbücher noch laden, und prüft, dass sie danach für die noch aktuelle
Eingabe nachgeholt wird (Zeile „Suchwörter:“ mit beiden Korrekturen); eine
inzwischen geänderte Eingabe wird nicht nachgeholt. Erzeugte Daten, keine
NAS-Anfrage.

`photos_seitenleiste` prüft die Seitenleiste „Photos“ nach Entwurf
`seitenleiste-photos-0450` und `0450b` (Fall B) mit erzeugten Treffern:
gewöhnlicher Abschnitt, Gruppenzeilen Orte, Personen, Themen, Tags, Alben,
Aufnahme mit Teilzustand und Pfeil rechts, Einträge eine Stufe eingerückt,
gespeicherter Aufklappzustand. Eine Gruppe mit zwölf Personen zeigt das Feld
„Personen durchsuchen“; „mar“ kürzt auf zwei Einträge und hebt den Treffer
im Namen hervor (`set_match`), der Haken setzt den Filter. Gruppenzeilen sind
halbfett (`CheckRow(group=True)`); im Orte-Baum zeigt die Suche den Treffer
mit derselben Hervorhebung. Gespeicherte Werte für Tag, Ort, Person werden zu Kästchen, ein Wert
ohne Eintrag bleibt als Chip; „In geladenen Ergebnissen suchen“ findet Tags,
Orte und Personen.

`vorschlaege_alle_korrekturen` prüft die Vorschlagsliste beim Tippen: erste
Zeile mit allen Korrekturen („qy zor Reifen Rechnung“), danach je Wort.

`suchwoerter` prüft die Zeile „Suchwörter:“ nach Entwurf `suchwoerter-0452`
(Teil M2, ersetzt `aehnliche_begriffe_je_wort`) mit erzeugten Daten: je Wort ein
Menü; Knopf „Ähnliche Begriffe“ aus nur getipptes Wort und Korrektur, an
zusätzlich Begriffe nach Bedeutung unter grauen Unterüberschriften
(`CheckMenu.add_caption`, Teil M3; nicht wählbar, nicht im Zustand),
„+ eigenen Begriff …“ und „Auswahl merken“.
Drei Haken lösen beim Schließen genau eine Suche aus, gesucht wird
„(rechung OR Rechnung OR Beleg)“, Link „rechung +2“, „Gesucht wird“ mit
„„rechung“ (oder Rechnung, Beleg)“. Gespeicherte Suchen halten die Haken.
„Alle Korrekturen übernehmen“ schreibt „qy zor Reifen Rechnung“ ins Suchfeld;
„Nur diesen“ auf dem getippten Wort dreht zurück. Wenige Treffer zeigen nur
„Nur 2 Treffer ·“ mit „Ähnliche Begriffe einschalten“ ohne Probesuche; die
Seitenleiste hat keinen Abschnitt „Ähnliche Begriffe“. Bericht: `knopf_aus`,
`knopf_an`, `gesucht`, `gesucht_wird`, `wenige_treffer`, `probesuche`.

`zuordnung_trennen` prüft mit erzeugtem Windows-Backend, dass „Zuordnung
entfernen“ den Laufwerksbuchstaben der Zuordnung trennt (`disconnect('X:')`).

`speicherorte_seite` prüft Einstellungen › Speicherorte nach Entwurf
`speicherorte-fenster-0451d`, Fenster 1 (Teil M2): Block „Windows-Anmeldungen an
<NAS>“ mit Drive Client und je Servername Weg, Konto (aus dem Home-Abgleich),
Laufwerke, Zustand und Aktion („Trennen …“, „Für <Konto> verbinden …“); kein
Hinweiskasten, kein Abschnitt „Andere Konten“; „Zuordnungen von <Konto>“,
Unterordner „über /home“, HTTPS-Hinweis; beim Kontowechsel graue Tabelle mit
„Speicherorte werden für <Konto> gelesen …“.

`speicherort_dialog` prüft „Speicherort hinzufügen“ nach 0451d, Fenster 2
(Teil M4) mit erzeugtem Backend: Konto fest als „Name · NAS“ ohne Auswahl,
Spalte „In Windows“ nur mit dem Weg (`Z:`, „über Z:“, „–“), bei
Netzwerkfreigabe ohne Verbindung „Verbinden (Laufwerk Y:) …“ direkt im Dialog
mit Benutzer und Kennwort des Kontos über dessen Namen der NAS.

`netzwerkfreigaben_werkzeug` prüft Netzwerkfreigaben als Werkzeug nach
0451d, Fenster 3 (Teil M5) mit erzeugten Konten: „Werkzeuge › Netzwerkfreigaben …“
vor dem Trenner, „Anmelden als“ mit Kontopunkt ohne Wirkung auf die
App-Einstellungen, „Adresse der NAS“ mit „· angemeldet als <Konto>“/„· frei“
und gesperrtem Namen eines anderen Kontos, kein Kästchen „Suchergebnisse …“,
Link „Als Speicherort zuordnen …“ öffnet Speicherorte vorausgefüllt, rechte
Seite mit Bildlauf.

`photos_konten` sucht mit erzeugten Photos-Antworten über zwei Konten (Teil
M9): beide liefern Treffer mit eigener Konto-ID; ein interner Fehler eines
Kontos (künstlich ausgelöster `AttributeError`) bricht die Suche nicht ab,
wird als Fehler mit Art, Datei:Zeile und Attribut gemeldet und erscheint im
Protokoll als `photos_account_error`.

`photos_zwei_suchen` startet mit erzeugten Antworten (Universal Search leer,
Photos mit einem synthetischen Foto nach 0,3 s) zwei Suchen „urlaub“ kurz
nacheinander, „Ähnliche Begriffe“ an (Teil N1): die erste Photos-Suche wird
abgebrochen, das Ergebnis der zweiten übernommen (`photos_status`
„vollständig“, ein Foto), die Suche wird fertig; im Protokoll steht
`photos_result` mit `count`, `complete`, `errors` und `outcome`
(`applied`|`stale`). Bericht: `photos_result` (Ergebnisse je Auftrag),
`dauer_ms`.

`universal_ausfall` lässt Universal Search mit Fehler 1600 scheitern und
Drive mit Zeitüberschreitung enden (Teil N2/N4, erzeugte Antworten): die
Suche wird fertig, die Abschnittszeile „Deine Dateien“ zeigt „Universal Search
meldet Fehler 1600“, der Knopf unten heißt „Erneut versuchen“ und ist aktiv,
Drive endet „begrenzt“, die Statuszeile nennt den Fehler. Die echten
Wartezeiten 2, 5 und 10 s prüft der Modultest (`tests/test_service.py`).

Auftrag 44, Teil K (Plan 0620, `document_search/testlauf_44_k.py`, erzeugte
Antworten, ohne Parameter, stellen Dienst, Liste und Sortierung danach her):

- `k_abbruch_leer` (K1): Suche über den Suchknopf starten, die erste Seite
  bleibt aus, zweiter Klick auf den Knopf („Abbrechen“). Der leere Bereich
  zeigt „Suche abgebrochen“ und den Hinweis auf erneutes Suchen, nie „Keine
  Treffer“. Bericht `abbruch_leer`: `titel`, `text`, `leerer_bereich`,
  `treffer`, `knopf`, `dauer_ms`.
- `k_dritter_klick` (K2): drei Klicks auf den Kopf „Dateiname“ mit einem
  Treffer aus „Schreibweisen im Dateinamen“. Erwartet: aufsteigend,
  absteigend, dann Relevanz (`spalte` -1) mit dem Abschnitt Schreibweisen und
  „Relevanz“ im Menü Ansicht › Sortieren nach. Bericht `dritter_klick` je
  Klick: `spalte`, `absteigend`, `abschnitt_schreibweisen`, `menue`.
- `k_hinweis_zuordnung` (K3): Pfadprüfung für `/photo/…` ohne Zuordnung;
  der Hinweis nennt die Freigabe „photo“ und Einstellungen › Speicherorte,
  nicht Synology Drive. Bericht `hinweis_zuordnung` (Text).
- `k_leerer_abschnitt` (K4): Suche mit einem eigenen Treffer und Drive ohne
  Treffer (Zustand „vollständig“), Abschnitte an. Erwartet nur der Abschnitt
  „Deine Dateien“. Ohne Zeilen entfällt ein Abschnitt nur bei abgeschlossenem
  Zustand („vollständig“, „noch nicht angefragt“, leer, Photos „Keine passenden
  Fotos …“); Fehler- und Zwischenzustände behalten den Kopf
  (`results_model.section_visible`). Bericht `leerer_abschnitt`: `abschnitte`, `drive_zustand`,
  `drive_treffer`, `dauer_ms`.

Auftrag 44 B (Plan 0610, `document_search/testlauf_44_b.py`): Fenster „Ähnliche
Begriffe verwalten“ nach Entwurf 0510b. Beide Schritte öffnen das Fenster über
denselben Weg wie das Menü am Wort, mit eigenem Begriffsspeicher im
Testlauf-Ordner (keine Spuren in den gemerkten Begriffen), und stellen
Wörterbuch, Speicher und Fenster danach wieder her.

- `b_begriffe_gruppen` (synthetisch): erzeugtes Wörterbuch mit dem Beispiel
  aus dem Entwurf („Spülmaschine“, erfundene englische und spanische Wörter).
  Erwartet die Gruppen „Eigene Begriffe“, „Wortformen“, „Geschirrspüler,
  Geschirrspülmaschine, Abwaschmaschine“, „Spüle, Spülbecken“, „Übersetzung
  (Englisch) · Haushalt“, „Übersetzung (Englisch), ohne Bedeutungsangabe“ in
  dieser Folge (Entscheidung 09.12.), jeden Begriff nur einmal;
  „washer“ (ohne Bedeutungsangabe) nicht angehakt und „in Reserve“; Filter
  „Sprache“ mit Deutsch (2) und Englisch (2), die Zeilen tragen die gewählte
  Sprache; Rechtsklick „Nach oben“ ist für den ersten Begriff einer Gruppe
  gesperrt und verschiebt sonst nur innerhalb der Gruppe; der Planer folgt
  derselben Folge. Bericht `begriffe_gruppen`: `gruppen`, `zustand`,
  `quellen`, `sprachen`, `erste_nach_oben`, `verschoben`, `nach_verschieben`,
  `planer` (verglichen mit der Folge in der Tabelle), `ohne_wort` (Reiter mit
  Zahl, Hinweis „Links ein Suchwort wählen“ statt der Tabelle, kein Knopf
  zum Zurücksetzen), `aufbau` (Spaltenbreiten,
  Breite „Zustand“, Umschalter, Höhe der Quellenzeile; scheitert, wenn die
  Spalten die Tabelle nicht füllen, „Zustand“ zu schmal ist, der Umschalter
  gekürzt oder die Quellenzeile umbrochen ist); Bild `begriffe-gruppen-b`.
- `b_begriffe_echt` (`wort`, Standard „Rechnung“): dieselben Regeln mit den
  eingerichteten Wörterbüchern: feste Gruppenfolge, jeder Begriff einmal,
  Filter „Sprache“ (erste 50 Zeilen je Sprache), in der ersten Gruppe mit
  zwei Begriffen „Nach oben“ gesperrt und „Nach unten“ nur in der Gruppe,
  Planer in Gruppenfolge, keine Übersetzung ohne Bedeutungsangabe vorab
  angehakt. Bericht `begriffe_echt`: `wort`, `gruppen` (Art, Titel, Anzahl),
  `quellen`, `woerter`, `ohne_bedeutungsangabe` (Titel, erste fünf Begriffe),
  `neu_einlesen_offen` (WikDict-Paare, die noch neu einzulesen sind),
  `sprachen`, `gruppe`, `nach_verschieben`, `planer`, `aufbau` (wie oben);
  Bild `begriffe-echt-b`.
  Für „Spülmaschine“ (Plan 0610, Schritt 3) erwartet: „dishwasher“ unter
  „Übersetzung (Englisch), ohne Bedeutungsangabe“, sobald das Paar
  Deutsch–Englisch neu eingelesen ist.
  Auftrag 44 Runde 4 (1): `haenger_ms` ist der größte Hänger der Oberfläche
  im Schritt (längste Lücke eines 10-ms-Takts vom Öffnen des Fensters über
  das Springen zum Wort und das Verschieben bis zum Ende, ohne das Bild),
  `haenger_hoechstens_ms` die Grenze (optional, ganze Zahl ab 1, Standard
  1000); darüber scheitert der Schritt („Hänger … ms über … ms“). Beide
  Werte stehen im Bericht.

`smb_abweichungen` prüft die Kontozuordnung von SMB-Anmeldungen mit
Abweichungen (Teil N5): `#recycle`, `@eaDir` zählen nicht, ein fehlender
Ordner („vorlagen“) lässt die Übereinstimmung bei 0,8 (Besitzer erkannt);
liegt ein zweites Konto weniger als 0,2 darunter, bleibt der Besitzer
unbekannt. Jedes `smb_owner`-Ereignis enthält `match`, `accounts`,
`overlap`, `windows_count`, `nas_count`, `outcome` (keine Namen).

`netzwerkfreigaben_konten` öffnet „Netzwerkfreigaben“ über eine erzeugte
Einstellungsseite (Bestand des ersten Kontos) mit zwei erzeugten Konten
(Teil P1/P2): unter dem ersten Konto zeigt der Baum dessen Ordner, nach
„Anmelden als Konto B“ nur die Ordner von B (keine Ordner der Seite, keine
Verbindung eines anderen Kontos); die Zugriffsprüfung läuft über den Dienst
von B, Verbinden nimmt das Kennwort von B. Vorauswahl der Adresse: eigener
Name des Kontos, sonst der erste freie; der Name des anderen Kontos ist
gesperrt. „In Windows“ (seit der Runde nach 0460g ohne Pfad im Zustand):
„nicht verbunden“ mit Detail „„Verbinden“ nutzt <Name>“ bzw. „verbunden über
Z:“ mit Detail „an <Name> als <Konto>“.

`verbinden_ohne_kennwort` prüft mit erzeugter Windows-Schnittstelle (Teil
P3): ohne gespeichertes Kennwort ruft die App Windows ohne Abfrage auf (keine
Flags 8/16) und meldet „… kein Kennwort gespeichert …“; mit Kennwort bleibt
die Abfrage erlaubt. `share_connect` behält `password` und `interactive`
(nur Ja/Nein). Die echte Windows-Verbindung bleibt Handprüfung.

`tippliste_korrektur` tippt „Rechung“ mit erzeugtem Wörterbuch (Teil P4, seit
S-b nach Entwurf 0452e): das Wort mit dem Cursor bleibt beim Tippen wie getippt;
Enter ersetzt es im Feld durch „Rechnung“ und sucht „(Rechnung OR Rechung)“.
Das Menü hat „Suche für „Rechung““, unter „Gemeint“ „Rechnung“ (gewählt, „von
selbst gewählt“) und „auch „Rechung“ mitsuchen“ (angehakt).

`suchwoerter_begrenzt` baut das Menü eines Wortes mit erzeugten Begriffen
(vier Bedeutungsgruppen mit neun Begriffen, drei Übersetzungen; Teil P5/P6, seit
S-b Abnahme 10): nur die erste Bedeutung, höchstens 4 Wörterbuchbegriffe und 2
Übersetzungen; „Weitere Begriffe und Bedeutungen …“ ist ein einfacher Eintrag,
der das Fenster „Ähnliche Begriffe“ öffnet (kein Aufklappen, kein Untermenü).

`karte_trefferfilter` lädt erzeugte Fotos (37 mit Tag „2011“ ohne Ort, 5 mit
Ort) in die Kartenansicht (Teil P8): ohne Filter 5 Punkte; mit Tag „2011“
keine Punkte, Kartenhinweis „Keine Fotos mit Ort für die aktuellen
Trefferfilter (37 ohne Ort)“ mit Link „Fotos ohne Ort“; mit zusätzlicher
Kartengruppe null Treffer, die Kartenansicht bleibt sichtbar, die Liste
daneben zeigt den Hinweis, die Kartengruppe steht als Chip. Die Karte
richtet sich nach allen Trefferfiltern außer ihren eigenen (Ausschnitt,
Gruppe, „ohne Ort“).

`suchknopf_breite` misst den Suchknopf in breiter (1280 px) und schmaler
(640 px) Suchleiste für „Suchen“, „Suche aktualisieren“/„Neu suchen“ und
„Abbrechen“ (Teil P7): die Breite reicht für Text, Symbol und Abstände
(`sizeHint()` des Knopfs je Beschriftung).

**Plan 0460 „Echter Weg“** (Teil R, Regel 6; mit echten Konten und Daten des Anwenders,
nur lesend, je Schritt ein Bild nur des betroffenen Fensters oder Menüs):

- `echt_netzwerk` (`fenster`: `netzwerkfreigaben` oder
  `speicherort_hinzufuegen`): je Konto Einstellungen › Speicherorte, Konto in
  der Auswahl wählen, das Fenster über „Netzwerkfreigaben verwalten …“ bzw.
  „Hinzufügen …“ öffnen, nach dem Laden messen und ohne Übernehmen schließen.
  Messwerte je Konto: Baumzeilen (Ordner, „In Windows“), Zustandszeilen,
  Adressliste mit gesperrten Einträgen, fremde Server. Regeln: kein Laufwerk
  aus einer Verbindung eines anderen Kontos, Baum und Zustand des gewählten
  Ordners widersprechen sich nicht, kein Text aus `ConfigurationError`
  (`drive/paths.py`). Seit 0460b holt der Schritt den Knopf vor dem Klick in
  den sichtbaren Ausschnitt (`ensureWidgetVisible`), prüft mit
  `childAt(Mitte)`, dass der Klick den Knopf trifft, und schreibt mit, was am
  Knopf ankommt (`press`, `release`, `clicked`); beides steht unter `klick`
  und bei einer Zeitüberschreitung in der Meldung. Seit 0460c meldet der
  Schritt das erwartete Fenster vor dem Klick über `dialog_inspector` an;
  `handle_dialog` lässt ein angemeldetes Fenster offen, bis die Messung ein
  Ergebnis liefert (`waits`). Nicht angemeldete Fenster schließt es weiter
  sofort („Unerwartetes Dialogfenster“). Seit 0460d misst der Schritt erst,
  wenn `DeferredContents` den Inhalt aufgebaut hat und, beim Speicherort,
  die Windows-Verbindungen geladen sind (`verbindungen_geladen`,
  `wartezeit_ms`). Seit 0460e (Teil R9) gleicht auch „Speicherort hinzufügen“
  die Besitzer der Anmeldungen selbst ab; rot, wenn `fremde_server` leer ist,
  obwohl Verbindungen eines anderen Kontos bestehen
  (`verbindungen_anderer_konten`). Seit Runde R-Abschluss auch rot, wenn
  der Baum Ordner zeigt, die nur aus einer Verbindung eines anderen Kontos
  stammen (`fremde_ordner_im_baum`, 0460f: photo und Backup1 bei
  sds-test). Ordner, die das NAS selbst liefert, bleiben (ohne Laufwerk).
- `echt_suchwoerter` (`wort`, `aehnliche`, `weg`: `suchknopf`,
  `tippliste_enter`, `enter_vor_anmeldung`): Wörter mit echten Tastendrücken
  tippen (Wort, Leerzeichen, nächstes Wort), „Ähnliche Begriffe“ laut
  Parameter, dann nach 1,5 s Pause Suchknopf bzw. Enter (`tippliste_enter`;
  „Meinten Sie“ gibt es seit R7 nicht mehr) oder sofort Enter; danach die
  Menüs der Wörter in der Zeile „Gesucht wird:“ öffnen. Seit Teil R7 je Wort
  `woerter`: Auslöser (`wort_fertig` oder `suchstart`), Dauer, Ergebnis und
  `beginn_ms`/`ende_ms` relativ zum Suchstart. Regel: Ein Wort mit Vorschlag
  ist vor dem Suchen geprüft (`ende_ms` < 0). Alle drei Wege messen den
  Suchstart nach der Wartephase für Wortprüfungen. `enter_regel` meldet
  `gewartet_ms`, `fertig`, `offen` und `tastendruck_bis_start_ms`. Nur wenn
  `enter_vor_anmeldung` nach 400 ms ohne Ergebnis gesucht hat (`fertig` falsch),
  darf das letzte Wort bis 2 s nach dem Suchstart brauchen. Seit Runde S-b2
  laufen die Prüfungen nacheinander in einer eigenen Spur (ein Thread);
  der Bericht nennt `letzter_vorschlag_ms` (ab dem ersten Tastendruck),
  `letzter_vorschlag_nach_suchstart_ms` und `pruefungen_gleichzeitig`
  (höchstens 1). Auf das Vorwärmen wartet der Schritt nicht mehr.
  Regel: Meldet `spelling_result` „vorschlag“, steht „Korrektur“ in einem
  Menü. Messwerte: Ereignisse, Menüeinträge je Wort, Bild des Menüs. Seit
  0460b zusätzlich `zeit_je_sprache` (`route_details` je Prüfung),
  `pruefungen_ms`, `woerterbuchordner` (relativ zu `~`), `testlauf_ordner`
  (liegt der Ordner im Testlauf-Ordner? Erwartet: nein, der Testlauf nutzt
  den Ordner des Anwenders), `gefunden`, `gewaehlt`, `vorbereitet`, `vorgewaermt` und
  `vorwaermen_wartezeit_ms`. `vorwaermen` nennt fertige und offene Sprachen,
  `ms_je_sprache`, Starts, Neuladen, Pausen durch Tippen und beendete Läufe
  (0460c). Seit der Handprüfung e8358ec auch richtig geschriebene Wörter
  („rechnung“ in Plan 0460): Melden alle Prüfungen „bekannt“, ist das
  kein Fehler (`richtig_geschrieben`), aber dann darf kein Menü
  „Korrektur“ zeigen. Mit „Ähnliche Begriffe“ wartet der Schritt, bis die
  Begriffe zum Text geplant sind, klappt „Weitere Begriffe …“ per Klick auf
  und hält je Wort fest: `aehnliche_grundlage` (Schreibweise des
  Wörterbuchs, bei offenem Tippfehler der erste Vorschlag),
  `aehnliche_ueberschrift`, `aehnliche_gezeigt`, `aehnliche_gruppen` und
  `aehnliche_alle`. Rot, wenn Überschriften doppelt sind, wenn Wortformen
  („Rechnungen“) unter „Ähnliche Begriffe“ stehen, oder wenn dieselbe
  Grundlage in einem früheren Schritt andere Begriffe hatte
  (`aehnliche_vergleich`: über „rechung“ und getipptes „rechnung“ gleich).
  Außerdem `zeile_aufbau_ms` (Aufbau der Zeile „Gesucht wird:“),
  `ui_stall_ms` und `ui_stall_zeile_ms`; rot bei einem UI-Hänger im Aufbau
  der Zeile. Seit Runde R-Abschluss:
  - `zeitregel` (Standard wahr): Nur mit ihr gelten die Zeitregel („Vorschlag
    liegt vor dem Suchen vor“) und die Forderung „vorschlag“ für falsch
    geschriebene Wörter. Plan 0460 setzt sie bis Teil S auf falsch; ein Wort
    ohne Vorschlag steht dann als `ohne_vorschlag` im Bericht, späte
    Vorschläge unter `zu_spaet`.
  - Immer geprüft: Haken außer dem getippten Wort nur bei eindeutigem,
    vollständigem Vorschlag (ein Teilergebnis nie), und der Menüaufbau nach
    0452c („Suche für …“, dann „Korrektur …“ bei Vorschlägen, dann
    „Ähnliche Begriffe …“ genau dann, wenn eingeschaltet). Je Menü steht das
    getippte Wort unter `getippt`.
  - Der Schritt wartet nur auf die erste Ergebnisseite (`erste_seite_ms`),
    nicht auf das Nachladen; `suche_laeuft_noch` zeigt, ob noch geladen wird.
- `echt_netzwerk` meldet seit der Runde nach 0460g je Konto zusätzlich
  `verbindungen` (Laufwerk, neuer Zustandstext „nicht verbunden“/„nicht
  erreichbar“/„verbunden …“, `beim_start`) und `anmeldungen` (Zeilen der
  Seite Speicherorte). Rot bei „getrennt“ in Baum, Zustand oder Tabelle und
  bei einem Pfad in einem sichtbaren Knopf. Nur lesend; keine Verbindung
  wird entfernt.
- `echt_karte` (`suche`): Suche laut Parameter, Kartenansicht, Tag-Kästchen
  in der Seitenleiste per Klick (siehe Teil R3/R4). Seit 0460c bestimmt der
  Schritt aus den Ergebniszeilen zwei Fälle (ohne Tag-Namen im Bericht, nur
  `tag_position`). Seit 0460d prüft er alle Tags der Ergebniszeilen, nicht
  nur die 6 sichtbaren Kästchen, und klappt bei Bedarf „N weitere“ per Klick
  auf den Verweistext auf (`weitere_aufgeklappt`):
  - `mit_ort`: seit Teil R9 das erste Kästchen unter „Orte“, dessen Treffer
    mindestens ein Foto mit Ort haben (Suche höchstens 30 s). Seit Runde
    R-Abschluss öffnet der Schritt dafür per Klick den Abschnitt „Photos“,
    die Gruppe „Orte“ und zugeklappte übergeordnete Orte (`orte_stand`:
    sichtbar, offen, Einstellung `photos_show_places`, Zähler, Zeilen,
    Klicks; ohne Ortsnamen). Gibt es keins, ist der Schritt rot; die Meldung
    nennt diesen Stand, die Zahl der Treffer mit Ortsnamen und mit
    Koordinaten und ein Bild der Seitenleiste. Hier werden Einpassen und
    „Alle zeigen“ geprüft: Meldet die Karte keinen Ausschnitt oder liegt ein
    Punkt außerhalb, ist der Schritt rot.
  - `ohne_ort`: das erste Tag ohne Foto mit Ort, falls vorhanden. Erwartet
    werden 0 Punkte, „ohne Ort“ größer 0 und der Hinweis „Keine Fotos mit Ort
    …“.
  - In beiden Fällen nimmt der Schritt das Bild der Kartenfläche mit
    `QScreen.grabWindow` über das Rechteck der Karte auf (`bild_quelle`:
    `bildschirm`, offscreen `widget`), weil WebView2 bei `widget.grab()` leer
    bleibt. Die Texte von `emptyLabel` und `loadingLabel` liest er per
    JavaScript (`photoMap.labels()`) als `hinweise_karte`.
  Seit 0460b wartet der Schritt bis zu 60 s auf `photo_map_load` „ready“;
  sonst ist er rot und nennt die Ladeereignisse und den Hinweis der Karte.
  Punkte zählt er erst danach. Messwerte zusätzlich: `karte_geladen`,
  `ohne_ort_herkunft` (Treffer ohne Ort aus Photos bzw. nur aus der
  Dateisuche) und `fotos_mit_ort_gesamt`.
  Seit der Runde nach 0460g schließt der Schritt vorher die Liste früherer
  Suchen, leert das Feld (`clear()`, `reset_words()`) und tippt dann. Seit
  der Runde nach 0461b wartet er nicht auf die Suche aus dem Schritt davor,
  sondern prüft genau diesen Weg: Läuft sie noch, muss der Knopf nach dem
  Tippen „Suchen“ (bzw. „Suche aktualisieren“/„Neu suchen“) heißen, und der
  Klick sucht den neuen Text. Im Bericht `knopf`, `vorige_suche_lief`,
  `lud_beim_klick`, `abgebrochen`. Steht
  danach nicht genau `suche` im Feld oder wurde ein anderer Text gesucht,
  ist er rot (0460g: fünf Wörter gesucht). Im Bericht: `suchfeld`,
  `gesucht` (Text der gelaufenen Suche) und `suchtext` (an die NAS).
- `rechtschreibung_sprachen` (`abgewaehlt`, optional `wort`, Teil Q12):
  wählt die Sprache nur im Speicher ab (nichts wird gespeichert), tippt das
  Wort und prüft, dass `route_details` diese Sprache nicht und Deutsch
  enthält. Auch `de` ist erlaubt (Aufgabe 43 C): Dann gelten während des
  Schritts die übrigen gefundenen Sprachen als Sprachen der Dokumente, und
  geprüft wird deren Hauptsprache; ohne weitere Sprache mit Wörterbuch ist
  der Schritt rot. Im Bericht `sprachen` und `erwartet`. Vorschlag für Plan 0460: `{"aktion": "rechtschreibung_sprachen",
  "abgewaehlt": "fr"}`.

Teil S-a (Rechtschreibung neu, Modul `testlauf_rechtschreibung.py`, Plan 0470):

- `rechtschreibung_aufbau` (optional `warten_s`, Standard 900): wartet, bis
  der Aufbau der Wortlisten der gewählten Sprachen fertig ist (S4: eigener
  Prozess je Sprache). Im Bericht je Sprache `zustand`, `prozent`,
  `groesse_mb`, `dauer_s` (0 bei schon fertiger Liste), `meldung`, dazu
  `fertig`/`gesamt` und `wartezeit_s`. Rot, wenn nach `warten_s` noch
  aufgebaut wird oder eine Sprache nicht „bereit“ ist.
- `rechtschreibung_faelle` (`satz` `fest`, `dokumentwoerter` oder `richtig`;
  optional `mindestens`, `falsch_ersetzt`, `falsch_ersetzt_hoechstens`,
  `markiert_hoechstens`, `hauptsprache`): tippt die festen Fälle aus dem
  Labor (`FIXED`, `DOCUMENT_COMPOUNDS`, `RIGHT`) einzeln ins Suchfeld (Wort,
  Leerzeichen; Umlaute als Tastenereignis), geprüft wird über
  `SearchField.word_finished` im Hintergrund. Im Bericht je Wort Grund, Weg
  (`symspell`, `teile`, `hunspell`), Vorschläge, `unter_ersten_drei`,
  `von_selbst`, `ms`; dazu Summen, `falsch_ersetzt`, `markiert`,
  `zeit_median_ms`, `zeit_max_ms` und `ui_stall_ms` (über 100 ms beim
  Tippen). Rot bei verfehlten Grenzwerten, Median über 100 ms, Maximum über
  400 ms oder einem `ui_stall` über 100 ms. `hauptsprache` gilt nur für die
  Dauer des Schritts (im Speicher).

Teil S-b (Bedienung, Modul `testlauf_suchwoerter.py`, Plan 0480; Entwurf
`suchwoerter-0452e` und `suchknopf-0453b`). Alle Schritte mit erzeugtem
Wörterbuch (`testlauf_vocabulary.fixture` mit `MEANT_WORDS`: „reifn“ hat
mehrere Korrekturen, „rechung“ genau eine), gestelltem Suchdienst (keine
Anfrage an die NAS) und ohne Spuren in den Einstellungen des Anwenders (Suchverlauf nur im
Speicher). Getippt wird Taste für Taste, gewählt mit der Maus im offenen Menü.
Jeder Schritt ist rot bei einem `ui_stall` über 100 ms (`ui_stall_ms`).

- `suchwoerter_ersetzen` (`tippen`; dazu `erwartet_feld`, `unklar`, `ersetzt`,
  `zurueck` [`ruecktaste`, `strg_z`], `cursor_bleibt`; oder
  `cursor_im_wort_unveraendert`, `fokus_weg_ersetzt`; oder `enter_sofort`,
  `enter_wartet_hoechstens_ms`): eindeutige Korrektur ersetzt das fertige Wort
  im Feld (gepunktet, Tooltip „getippt: …“), unklare Wörter bleiben wellig;
  Rücktaste direkt danach und Strg+Z holen das Getippte zurück; das Wort mit
  dem Cursor bleibt, bis das Feld den Fokus verliert; Enter direkt nach dem
  letzten Buchstaben wartet höchstens 400 ms (`gewartet_ms`). Bild des Feldes.
  Seit Runde S-b3 `nach_zurueck_wellig`: nach Rücktaste und Strg+Z bleibt das
  Wort wellig mit Menü in „Gesucht wird“, unter „Gemeint“ ist „wie getippt“
  vorgewählt, und es wird auch beim Suchen nicht noch einmal ersetzt
  (`nach_zurueck` je Weg: `wellig`, `art`, `gewaehlt`, `nicht_erneut_ersetzt`).
- `suchwoerter_gemeint` (`tippen`, `wort`, `waehle` [Wort oder `wie_getippt`],
  `erwartet_feld`; optional `aehnliche_zu`, `haken_des_vorigen_fallen_weg`,
  `markierung`, `kein_erneutes_ersetzen`): Wahl unter „Gemeint“ ändert Feld,
  Zeile und ähnliche Begriffe bei offenem Menü; Haken des vorher gewählten
  Wortes fallen weg; „wie getippt“ ohne Markierung und ohne erneutes Ersetzen.
- `suchwoerter_menue` (`tippen`, `wort`; `nur_erste_bedeutung`,
  `weitere_oeffnet_fenster`, `plus_zaehlt`, `erstes_oeffnen_hoechstens_ms`,
  `median_hoechstens_ms`): nur die erste Bedeutung (höchstens 4 und 2),
  „Weitere Begriffe und Bedeutungen …“ öffnet das Fenster, „+n“ zählt
  „mitsuchen“ und angehakte Begriffe; Öffnen zuerst und im Median gemessen.
- `meinten_sie` (`suche`, `fall` `mit_treffern`, `ohne_treffer`,
  `trefferfilter_vorrang`; `kein_hinweis`, `knopf`), seit Runde S-b3 nach
  Entwurf 0452g: mit Treffern kein Hinweis (`kein_hinweis`; das Wort bleibt in
  Feld und Zeile wellig); ohne Treffer im leeren Bereich „Meinten Sie“, der
  erste Vorschlag als Knopf (`knopf`, Baustein `Button`) und „Oder einzeln
  über die Wörter in der Zeile.“ (`EmptyState.set_followup`); Klick auf den
  Knopf wählt und sucht neu; mit Trefferfiltern nur deren Meldung.
  Runde S-c3 (nur `fall` `ohne_treffer`): `nach_wie_getippt` mit `waehle`
  (Wort, Wahl) wählt vor der Suche im Menü am Wort „wie getippt“ mit einem
  Klick, auch wenn die Wahl schon vorgewählt ist (`choice_confirmed`, S-d
  Punkt 0; `gewaehlt`). Bei 0 Treffern bietet
  „Meinten Sie“ das Wort trotzdem an (`knopf`); `zeile_wellig: false`: Feld
  und Zeile ohne Wellenlinie. `nach_gemerkt`: das Wort ist dauerhaft „wie
  getippt“ gemerkt; `meinten_sie: false` heißt kein „Meinten Sie“ und keine
  Wellenlinie. Beide Varianten mit eigenem Begriffsspeicher im
  Testlauf-Ordner (`begriffe-meinten-sie-<variante>.json`). Bericht dazu
  `variante`, `wellig`, `zeile`, `zeile_wellig`, `suchanfrage`, `gewaehlt`.
- `operator_rueckgaengig` (`text`, `wort`, `befehle` aus „Ausschließen
  (NOT)“, „Alternative hinzufügen (OR)“, „Als Phrase“, „Wortanfang (*)“;
  `strg_z_ein_schritt`, `strg_y`; Runde S-c3): je Befehl `text` ins Feld
  (ohne Verlauf), Cursor in `wort`, Befehl aus dem Menü des Suchfelds; dann
  Strg+Z (muss genau `text` ergeben) und Strg+Y (muss wieder den Text nach dem
  Befehl ergeben). Bericht je Befehl `danach`, `auswahl` (bei OR der
  Platzhalter „Begriff“), `strg_z`, `strg_y`.
- `wiederholung_1600` (`fall` `zeitueberschreitung` oder `code_1600`,
  `serials_steigen`, `query_id_gleich`, `erfolg_nach_versuch`; Abnahme S-d,
  Punkt 1): `DocumentService.search` mit gestelltem Client und Sitzung, ohne
  Wartezeit und ohne NAS; die erste Anfrage (bei `code_1600` die ersten
  `erfolg_nach_versuch`) scheitert. Jede Wiederholung sendet `query_serial` + 1
  bei gleicher `query_id`. Bericht `serials`, `query_ids`, `wartezeiten_s`.
- `schreibweisen_varianten` (`wort` mit `enthaelt`, `enthaelt_nicht` oder
  `suche` mit `woerter`; Abnahme S-d, Punkte 2 und 3): Varianten eines Wortes
  bzw. die Wörter eines Suchtextes für die Variantensuche
  (`search/name_spellings.py`), ohne Fenster und ohne NAS.
- `schreibweisen` (`fall` aus `abschnitt`, `anfragen`, `nur_ein_wort`,
  `doppelt`, `wird_gesucht`, `nur_schreibweise`, `leer_waehrend_variantensuche`,
  `leer_ohne_schreibweise`, `trefferfilter`,
  `andere_sortierung`, `keine`, `einstellung_aus`, `nur_inhalt`,
  `text_geaendert`, `kein_neues_suchen`, `zaehlung_zeitlimit`, `fehler`;
  `tippen`, `normal`, `varianten` als `{Variante: Zahl}`; Abnahme S-d, Punkte
  4 bis 10): erzeugtes Wörterbuch wie Plan 0480 und gestellter Dienst, der für
  die normale Suche `normal` Treffer und je Bedingung auf
  `SYNOMDSearchFileName` je Variante so viele Dateien liefert (keine NAS, die
  Einstellung gilt nur im Speicher). Fall `anfragen` sucht über zwei gestellte
  Konten (`je_konto`). Geprüft je nach Fall: `abschnitt_erst`,
  `abschnitt_titel`, `abschnitt_zahl`, `zeile` (Teil von „Gesucht wird“),
  `zeile_ohne`, `trefferfilter` (`{Zeile: Zahl}`), `trefferfilter_abschnitt`,
  `zaehlung` (Fußzeile), `anfragen_size`, `bedingung_feld`,
  `suchwort_der_variantensuche` (Suche zum Wort mit den Varianten aus
  `varianten`), `eigene_query_id`, `start_nach_erster_seite`, `schon_normal`,
  `trefferfilter_waehrenddessen`, `fusszeile_waehrenddessen`,
  `auswahl_bleibt` (gleiche Zeile gewählt, an derselben Stelle im Bild; passt
  die Liste ganz ins Bild, so weit wie möglich: `bildlage_begrenzt`),
  `hinweis` (Satz über der Liste), `meinten_sie`, `leerzustand`, `leer_text`, `haken` und
  `haken_danach` mit `angezeigt` und `angezeigt_danach`, `abschnitte` (bei
  `sortierung`), `zurueck_relevanz`, `anfragen_varianten`, `verworfen` (nach
  `waehrenddessen_tippen`), `weitere_variantensuchen` (nach `danach`:
  `blaettern`, `sortieren`, `trefferfilter`), `zaehlung_normal` und
  „mindestens“ (nach `zaehlung_mit_feld_wirft`), `meldung` und Grund im
  Protokoll (nach `variantensuche_wirft`). `bild`: Bild des Fensters.
  Die beiden Fälle mit leerer Hauptsuche prüfen für `leer_text_vor_erster_seite`
  den Text „Ergebnisse werden geladen …“. Sie messen `leer_titel_waehrenddessen`,
  `leer_text_waehrenddessen` und `meinten_sie_waehrenddessen` während der
  Variantensuche. Nach dem Ende zeigen `leerzustand` und `leer_text`, ob
  die Trefferliste oder wieder die Leermeldung sichtbar ist.
- `echt_schreibweisen` (`tippen`, `datei`, `normal`, `hinweis`, `fehler_1600`,
  `hoechstens_ms_nach_erster_seite`, `bild`, `sortierung`, `zaehlung_mit_feld`,
  `hauptsuche_unveraendert`, `platz_wartezeit_seite_hoechstens_ms`; Abnahme
  S-d, echter Weg): Suche und Variantensuchen an der NAS (nur lesend). `datei`
  muss über die Schreibweise gefunden sein; kein Fehler 1600; erster Abschnitt
  höchstens `hoechstens_ms_nach_erster_seite` nach der ersten Seite. Mit
  `hauptsuche_unveraendert` zuerst dieselbe Suche ohne Variantensuche (erste
  Seite gleich); `zaehlung_mit_feld`: Zählung mit Feldangabe ohne
  Zeitüberschreitung; Wartezeit je Seite des Nachladens auf einen Platz
  höchstens `platz_wartezeit_seite_hoechstens_ms`. Bericht `anfragen` (Wort,
  `query_id`, Dauer, gelieferte und übernommene Treffer), `abschnitt_nach_ms`,
  `zaehlung`, `fusszeile`. Runde S-d1: Vor dem gemessenen Lauf wartet der
  Schritt, bis alle Anfragen des Vergleichslaufs beendet sind (Aufträge mit
  `task_start` ohne `task_finish`, belegte Plätze), höchstens 60 s; Bericht
  `vergleich_beendet_nach_ms`, `vergleich_offen` und, wenn noch Anfragen
  liefen, `vergleich_grund`. Wartet eine Seite des Nachladens länger als
  100 ms auf einen Platz, nennt `platz_halter` je Seite die Anfragen, die in
  dieser Zeit Plätze hielten (`nummer`, `art`, `vergleichslauf`). Dafür hüllt
  der Schritt `HttpsTransport.request_slot` nur für seine Dauer ein; die App
  bleibt unverändert.
- `schreibweisen_inhalt_varianten` (`wort` mit `grundformen`, `enthaelt`,
  `enthaelt_nicht`, `ohne_woerterbuch` oder `suche` mit `woerter`; Abnahme S-e,
  Punkte 1 und 2, Plan 0520): Grundformen und Varianten eines Wortes
  (`search/content_spellings.py`) mit dem erzeugten deutschen Wörterbuch
  (`testlauf_vocabulary.fixture` mit den Wörtern aus `SE_WORDS`) oder ohne
  Wörterbuch; ohne Fenster und ohne NAS. Varianten mit Leerzeichen stehen als
  Phrase in Anführungszeichen. Bericht `grundformen`, `varianten` (Zahl),
  `beispiele`.
- `schreibweisen_inhalt_annahme` (`wort`, `fundstelle`, `angenommen`, `art`;
  Punkt 4): Annahme eines Treffers über einen Ausschnitt; im Plan stehen die
  Marken der NAS als «…». Bericht `art`, `gefunden_als`.
- `schreibweisen_inhalt` (`fall` aus `abschnitt`, `anfragen`, `zwei_woerter`,
  `zwei_woerter_ohne_fund`, `zwei_woerter_b_voll`, `lang`, `doppelt`,
  `seite_voll`, `wird_gesucht`, `nur_schreibweise`, `leer_waehrend_suche`,
  `trefferfilter`, `vorschau`, `andere_sortierung`, `keine`, `einstellung_aus`,
  `nur_name`, `nur_inhalt`, `text_geaendert`, `kein_neues_suchen`,
  `neue_suche_verwirft`, `zaehlung_ohne_feld`, `suchlast_ereignis`,
  `fundstelle_doc_id`, `fundstelle_nachholen`, `orig_keyword`, `fehler`,
  `last`; Punkte 0 bis 13 und 15): wie `schreibweisen` (Plan 0490) mit
  erzeugtem Wörterbuch und gestelltem Dienst, dazu Anfragen A und B im Modus
  „nur Inhalt“ (keine NAS, Einstellungen nur im Speicher). `inhalt`
  (`{Art: Zahl}`) gibt je Art so viele Dateien mit passendem Ausschnitt für das
  Zielwort (`zwirbelquast` bzw. `kraftfahrzeughaftpflichtversicherung`);
  `dateiname` wie `varianten` in Plan 0490; `schon_normal` und
  `schon_dateiname`: so viele davon sind schon Treffer der normalen Suche bzw.
  von S-d; `inhalt_treffer` mit `inhalt_angenommen`: so viele Treffer, davon so
  viele mit passendem Ausschnitt; `in_zweiter_anfrage` und `b_treffer`: was
  Anfrage B liefert; `inhalt_ohne_ausschnitt` mit `fundstelle_liefert`:
  Treffer ohne Ausschnitt und was der Abruf der Fundstelle liefert („Fehler
  605“ = Fehler); `inhalt_dauer_ms`, `inhaltsuche_wirft`. Geprüft je nach
  Fall: `abschnitt_titel`, `abschnitt_zahl`, `abschnitt_zahl_text` (z. B.
  „mindestens 97“), `zeile`, `abschnitt_titel_trefferfilter`, `unterzeilen`,
  `trefferfilter`, `zaehlung`, `fusszeile_mindestens`, `anfragen_size`,
  `modus`, `eigene_query_id`, `start_nach_erster_seite`,
  `nach_schreibweisen_dateiname`, `je_konto`, `anfragen_je_wort`,
  `anfragen_a_mindestens`, `zeichen_je_anfrage_hoechstens`,
  `zweite_anfrage_enthaelt`, `trefferfilter_waehrenddessen`, `auswahl_bleibt`,
  `hinweis`, `meinten_sie`, `leerzustand`, `leer_text_waehrenddessen`,
  `meinten_sie_waehrenddessen`, `haken`/`angezeigt`, `haken_danach`/
  `angezeigt_danach`, `fundstelle_markiert` und `satz` (Vorschau des
  `waehlen`-ten Treffers), `abschnitte` (bei `sortierung`),
  `zurueck_relevanz`, `anfragen_inhalt`, `verworfen`,
  `weitere_anfragen_inhalt` (nach `danach`), `gesendet_nach_neuer_suche`
  (Anfragen von S-d und S-e der alten Suche, nachdem nach `nach_ms` die
  `neue_suche` begann), `indicate_mit_feld`, `meldung` und Grund im Protokoll,
  `annahme_im_arbeiter` (`last`). Jeder Fall prüft `ui_stall` gegen
  `kein_haenger_ueber_ms` aus seinem Planschritt (Standard 100 ms). Fall
  `suchlast_ereignis`: genau ein Ereignis `suchlast` mit den `arten`, ohne
  Suchwörter und Pfade. Bericht `suchlast_wartezeit_je_art_ms` und
  `zaehlung_start_nach_erster_seite_ms`. Fall `fundstelle_doc_id`: `doc_id` mit gestelltem
  Transport als Zahl gesendet. Fall `orig_keyword`: je Art der Anfrage, ob
  `orig_keyword` gesendet wird (`service.sends_history` mit den Werten des
  Aufrufs; weitere Seiten durch Blättern; nicht ausgelöste Arten mit den Werten
  ihres Aufrufs, Bericht `beobachtet`). `bild`: Bild des Fensters.
- `echt_schreibweisen_inhalt` (`tippen`, `dateien`, `normal`, `hinweis`,
  `fehler_1600`, `hoechstens_ms_nach_erster_seite`, `bild`, `sortierung`,
  `hauptsuche_unveraendert`, `platz_wartezeit_seite_hoechstens_ms`,
  `kein_haenger_ueber_ms`, `bericht_dauer`; Abnahme S-e, echter Weg): Suche,
  S-d und S-e an der NAS (nur lesend). `dateien` müssen über S-e gefunden
  sein; kein Fehler 1600; Abschnitt höchstens `hoechstens_ms_nach_erster_seite`
  nach der ersten Seite; kein `ui_stall` über `kein_haenger_ueber_ms`. Mit
  `hauptsuche_unveraendert` zuerst dieselbe Suche ohne Schreibweisen (erste
  Seite gleich). Die erste und jede nachgeladene Seite wartet höchstens
  `platz_wartezeit_seite_hoechstens_ms` auf einen Platz. Bericht `anfragen` je Wort
  (Art A, B oder Fundstelle, Zeichen, Konto, gelieferte Treffer, Wartezeit,
  Dauer), `abschnitt_nach_ms`, `woerterbuch`, `suchlast`,
  `suchlast_wartezeit_je_art_ms`, `zaehlung_start_nach_erster_seite_ms`.
- `begriffe_fenster` (`wort`, `andere_bearbeitet`, `bleibt_gewaehlt`; Runde
  S-b3): „Weitere Begriffe und Bedeutungen …“ im Menü des Wortes öffnet das
  Fenster „Ähnliche Begriffe verwalten“ mit dem Wort rechts und links gewählt
  (ohne Rücksicht auf Groß- und Kleinschreibung; steht es nicht unter
  „Bearbeitet“, Filter „Alle“); nach `dictionary_changed` und einer Änderung
  im Begriffsspeicher bleibt es gewählt (`geoeffnet`,
  `nach_dictionary_changed`, `nach_speicher`). `andere_bearbeitet` gelten
  nur im Speicher als bearbeitet; der Schritt schreibt nichts in die
  gemerkten Begriffe. Bild des Fensters.
- `rechtschreibung_einrichtung` (`tippen`): ohne fertige Wortlisten vorläufige
  Vorschläge von Hunspell, nichts von selbst ersetzt, Hinweis im Menü.
- `suchfilter_chips` (`filter`, `breite`): zwei Suchfilter als Chips bei der
  Fensterbreite; Wörter der Zeile vollständig, gedämpfter Teil sichtbar oder im
  Tooltip von „Gesucht wird:“. Bild des Fensters.
- `suchknopf_nachladen`: gestellter Dienst liefert seitenweise und hält ab der
  zweiten Seite an: „Abbrechen“ oben, keine Zeile unter der Suchleiste,
  Fußzeile „Weitere Treffer werden geladen …“; geänderter Text „Suche
  aktualisieren“; „Abbrechen“ während des Nachladens: „Laden angehalten“ und
  „Fortsetzen“; fertig ohne Fortschritt und Knopf; vor der ersten Seite
  „Suche abgebrochen“. Seit Runde S-b1 außerdem `schnell`: 20 Seiten ohne
  Pause (`seiten`, `treffer`, `dauer_ms`, `groesste_luecke_ms` aus einem
  Herzschlag alle 2 ms, `neuzeichnungen` der Liste); Regel: Lücke höchstens
  100 ms, höchstens eine Neuzeichnung je 100 ms (plus 2). Und `zeichnen_ms`:
  Median von sieben vollständigen Neuzeichnungen der Liste bei 200 und 2.000
  Zeilen (`zeilen_200`, `zeilen_2000`; seit Runde S-b2 200 statt 20, weil
  bei 20 der sichtbare Bereich nicht voll ist); Regel: 2.000 höchstens 200
  plus 10 ms. Die Messung selbst zählt nicht als Hänger (`testlauf_work`).
  Seit Runde S-b3 `zaehltext_waehrend`: der gestellte Dienst hält die Zählung
  an; solange sie läuft, zeigt die Zusammenfassung „Universal Search: wird
  gezählt …“ (nicht „Dateizahl unbekannt“), danach die Zahl (`zaehlung`).
- `gemerkte_suche_text` (`tippen`): „Zuletzt gesucht“ und gespeicherte Suche
  enthalten den Text des Feldes (das Gemeinte) samt Zusätzen.

Seit Teil S-c hat `meinten_sie` außerdem `knopf_hervorgehoben` (Knopf mit
`primary=True`, 0452g G) und `bild_vor_klick`: das Bild ohne Treffer entsteht
vor dem Klick (`meinten-sie-ohne_treffer-vor-klick`).

Teil S-c „Wie getippt nehmen“ (Modul `testlauf_wie_getippt.py`, Plan 0481;
Entwurf `suchwoerter-0452e` H, Legende 1 und 7; mit Treffern kein Band,
Entscheidung 02.12.). Geprüft wird nur ein Wort, das in dieser
Suche von selbst ersetzt wurde (Regel C) und beim Suchstart noch ersetzt im
Feld steht: nach der ersten Seite je Wort zwei Suchen mit `size=1` und
eigener `query_id` (Getipptes, Korrektur), höchstens drei Wörter. Angebot nur,
wenn das Getippte liefert und die Korrektur nicht. `wie_getippt_angebot` und
`wie_getippt_schutz` laufen wie Plan 0480 mit erzeugtem Wörterbuch; der
gestellte Dienst liefert für eine Suche, wenn eines ihrer Wörter in `liefert`
steht, und hält Proben (`size=1`) mit `query_id` und Zeit fest. Eigene Wörter
und gemerkte Begriffe schreibt der Schritt nur in eine Datei im
Testlauf-Ordner (`begriffe-<Fall>.json`), nie in den Begriffsspeicher des Anwenders. Jeder
Schritt ist rot bei einem `ui_stall` über 100 ms.

- `wie_getippt_angebot` (`fall`, `tippen`, `liefert`, `liefert_nicht`; je Fall
  die Werte des Plans). Bericht: `proben`, `proben_size`, `query_ids`,
  `eigene_query_id`, `dauer_ms`, `ergebnis` (Protokoll der Proben:
  `angebot`, `kein_angebot`, `probe_fehler`, `text_geaendert`, `neue_suche`,
  `abgebrochen`), `angebote`, `zeile`, `protokoll`. Fälle:
  - `angebot`: Zeile „Gesucht wird“ zeigt das ersetzte Wort als `typo` mit
    „+1“ und dem Satz als Tooltip; Feld unverändert gepunktet; kein Band und
    kein Hinweis über der Liste (`band`, `hinweis`); das Wort zählt nicht für
    „Meinten Sie“ (`meinten_sie`); im Menü am Wort zuerst der Satz, unter
    „Gemeint“ „findet nichts“ und „findet Dateien“, direkt darunter „Wie
    getippt nehmen“ (`menue`, `menue_unterueberschriften`);
    `start_nach_erster_seite_ms` (Proben nach der ersten Seite). Bilder
    `wie-getippt-zeile`, `wie-getippt-menue`.
  - `klick` (`weg` `menue`): Feld wird das Getippte ohne Markierung, das Wort
    steht in den eigenen Wörtern, neue Suche ohne Angebot; erneut getippt wird
    es nicht ersetzt und nicht wellig (`erneut_feld`, `erneut_wellig`).
  - `beide_liefern`, `getippt_leer`: zwei Proben, kein Angebot.
  - `ohne_treffer` (`mitsuchen_aus`, `weg` `leerer_bereich`): „auch ‚…‘
    mitsuchen“ im Menü abwählen; die neue Suche liefert nichts; im leeren
    Bereich der Satz und der hervorgehobene Knopf „Wie getippt nehmen“
    (`satz`, `knopf`, `knopf_hervorgehoben`), Zeile weiter `typo`; Klick wie
    im Menü. Bild `wie-getippt-ohne-treffer`.
  - `selbst_gewaehlt` (`waehle` [Wort, Wahl]): unter „Gemeint“ selbst gewählt,
    keine Proben.
  - `probe_fehler` (`probe_wirft`): eine Probe scheitert; kein Angebot, keine
    Meldung, Grund `probe_fehler` im Protokoll.
  - `text_geaendert` (`probe_dauer_ms`, `waehrenddessen_tippen`): Text ändert
    sich während der Proben; Ergebnis verworfen.
  - `trefferfilter_vorrang`: der gestellte Dienst liefert für die normale
    Suche immer drei Treffer; ein Trefferfilter leert die Liste; nur dessen
    Meldung, kein Folgeangebot.
  - `kein_neues_proben` (`danach` aus `blaettern`, `sortieren`,
    `trefferfilter`): danach keine weiteren Proben (`weitere_proben`).
    Mit `ohne_proben: true` (Runde S-c2, nur in diesem Fall) derselbe
    Ablauf mit demselben gestellten Dienst und denselben Seiten, aber Proben
    aus (`typed_probes_enabled` in `search_typed.py`, danach der alte Wert):
    kein Angebot erwartet und keins geprüft (mit `angebot: false` rot, falls
    doch eins kommt), `proben` 0; `ui_stall` über 100 ms rot wie sonst.
    Bericht wie ohne den Schalter (`ui_stall_ms`, `seiten`, `proben`), dazu
    `ohne_proben`. Zweck: Vergleich, ob ein Hänger beim Nachladen von den
    Proben kommt.
- `wie_getippt_schutz` (`weg` `auswahl_merken`, `nicht_als_fehler`,
  `angebot`, `nur_wie_getippt`; `tippen`, `neustart`, `ersetzt`, `wellig`):
  Weg im Menü gehen, dann Neustart (Begriffsspeicher neu von der Platte,
  Zustände der Suche leer) und noch einmal tippen. Bericht `feld`, `zeile`,
  `wellig`, `suchanfrage`, `eigene_woerter`. Geschützt heißt: nicht ersetzt,
  nicht wellig, Feld, Zeile und Suchanfrage nur das Getippte; „wie getippt“
  ohne „merken“ gilt nur für diese Suche (danach wieder ersetzt). Bild der
  Suchleiste.
- `echt_wie_getippt` (`wort`, `korrektur_gestellt`, `angebot`, `fehler_1600`,
  `hauptsuche_unveraendert`, `angebot_hoechstens_ms`): echte Konten, nur
  lesend. Der Schritt stellt die Ersetzung (Feld zeigt `korrektur_gestellt`,
  getippt war `wort`, „mitsuchen“ an) und sucht; die Proben gehen an die NAS.
  Mit `hauptsuche_unveraendert` zuerst dieselbe Suche ohne Proben; die erste
  Seite muss gleich sein (`hauptsuche_gleich`). Bericht: `query_id` der
  normalen Suche, je Probe `art`, `query_id`, `dauer_ms`, `liefert`,
  `fehler`; `angebot_nach_ms` (erste Seite bis Ergebnis der Proben),
  `fehler_1600` (Wiederholungen und Fehler mit Code 1600 im Lauf mit
  Proben, aus dessen normaler Suche und aus den Proben; gewertet mit
  `fehler_1600: false`), `fehler_1600_vergleich` (dasselbe für den
  Vergleichslauf ohne Proben, auch was dessen Aufträge nach seinem Ende
  noch melden; nicht gewertet, Runde S-c1), `platz_wartezeit_ms` (Ereignis
  `nas_slot_wait` im Lauf mit Proben: Wartezeit auf einen der vier Plätze je
  NAS), `platz_wartezeit_seiten_ms` (je Seite des Nachladens, Auftrag
  `fetch`, deren Wartezeit in die Zeit der Proben fällt: `request`,
  `wartezeit_ms`, Summe bei mehreren Wartezeiten),
  `platz_wartezeit_seite_hoechstens_ms` (größter Wert davon; rot über
  `platz_wartezeit_grenze_ms` = 500, Abnahme S-c Punkt 10), `anfragen`.

Runde nach 0460g (Auftrag 42, Nachtrag; Modul `testlauf_runde_0460g.py`):

- `wortzeile_leer` (Punkt 1, Baukasten a4928670): leert das Suchfeld und
  misst „Gesucht wird:“ und „noch nichts eingegeben“ im Hauptfenster:
  gleiche Oberkante (`oberkante`), kein Umbruch (`umbruch`), Leertext nicht
  abgeschnitten (`leertext_breite`: Breite, Bedarf), Zeile eine Textzeile
  hoch (`zeile_hoehe`).
- `verlauf_beim_tippen` (Punkt 2): Feld leeren, hineinklicken (öffnet die
  Liste früherer Suchen, `leer_geklickt_offen`), „rech“ tippen – bei offener
  Liste an die Liste wie unter Windows. Rot, wenn die Liste nach einer Taste
  (`offen_nach_taste`) oder in den 2,5 s danach (`offen_beim_warten_ms`,
  Ergebnis der Rechtschreibprüfung) offen ist. Pfeil nach unten öffnet sie
  weiterhin (`pfeil_oeffnet`). Ursache 0460g: Qt ruft nach jedem Tastendruck
  selbst `completer.complete()` auf, nach `textEdited`; die beim Klick
  gefüllte Liste ging wieder auf. Ohne Verlauf (Einstellung aus) werden
  Klick und Pfeil nicht gefordert.
- `wortmenue_vor_suche` (Punkt 3): erzeugtes Wörterbuch, Suchdienst zählt
  nur. „Rechung“ tippen, Menü des Wortes per Klick öffnen, unter „Gemeint“
  „Rechnung“ mit Enter wählen (schließt): kein Suchauftrag, Feld „Rechnung“
  (seit S-b ersetzt), Zeile „Rechnung“ (`vor_suche`). Dann Enter im Feld: eine
  Suche (`enter`); danach Menü erneut, „Rechung · wie getippt“ mit Enter: genau
  eine Suche beim Schließen (`nach_suche_beim_schliessen`). Die zuletzt gelaufene Suche des
  Fensters wird für den Schritt beiseitegelegt und danach zurückgesetzt.
  Seit der Runde nach 0461 wartet der Schritt zuerst auf das Ende einer
  vorigen Suche und danach nur auf den eigenen Suchauftrag (nicht auf
  Zählung oder Fotos). Der gestellte Suchdienst reicht Such-, Zähl-, Foto-
  und Vorschauaufrufe nie an die NAS weiter (`gesperrte_nas_aufrufe`,
  `zaehlung` „unavailable“); Suche über weitere Konten und Fotosuche sind
  für den Schritt aus. 0461 zählte an der echten NAS, weil der gestellte
  Dienst jeden Namen weiterreichte.
- `suchknopf_laufende_suche` (Runde nach 0461b, Punkt 1): gestellter
  Suchdienst, der jede Suche offen hält (keine Anfrage an die NAS). Fall
  „unverändert“: Suche läuft, Text gleich → Knopf „Abbrechen“, Klick bricht
  ab, kein neuer Auftrag (`unveraendert`). Fall „geändert“: Suche läuft,
  anderer Text getippt → Knopf „Suchen“ bzw. „Suche aktualisieren“/„Neu
  suchen“, Klick startet die neue Suche wie Enter (`geaendert`:
  `lief_beim_klick`, `gesucht`). Leerer oder unvollständiger Text kann nicht
  neu suchen; dann bleibt „Abbrechen“.
- `netzwerk_neustart` (Punkt 5a–5c, 5e; Entwurf 0451e A–C): Fenster
  „Netzwerkfreigaben“ mit erzeugten Verbindungen, nichts wird in Windows
  verbunden oder entfernt. „docker“ (W:, nach dem Neustart nicht verbunden):
  „In Windows: nicht verbunden (W:)“, Knopf „Verbinden“, „W: entfernen …“,
  keine gelbe Meldung, kein „Adresse ändern …“, Kästchen „Beim Programmstart
  verbinden“ frei; zweimal angeklickt speichert und löscht es Freigabe und
  Laufwerk je Konto (`kaestchen_gespeichert`). Klick auf „Verbinden“ scheitert
  erzeugt (Fehler 53): „nicht erreichbar (W:)“, Detail „Verbinden um HH:MM
  fehlgeschlagen: Netzwerkpfad nicht gefunden“, gelbe Meldung „Windows
  erreicht …“, „Adresse ändern …“ sichtbar; verbunden wird mit Benutzer und
  ohne Kennwort (`verbinden_aufrufe`). Seit 0461b: „login“ (L:) scheitert
  erzeugt mit 1326 → „In Windows: nicht verbunden (L:) · Anmeldung nötig“,
  keine gelbe Meldung, kein „Adresse ändern …“ (`anmeldung_noetig`). „music“ (zugeordnet, ohne Laufwerk):
  Kästchen angehakt und gesperrt mit Hinweis „Wird als Speicherort genutzt
  (/music) …“, „Entfernen …“, „In der App: zugeordnet (/music)“. Freigabe
  mit 60 Zeichen ohne Laufwerk: „In Windows: nicht verbunden“ ohne Klammer.
  Rot bei einem Pfad in einem Knopf oder Zustand und bei abgeschnittenen
  Knöpfen in Mindestgröße (`mindestgroesse`).
- `speicherorte_anmeldungen` (Punkt 5d, Entwurf 0451e D): Seite
  Speicherorte mit erzeugten, nicht verbundenen Anmeldungen. Erwartet
  `\\nas…` „unbekannt“, „W:, Z:“, „nicht verbunden · 1 von 2 beim Start“
  (W: angehakt) und `\\192.0.2.20` mit vier Laufwerken „keine beim
  Start“; vier Spalten, Zeilenhöhe 32 (`zeilenhoehe`). Je Zeile gewählt die
  Knöpfe darunter (`knoepfe`): Drive Client „Verbinden“ und „Abmelden …“
  gesperrt; nicht verbundene Anmeldung beide frei; keiner hervorgehoben.
  Klick auf „Verbinden“ ruft das erzeugte Backend ohne Abfrage für W: und Z:
  auf, mit Benutzer und Kennwort des Kontos (`verbinden`, seit 0461b). Ohne
  Kennwort im Schlüsselbund (seit 0461b, 9): erst Windows ohne Benutzer und
  Kennwort fragen; lehnt es ab, seit 0461b (12) Meldung „Windows hat für
  <Server> keine Anmeldedaten gespeichert, und in der App ist für <Konto>
  kein Kennwort gespeichert. Die Freigabe einmal im Explorer mit
  „Anmeldedaten speichern“ verbinden oder in der App „Kennwort merken“
  wählen.“ (`ohne_kennwort`);
  hat Windows Anmeldedaten, verbunden ohne Meldung
  (`windows_anmeldedaten`). Seit 0461b, 10 öffnet der Schritt die Seite vor
  dem Füllen (wie die App) und ist rot, wenn „Konto“ oder „Zustand“ gekürzt
  sind (`gekuerzt`). Seit 0461b (11) meldet der Schritt die Einstellungen
  (modal) als eigenes Fenster an (`surface_dialogs`), schließt sie am Ende und
  wartet, bis sie weg sind (`geschlossen` in ms); ebenso `netzwerk_neustart`. Prüfstatus einer Zuordnung über ein nicht verbundenes
  Laufwerk: „Z: nicht verbunden“ (`pruefstatus`).
- `netzwerk_programmstart` (Punkt 5c; Runde nach 0461b, 4 und 6): Seit 0461b
  verbindet der Start mit Benutzer und Kennwort des Kontos aus dem
  Schlüsselbund (ohne Kennwort still `ohne_kennwort`, kein Aufruf); als
  „zugeordnet“ zählen auch ein Synology-Drive-Ziel auf dem Laufwerk (`Q:\Drive`)
  und ein UNC-Ziel über einen anderen Namen derselben NAS (IP). Das Ereignis
  mit `phase` „ende“ nennt zusätzlich `geprueft`, `nicht_verbunden` und
  `zuordnungen`. Ein Fehler 1326 heißt „Anmeldung nötig“, 53 „nicht
  erreichbar“. Seit Punkt 9 der Runde nach 0461b: ohne Kennwort der App
  verbindet der Start ohne Benutzer und Kennwort, nicht interaktiv, mit den
  in Windows gespeicherten Anmeldedaten (`weg` „windows“, sonst „app“); erst
  wenn Windows ablehnt, gilt `ohne_kennwort` (K: lehnt ab, S: hat
  Anmeldedaten, `wege`). Unter Windows die Zusammenfassung von
  „Beim Programmstart verbinden“ dieses Starts (`start`: Anzahl, Ergebnis,
  je Verbindung Laufwerk, Ergebnis, Code, Dauer; wartet bis 30 s). Danach
  Regeln mit erzeugten Verbindungen (`erzeugt`): angehakte und zugeordnete
  nicht verbundene werden verbunden, verbundene und nicht gewählte nicht,
  fehlendes Kennwort still übersprungen (`ohne_kennwort`), ein Fehlschlag
  merkt „nicht erreichbar“; ein Ereignis `share_autoconnect` je Verbindung
  und eines mit `phase` „ende“.

`begriffe_unveraendert` (letzter Schritt der Pläne 0400, 0430, 0440)
vergleicht den Begriffsspeicher des Anwenders (eigene Wörter, bearbeitete Begriffe,
Merk-Auswahlen) mit dem Stand beim Start des Testlaufs (Teil P4). Was ein
Schritt hinzugefügt hat, wird entfernt und als Fehler gemeldet; der Bericht
nennt nur Anzahlen, keine Wörter.

`diagnose_teilen` (Auftrag 45 P5) legt erfundene Fehlereinträge mit Pfad,
Freigabe, Datei, Host, Adresse, E-Mail und zitiertem Suchtext an, öffnet
Einstellungen → Diagnose und klickt „Diagnose teilen“: der Text in der
Zwischenablage beginnt mit der App-Version, enthält keinen dieser Werte und
keinen Benutzernamen des Geräts, dafür die Platzhalter `[Pfad]`, `[Datei]`,
`[Host]`, `[Adresse]`, `[E-Mail]` und `[Text]`. Danach mit „Vollständig teilen“:
der Pfad steht drin, und die Wahl ist anschließend wieder aus. Zwischenablage
und Fehlerliste werden wiederhergestellt; der Bericht nennt nur Anzahlen
(`diagnose_bereinigt_lecks`, `diagnose_platzhalter_fehlen`) und Wahrheitswerte.

`speicherorte_kontowechsel` legt unter Konto B eine Zuordnung an, wechselt zu
A, lädt die Einstellungen neu und wechselt zurück: die Zuordnung ist da und
ungespeichert; die Fußzeile nennt „Ungespeichert: Konto B (1 Zuordnung)“,
Speichern schreibt beide Konten, Abbrechen verwirft alle Entwürfe (Teil M3).

`smb_besitzer` prüft mit erzeugten Diensten die Zuordnung einer
SMB-Anmeldung zu einem Konto (Teil M1): `\\name\home` wird mit dem
File-Station-Inhalt von `/home` jedes Kontos derselben NAS verglichen; ein
Windows-Benutzer wie „MicrosoftAccount\x“ spielt keine Rolle, ohne eindeutigen
Treffer bleibt der Besitzer unbekannt und nichts wird gesperrt.

`netzwerkfreigabe_konto` prüft mit erzeugtem Windows-Backend: Verbinden mit
Benutzer und Kennwort des Kontos, bei Fehler 1219 über einen freien Namen
derselben NAS mit Hinweis, sonst die Meldung „Windows erlaubt je Servername
nur eine Anmeldung …“; eine Verbindung eines anderen Kontos erscheint im
Ordnerbaum als „verbunden als <Benutzer>“. Die echte Windows-Verbindung bleibt
Handprüfung. Der Schritt `dialog` meldet zusätzlich `konto` (Zeile „Konto:“).

`karten_ansicht` beginnt immer in der Listenansicht (`start_ansicht` im
Bericht); der Start in der Kartenansicht ist Gegenstand von `karten_start`.
Zusätzlich: Kartenmenü nach `kartenkopf-0447` Fall C (`kartenmenue`), ⋯ öffnet
das native Menü, Klick auf ein Einzelfoto filtert die Liste auf dieses Foto
(Chip „Kartenfoto: <Dateiname>“).

`rechtschreibung_einstellungen` prüft die gespeicherte Einstellung und
die beiden Ortsaktionen mit synthetischen Koordinaten.

`nas_verwalten` prüft den Assistenten, das Entfernen einer NAS und
den Schutz der letzten NAS in einer eigenen temporären Konfiguration.

## Sprache der Oberfläche (Plan 0650, Auftrag 43 Teil A)

Im Plankopf kann `sprache` auf `de`, `en` oder `pseudo` gesetzt werden. Vorgabe ist `de`.
Die vorgeschaltete Zustimmung folgt der normalen App-Sprache. Ein Plan nur mit den drei
folgenden Aktionen benötigt nach der ausdrücklich erteilten Zustimmung keine NAS-Sitzung.

| Aktion | Parameter | Messwerte und Abnahme |
| --- | --- | --- |
| `sprachpruefung` | `fenster` ist `testlauf_zustimmung`, `ueber`, `vorschau`, `hauptfenster`, `ocr`, `filterleiste`, `suchbedingungen`, `pdfpruefung`, `netzdialoge`, `einrichtung`, `einstellungen`, `einstellungen_konten` oder `rest_b` | Öffnet das Fenster in der Pseudosprache und meldet `texte`, `texte_ohne_klammern`, `abgeschnitten_ohne_tooltip` und `ausserhalb`. Alle drei Beanstandungslisten müssen leer sein. Elemente innerhalb eines Scroll-Viewports, die über die Fenstergrenze hinausragen, zählen separat unter `ausserhalb_in_bildlaufbereichen`. |
| `textvergleich` | dieselben Werte für `fenster` | Öffnet das Fenster auf Deutsch. Für die Dialoge gilt `texte_0440` als Referenz einschließlich Fenstertitel. Die Versionsnummer im Über-Dialog folgt der getesteten Version. Für Vorschau und Hauptfenster vergleicht der Testlauf die Zustände mit `texte_referenz` aus `tests/fixtures/texte_de/`. `unveraendert` muss wahr sein. Das Hauptfenster nutzt einen Demo-Dienst mit erfundenen Treffern und temporären Einstellungen. Für `ocr` gilt `tests/fixtures/texte_de/ocr.json`, für `filterleiste` `tests/fixtures/texte_de/filterleiste.json`, für `suchbedingungen` `tests/fixtures/texte_de/suchbedingungen.json`, für `pdfpruefung` `tests/fixtures/texte_de/pdfpruefung.json`, für `netzdialoge` `tests/fixtures/texte_de/netzdialoge.json`, für `einrichtung` `tests/fixtures/texte_de/einrichtung.json`, für `einstellungen` `tests/fixtures/texte_de/einstellungen.json`, für `einstellungen_konten` `tests/fixtures/texte_de/einstellungen_konten.json`, für `rest_b` `tests/fixtures/texte_de/rest_b.json`. |
| `sprachneustart` | optional `sprache` mit `en` (Vorgabe), `de` oder `auto` | Startet einen separaten Demo-Prozess mit temporären Einstellungen und deaktiviertem Suchverlauf. Klickt auf „Jetzt neu starten“ und prüft nach dem Prozesswechsel `vorher` und `nachher` mit Fenstergeometrie, eingegebenem Text, ausgeführter Abfrage und Trefferanzahl. Meldet `sprache`, `geladen` und `wiederhergestellt`. |

Alle Textabzüge (`textvergleich` und `sprachpruefung` für jedes Fenster) laufen im
gemeinsamen Rahmen `isolated()` aus `document_search/snapshot_isolation.py`: Profil- und
Programmordner sowie `PATH` zeigen auf einen leeren temporären Ordner, Programmordner und die
erfundenen Windows-Programmpfade der Abzüge sind nicht lesbar, die Ablage für Spaltenbreiten und
Trennergrößen und die Ablage früherer Versionen (unter Windows die Registrierung) sind leere Dateien,
Netz und Registrierung sind gesperrt, Diagnoseereignisse gehen in ein temporäres Protokoll. Zahlen
stehen im Format der Referenzen („C“), nicht im Format der Region des Rechners. Neue Aufträge der
Abzugsfenster werden dem Testlauf nicht gemeldet, ihre (erfundenen) Fehler erscheinen also nicht unter
`ausnahmen` oder `oberflaechenfehler`; die Suchen eines Abzugs haben einen eigenen Lastbericht
(`suchlast`), der nirgends geschrieben wird. Ein Rechner mit gespeicherten Einstellungen, installierten
Programmen und Wörterbüchern liefert so dieselben Texte wie ein leerer CI-Rechner; danach ist alles wie
vorher. `sprachpruefung` misst erst, wenn sich die Geometrie des Fensters nicht mehr ändert, und nennt
in `text_geometrie` den Messzweig (`branch`) und die benötigte Größe (`needed_width`, `needed_height`).
`tests/test_snapshot_isolation.py` (mit `_2` und `_3`) prüft jeden Abzug mit leerem und mit einem erfundenen
vollen Profil neben einem benutzten Hauptfenster, den Fall mit vollem Profil wie im Testlauf in einer
laufenden Ereignisschleife; `tests/test_snapshot_desktop.py` misst Filterleiste, Suchbedingungen und
Hauptfenster unter Windows mit dem echten Plattform-Plugin.

Für `ocr` baut der Testlauf offscreen mit erfundenen Daten die OCR-Rückfrage
vor dem Start (mit und ohne geschützte, unlesbare und abweichende Dateien,
Formulare, Anhänge, Passwort), „OCR-Sprachmodelle verwalten“ (installiert,
fehlend, Download läuft, Fehler, leere Auswahl, Pakete), die Ablage, die
Sprachauswahl und „Nicht abgeschlossene OCR“ auf. Er erfasst die Meldungen aus
`document_search/ocr` für Fortschritt, Fehler, Zeitlimit, fehlende Programme,
Programmprüfung sowie Sprach- und Modellzustände. Pfade, Sprachcodes,
Programmnamen und Zahlen der erfundenen Daten bleiben ohne Pseudoklammern.

Für `filterleiste` startet der Testlauf das Hauptfenster offscreen auf dem
Demo-Dienst mit erfundenen Treffern (Dateitypen, NAS-Ordner, Trefferquellen,
Besitzer, Papierkorb) und temporären Einstellungen. Erfasst werden die
Seitenleiste „Trefferfilter“ vor der ersten Suche, ohne Treffer, mit Treffern,
mit zugeklappten und aufgeklappten Abschnitten, mit Suchfeld in einer Facette,
mit mehreren Konten, mit Auswahl in mehreren Facetten, mit Filtern ohne Treffer
und nach „Zurücksetzen“; die Chips der aktiven Trefferfilter über der Liste; die
Suchfilter-Chips einzeln, markiert, mit Warnung, ungeprüft, mit Überlauf und
aufgeklappt; die Filterauswahl mit Synonym und ohne Fund sowie die Kontextmenüs
einer Facette, eines Chips und einer ODER-Gruppe. Kontextmenüs werden ohne
`exec()` aufgebaut; der Abzug öffnet kein modales Fenster. Die Texte der
Suchbedingungen in den Chips und ihre Hinweise, die Feldnamen der
Filterauswahl, der Abschnitt „Photos“ und der Tooltip zum Aufklappen eines
NAS-Ordners gehören zu späteren Teilen und bleiben in der Pseudosprache
ausgenommen. Erfundene Werte wie Endungen, Ordner, Besitzer und Zahlen bleiben
ohne Pseudoklammern. Vor jeder Aufnahme wartet der Abzug, bis keine
Filteränderung, keine getippte Endung und keine Facettenzählung mehr aussteht.

Für `suchbedingungen` baut der Testlauf offscreen mit erfundenen Werten und
ohne NAS „Alle Suchfilter“ auf: leer, mit Bedingungen jeder Feldart
(Datum, Zeitraum, „in den letzten N Tagen“, Größe, Synology-Kategorie,
Endungen, Besitzer, Text, Zahl, Dauer, Blende, ODER-Gruppe, ausgeschlossene
ODER-Gruppe, Treffertyp, Kennzeichnungen), mit den Vergleichsmenüs jeder
Feldart einschließlich gespeicherter und technischer Vergleiche, mit
markierten Bedingungen, nach „ODER-Gruppe bilden“ und „Rückgängig“, mit
aufgeklappter Suchlogik, in der Ansicht „Synology-Code“, mit ungültiger
Eingabe samt Meldung, mit widersprüchlichen Bedingungen, mit unvollständiger
Eingabe und an der Grenze von 64 Bedingungen. Dazu kommen der Dialog
„Suchfilter“ für einzelne Feldarten, „Ähnliche Begriffe verwalten“ mit und
ohne Vorschläge und ohne Fund, die Auswahl ähnlicher Begriffe der
Seitenleiste (mit Bedeutungen, Übersetzung, Reserve, Ausschluss, unbekanntem
Wort, ungültiger Eingabe, Wörterbuchfrage und ausgeschaltet), „Meine Suchen“
leer und gefüllt mit Verlauf, die Rückfragen beim Löschen, Merken und Leeren,
„Suche speichern“ mit vergebenem und leerem Namen und die Suchhilfe.
Meldungen werden aufgezeichnet statt gezeigt; die übrigen Fenster meldet der
Abzug beim Testlauf-Schritt an. Der Abzug schreibt keine Diagnose-Ereignisse
`failure`. Erfundene Werte wie Namen, Endungen und Zahlen bleiben ohne
Pseudoklammern.

Für `pdfpruefung` öffnet der Testlauf „PDF-Prüfung und OCR“ offscreen mit
temporären Einstellungen, temporärem Prüfcache und kleinen erzeugten PDFs. Er
erfasst den leeren Dialog, die Ordnerauswahl, eine laufende Prüfung mit
Fortschritt, den Abbruch, die Ergebnisse mit allen Ergebnisarten, Hinweisen und
Schutzarten, die Filter und ihre Menüs, „Keine Treffer“, die Kontextmenüs der
Ergebnisliste, die Rückfrage „Gründlich prüfen“, die Vorschau einer Seite mit
Seitenliste, Schritt 3 mit OCR in der App und mit externem Programm (anderes
Programm und ABBYY-Aufgabe), Übergabe und Ablage mit Erfolg und mit Fehler, die
Rückgabeliste in allen Zuständen und die OCR-Ergebnisse eines Laufs. Die
Arbeitsthreads (Prüfung, Auswahlprüfung, OCR, Wiederherstellung, Austausch,
Probeerkennung) laufen ohne eigenen Thread mit ersetzten Abhängigkeiten; ihre
Meldungen, die Gründe der PDF-Analyse, Schutz- und Hinweisbezeichnungen sowie
Titel und Dateifilter der Dateidialoge stehen unter `messages_*`. Synthetische
Fehler erreichen das Diagnoseprotokoll nicht. Modale Fenster des Abzugs gehören
zum Testlauf-Schritt. Pfade, Dateinamen, Programmnamen, Datum, Uhrzeit,
Dateigrößen und Zahlen der erfundenen Daten bleiben ohne Pseudoklammern.

Für `netzdialoge` öffnet der Testlauf „Netzwerkfreigaben“, „Speicherort
hinzufügen/bearbeiten“, „NAS-Ordner auswählen“ (auch als „Netzwerkfreigaben
einrichten“) und „NAS prüfen“ offscreen mit erfundenen Konten, Freigaben,
Windows-Verbindungen und Adressen aus den Dokumentationsnetzen. Er erfasst die
Netzwerkfreigaben beim Lesen, leer, gefunden mit und ohne Laufwerk, mit allen
Zugriffsrechten, gemerkt und nach gescheitertem Verbinden (nicht erreichbar,
Anmeldung nötig, anderer Fehler), mit Fehlern (NAS nicht gefunden, geöffnete
Dateien, ungültige Adresse, belegter Servername, fehlendes Kennwort), mit
öffentlicher Adresse, Adressfrage, Anmeldung eines anderen Kontos und nach
Verbinden und Entfernen; die Zuordnung mit Vorschlag aus Synology Drive,
gültigem, unerreichbarem und unvollständigem Pfad, Konflikt mit einem
vorhandenen Ziel, Netzwerkfreigabe ohne und mit Verbindung, Verbinden mit
Hinweis und Fehler, gebundenem Drive Client und ohne Prüfung; den NAS-Ordnerbaum
beim Laden, mit Unterordnern, leeren Ordnern, Grenze und Ladefehler sowie die
Einrichtung von Netzwerkfreigaben mit vorhandenen Zuordnungen; „NAS prüfen“ mit
allen Ampelwerten, Hinweisen zum Prüfstand und den Fehlern des Prüflaufs; dazu
die Ordnerauswahl der Filterleiste. Aufgaben laufen über einen erfundenen
Controller im GUI-Thread; Rückfragen, Menüs, Feld- und Dateidialoge werden
aufgezeichnet statt gezeigt, Meldungsfenster unter `*_prompt_*`, Titel und
Warnungen der Dateidialoge unter `messages_mapping`. Fenstergrößen und
Teilerpositionen liegen in temporären Einstellungen. Es wird weder die NAS noch
ein Windows-Pfad gelesen; synthetische Fehler erreichen das Diagnoseprotokoll
nicht. Modale Fenster des Abzugs gehören zum Testlauf-Schritt. Pfade,
Rechnernamen, Adressen, Laufwerksbuchstaben und Kontonamen der erfundenen Daten
bleiben ohne Pseudoklammern.

Für `einrichtung` baut der Testlauf offscreen mit einem Demo-Hauptfenster,
temporären Einstellungen und erfundenen Werten die Einrichtungshilfe auf: jede
Seite, die Verbindung während der Prüfung, erreichbar, gescheitert und ohne
Adresse, die Anmeldung während der Prüfung, gescheitert, mit
Zwei-Faktor-Rückfrage samt falschem Code und angemeldet, die Zugangswege der
Konten mit Fehler, die Programme mit verfügbarem Update und die Zusammenfassung
fertig und mit laufender Programmeinrichtung. Dazu kommen die Übersicht der
Einrichtung (Stand, geprüft, Prüfung gescheitert, jeder Schritt), der
Anmeldedialog, Fußzeile und Rückfragen des Einstellungsfensters (ungespeichert,
ungültig, Frage mit drei Knöpfen vor einer Programmaktion), die Programmseite
mit Updates und Links, die Programmpfade, die Programmtabelle und die
Programmverwaltung mit installierten, fehlenden, veralteten, fehlerhaften und
laufenden Programmen, das Update-Banner beim Start, der Zwischenspeicher leer,
gefüllt, mit Auswahl, mit nicht gelöschten Dateien und der Rückfrage beim Leeren
sowie die ABBYY-Verarbeitungsaufgaben ohne und mit Aufgaben. Unter
`tool_messages` stehen Zustände und Meldungen der Programmprüfung, Installation,
Aktualisierung und Deinstallation, die Rückfragen vor Installation und
Deinstallation und die Zusammenfassung der Programmeinrichtung. Die
Programmzustände kommen aus den echten Prüfungen mit erfundenen Antworten für
Befehle, Registry und Release-Quellen; Ergebnisse der Arbeitsthreads gehen ohne
Thread an die Steuerung. Kein Programm, kein Netz und keine NAS werden erreicht,
synthetische Fehler erreichen das Diagnoseprotokoll nicht. Modale Fenster werden
aufgezeichnet statt gezeigt, die übrigen gehören zum Testlauf-Schritt.
Seiten anderer Teile (Speicherorte, Anmeldefelder) werden in den Folgezuständen
nicht erneut erfasst. Pfade, Programm- und Produktnamen, Versionen, Datum,
Uhrzeit und Zahlen der erfundenen Daten bleiben ohne Pseudoklammern.

Für `einstellungen` baut der Testlauf offscreen mit einem Demo-Hauptfenster,
temporären Einstellungen und erfundenen Werten das Einstellungsfenster auf: die
Navigation als Seitenliste und als kompakte Auswahl mit allen Einträgen, die
Seiten Allgemein, Verbindung, Suche, Photos, Dateien und Downloads,
Dokumentenverarbeitung, Programme und Updates sowie Diagnose und Entwicklung mit
Vorgabewerten und geänderten Werten. Dazu kommen die Sitzung verbunden, mit
abgeschaltetem Offenhalten und ohne DSM, die Wörterbücher nicht geladen, bereit,
aus LibreOffice, veraltet, ladend, in Prüfung und mit Fehler (Suchseite und
Wörterbuchzeilen der Programmtabelle), jede OCR-Engine und jede Voreinstellung
für OCR-Aufträge, ein PC mit einem Kern und gemessener Dauer, der Bestand der
PDF-Prüfungen gefüllt und nicht prüfbar mit der Rückfrage beim Leeren, die
Programmpfade mit offenem, geprüftem und gescheitertem Entwurf, die Diagnose mit
leerer und gefüllter Fehlerliste samt geteiltem Bericht und ein ungültiger Wert
mit Meldung. Titel und Dateifilter der Dateidialoge stehen unter `filedialogs`,
Meldungsfenster unter `dialog`. Hintergrundaufträge laufen ohne Thread mit
erfundenen Antworten, Zeitgeber sind angehalten, Prozessor, Arbeitsspeicher,
Browser und Uhrzeit fest. Zahlen stehen im C-Gebietsschema, Pfade ungekürzt mit
`/`, die Hunspell-Zeile der Wörterbücher (mitgeliefert unter Windows, System unter
Linux) fehlt im Abzug; so gilt die Referenz auf jedem System. Die Seiten Konten und Speicherorte sowie NAS-Liste und
Anmeldung der Verbindungsseite gehören zu einem anderen Teil (D2a) und erscheinen
nur als Navigationseintrag. Kein Programm, kein Netz und keine NAS werden
erreicht, synthetische Fehler erreichen das Diagnoseprotokoll nicht. Modale
Fenster werden aufgezeichnet statt gezeigt, die übrigen gehören zum
Testlauf-Schritt. Pfade, Programm-, Produkt- und Sprachnamen, Versionen, Datum,
Uhrzeit und Zahlen der erfundenen Daten bleiben ohne Pseudoklammern.

Für `einstellungen_konten` baut der Testlauf offscreen mit einem
Demo-Hauptfenster, temporären Einstellungen und erfundenen Konten die Seiten
„Konten“, „Verbindung“ und „Speicherorte“ des Einstellungsfensters auf: die
Kontenliste leer und mit drei Konten (abgelaufene Sitzung, deaktiviertes Konto,
Kennwort gespeichert, nicht gespeichert und nicht lesbar, Hinweise bei
ungespeicherten Einstellungen, gescheiterter Aktion und doppeltem Konto), den
Assistenten „NAS-Konto hinzufügen“ je Schritt mit gültigen und fehlenden
Angaben, erkannten und nicht erkannten Webadressen, gescheiterter Anmeldung und
Zwei-Faktor-Feld, die NAS-Seite (erreichbar, in Prüfung, nicht erreichbar, ohne
Kontoverwaltung, nur eine NAS), die gespeicherten und verwaisten Anmeldungen
samt Rückfragen und der Bereinigung alter Laboranmeldungen, die Speicherorte
mit lokalen und Netz-Zuordnungen, jedem Prüfergebnis, den Schritten beim Lesen
der NAS-Ordner, Fehlern, Windows-Anmeldungen mit ihren Knöpfen und Rückfragen,
die Kontozeile mit Menü und die Legende der Speichersymbole. Hintergrundaufgaben
werden mit erfundenen Antworten im GUI-Thread beantwortet; weder NAS noch Netz,
Windows-Anmeldeinformationsspeicher oder Windows-Verbindungen werden erreicht,
synthetische Fehler erreichen das Diagnoseprotokoll nicht. Modale Fenster werden
aufgezeichnet statt gezeigt, die übrigen gehören zum Testlauf-Schritt. Der
Abschnitt „Gilt für alle NAS und Konten“ der Verbindungsseite gehört zu Teil D2b
und wird nicht erfasst; dessen Texte in den erfassten Abschnitten zählen nicht als
fehlende Übersetzung. Adressen, Konto- und Ordnernamen, Pfade, Datum und Uhrzeit
der erfundenen Daten bleiben ohne Pseudoklammern.

Für `rest_b` baut der Testlauf offscreen die übrigen Fenster aus Teil B von
Auftrag 43 mit erfundenen Werten auf: die Dateiaktionen (nicht lesbarer Treffer,
Prüfung des Zugriffswegs, doppelter Auftrag, zu viele Aufträge, Rückfragen zum
Laden über das Netz, über die Netzwerkfreigabe und bei vollem Zwischenspeicher mit
File Station, Abbruch und Öffnen, Kopie aus dem Zwischenspeicher, Vorschau- und
Download-Grenze, fehlender Zugriffsweg, Ordner lokal oder in File Station, Download
mit „Im Ordner zeigen“), die Fotokarte in einem Demo-Hauptfenster (ohne WebView2,
ohne Qt Quick, Laden, Fehler beim Laden, eigenes Fenster, Liste ohne passende
Treffer) samt den Hinweisen in der Karte (mit und ohne Orte, Auswahl außerhalb
oder ohne Ort), die Fotofilter und die Orte mit und ohne Suchfeld, die
Tastenkürzel, die Lizenzinformationen mit und ohne Wörterbuch, den verzögerten
Dialog beim Laden und nach einem Fehler, das Startbild je Schritt, nach einem
Update und bei übernommenen Einstellungen, die Auswahl der Verfügbarkeit mit
geänderten Treffern und die Statuszeile beim Schließen des Hauptfensters.
Aufgaben laufen im GUI-Thread mit erfundenen Antworten, Programme werden nicht
gestartet, Downloads nicht geschrieben, Netz und NAS nicht erreicht; synthetische
Fehler erreichen das Diagnoseprotokoll nicht. Rückfragen werden aufgezeichnet statt
gezeigt, die übrigen Fenster gehören zum Testlauf-Schritt. Dateinamen der
Lizenztexte, Ortsnamen, Pfade, Programm- und Produktnamen, Versionen und Zahlen
bleiben ohne Pseudoklammern.

Die Fensterprobe zur Zustimmung zeigt einen eigenen Dialog. Der Startdialog des Testlaufs
wird weiterhin persönlich am Bildschirm bestätigt. Für die Startzeit bleibt `echt_start` in
Plan 0500c zuständig.

## Pläne ohne NAS im CI (Auftrag 48)

Pläne, deren Schritte keine NAS brauchen (`sprachpruefung`, `textvergleich`,
`sprachneustart`, `zeichnen`), laufen bei jedem Pull Request im CI-Job
`testlauf-windows` auf einem Windows-Rechner. Fehler fallen so im CI auf und nicht
erst am Rechner des Eigentümers.

**Plan aufnehmen:** den Dateinamen des Plans aus `tests/fixtures/pruefplaene/` als
eigene Zeile in `tests/fixtures/pruefplaene/ci-plaene.txt` eintragen; `#` leitet einen
Kommentar ein. Ein Plan mit einem NAS-Schritt wird abgewiesen, bevor etwas startet
(`tests/test_pruefplaene_ci.py` prüft die Liste auch unter Linux). Die Liste gehört wie
die Pläne dem Lead.

**Ablauf:** `tests/test_pruefplaene_ci.py` startet je Plan und Skalierung einen eigenen
Prozess mit `QT_QPA_PLATFORM=windows` und `QT_SCALE_FACTOR` 1, 1.25 und 1.5. Darin führt
`run_plan` aus `document_search/testlauf_inprocess.py` den Plan über denselben Läufer aus
wie `start.cmd --testlauf`, mit `DemoService`. Profil, Einstellungen und Layout-Speicher
liegen in einem temporären Ordner wie bei `isolated()`; Netz und Registrierung sind
gesperrt. `run_plan` gibt es nur für Tests: kein Schalter, keine Umgebungsvariable. Die
Zustimmung von `--testlauf` gilt unverändert.

Der Test scheitert, wenn ein Schritt ein nicht leeres Feld `fehler` hat, ein Schritt im
Bericht fehlt oder der Lauf nicht startet. Die Meldung nennt Plan, Skalierung, Schritt und
Fehler. Unter Linux und ohne `QT_QPA_PLATFORM=windows` (etwa im Job `test`, der offscreen
läuft) wird er übersprungen. Lokal unter Windows:

```powershell
$env:QT_QPA_PLATFORM = 'windows'; $env:SDS_TEST_PATTERN = 'test_pruefplaene_ci.py'
python scripts/run_tests.py
```

Danach ein neues PowerShell-Fenster nehmen oder beide Variablen löschen, sonst gelten sie
für spätere Starts weiter.

**Bericht:** je Lauf `build/testlauf-berichte/<plan>/skalierung-<skalierung>/` mit
`bericht.json`, `diagnostics.log` und `probe.log` (Ausgabe des Prozesses). Im CI lädt der
Job diese Ordner immer, auch bei Erfolg, als Artefakt `testlauf-berichte` hoch
(Aufbewahrung 14 Tage; Actions-Lauf → „Artifacts“). Alle Werte darin sind erfunden.

**Abweichungen im CI:** Läuft ein Schritt im CI anders als am Rechner (fehlende Schriften,
anderer Desktop), wird die Prüfung nicht gelockert. Der Schritt kommt mit Begründung in
`EXCEPTIONS` in `tests/test_pruefplaene_ci.py` (Plan, Skalierung oder `*`, Schrittnummer),
die Ursache in die PR-Beschreibung. Schritte einer Ausnahme, die wieder bestehen, nennt der
Test im Log („remove them from EXCEPTIONS“).

Stand Auftrag 48: Der Windows-Runner hat einen Bildschirm von 1024 × 768 Pixeln (bei 125 %
logisch 819 × 576 verfügbar, bei 150 % 683 × 480), `Set-DisplayResolution` ändert das nicht. Die
Fenster der Textabzüge sind bis zu 1400 × 850 groß; Qt verkleinert sie auf den Bildschirm. Darum
stehen für Plan 0650 bei 125 % und 150 % die Fenster mit schmalem Layout, umbrochenen oder
abgekürzten Texten in der Ausnahmeliste, bei allen Skalierungen `sprachneustart` (das
wiederhergestellte Fenster passt nicht in die verfügbare Höhe und rückt nach oben). Bei 100 %
bestehen alle Fensterschritte.

## Startbild und Startmessung (Plan 0500c, Auftrag 42 Q-c)

Das Startbild ist ein eigener Prozess (`main.py --startbild -`) mit
`kit.StartScreen`. Es liest Textzeilen von seiner Standardeingabe (Protokoll in
`document_search/startbild.py`) und endet bei „fertig“, wenn der Kanal schließt
oder der Prozess aus der letzten Zeile `pid` nicht mehr läuft. Der Testlauf
startet selbst kein Startbild; die Aktion `startbild` startet es gezielt, hält
eine eigene Seite des Kanals offen und fragt darüber den Zustand ab
(`zustand`, `bild`). Außer bei `haenger` läuft dazu ein echter
`main.py --startmessung` mit leerem Einstellungsordner in einem Temp-Ordner
(keine Anfrage an die NAS, keine Spur in den eigenen Einstellungen). Mit
`--startmessung` endet `main.py` direkt nach `window.show()` und meldet
`fertig_um`, die Dauer je Schritt und `app_ready` als JSON-Zeile.
Die erste Zeile ist `{"pid": …}` mit der eigenen Prozessnummer (Runde
Q-c1): Unter Windows startet `python.exe` der virtuellen Umgebung das echte
Python als eigenen Prozess; der Testlauf vergleicht und beendet diesen.
Der Kanal trägt Schlüssel (`schritt laden`, `schritt einstellungen uebernehmen`);
das Startbild zeigt sie in seiner Oberflächensprache und Texte älterer Sender
unverändert. Sein Zustand meldet neben den Texten (`schritte`) die Schlüssel
(`schluessel`, `schluessel_verlauf`). Startbild und Testlauf können in
verschiedenen Sprachen laufen; verglichen werden deshalb die Schlüssel. Die
deutschen Schritttexte der Prüfpläne (`schritte`, `schritte_beginnen_mit`)
übersetzt `testlauf_startbild.step_keys` in Schlüssel.

- `startbild`, `fall: ablauf`: Schritte aus `main.py` wie vom Bootstrap
  (Kanal per Umgebungsvariable). Prüft die Schritte `schritte` in
  Reihenfolge, 460 × 250 px, das Schließen höchstens
  `schliesst_bei_fertig_ms` nach „fertig“; `bild: true` legt Zustand A
  (`NN-startbild-a.png`, nur das Startbild) in den Bericht.
- `fall: hauptprozess_endet`: `main.py` wird während „Programmteile laden …“
  beendet; der Kanal des Testlaufs bleibt offen, das Startbild muss über
  die PID innerhalb von `schliesst_nach_ms` enden.
- `fall: haenger`: Der Testlauf ist selbst der Hauptprozess, mit dem
  Lebenszeichen-Thread aus `main.py`. Der Hauptthread steht `stillstand_s`
  Sekunden an einer Stelle (`startbild_stillstand`); kurz vor dem Ende muss
  das Startbild Zustand D zeigen (`zustand: keine_rueckmeldung`, Bild
  `NN-startbild-d.png` bei `bild: true`), danach verschwindet der Hinweis mit
  dem nächsten Lebenszeichen.
- `fall: dialog_vorher`: Die Übernahme alter Daten scheitert (kaputte
  `pdf-audit.sqlite` im Temp-Ordner); `main.py` schließt das Startbild vor
  dem Dialog und meldet `startbild_zu` (`geschlossen_vor_dialog`).
- `fall: update_lang` (Runde Q-c1): echter Bootstrap mit `--update`
  (`python -m document_search.testlauf_update_lang`); der Update-Schritt ruft
  kein git auf, sondern wartet `update_dauer_s` Sekunden (ohne Netz, ohne
  Änderung am Checkout). Der Bootstrap sendet währenddessen jede Sekunde
  „lebt“; erwartet wird kein „Keine Rückmeldung“ (`keine_rueckmeldung:
  false`), „Update laden …“ sichtbar und die Schritte beginnend mit
  `schritte_beginnen_mit`. Ohne virtuelle Umgebung im Checkout (Entwicklung)
  gilt das laufende Python als Umgebung (`stellung.umgebung: gestellt`).
- `echt_start` kopiert den eigenen Einstellungsordner ohne Protokolle,
  Zwischenspeicher, Browserprofile und Kartenkacheln in einen Temp-Ordner und
  startet `main.py --startmessung` abwechselnd ohne (`--ohne-startbild`) und
  mit Startbild, je `wiederholungen`-mal. Gemessen wird vom Prozessstart bis
  `window.show()`; Median je Art, Mehrkosten höchstens
  `mehrkosten_startbild_hoechstens_ms`. `app_ready: true` verlangt
  `imports_ms`, `aufbau_ms`, `elapsed_ms` und `startbild` in `app_ready`.
  Ohne Anmeldung, Prüfungen und Speichern; der Temp-Ordner wird gelöscht.

Diagnose: `app_ready` (direkt nach `window.show()`: `imports_ms`,
`aufbau_ms`, `elapsed_ms`, `startbild`, beim Start über den Bootstrap
`bootstrap_ms`) und `search_ready` (`elapsed_ms`, sobald die Anmeldung
bestätigt ist), höchstens zwei Ereignisse je Start. Lebenszeichen und
Schrittmeldungen gehen nicht ins Protokoll.

## Laden und Speicher (Plan 0530, Auftrag 42 L)

Abnahme L (Auftrag 42, Nachtrag), Entwurf `laden-speicher-0530`.
Umsetzung `document_search/testlauf_laden.py`, Prüfung `testlauf_validation.py`
(`validate_loading`). `laden` arbeitet mit einem gestellten Suchdienst (`LoadingSearch`):
erfundene Treffer seitenweise, keine Anfrage an die NAS; Ladeschritt (`ladeschritt`) und
Speichergrenze (`speicher_mb`) gelten nur im Speicher und werden danach zurückgesetzt
(ebenso Suchtext, Sortierung, Fenstergröße). Gesucht wird „rechnung“. Drive (`drive_treffer`)
läuft durch die echte Seitenschleife `DriveApi.search_pages` (500 je Seite) mit der echten
Wiederholung `DriveRetry`. `bild`: Bild des Hauptfensters bzw. des Einstellungsfensters.

- `laden` mit `fall`:
  - `ladeschritt_einstellung` (`zeilen_leistung`, `nicht_mehr`, `ladeschritt_standard`):
    Zeilen des Abschnitts „Leistung“ unter Einstellungen › Suche (ohne Speichern),
    entfallene Bezeichnungen nirgends im Fenster, Standard von `Config().load_step`.
    Das Einstellungsfenster ist beim Testlauf angemeldet; der Schritt schließt es selbst
    und wartet, bis es gelöscht ist (Runde L1, ebenso `speicher_einstellung`).
  - `ladeschritt` (`ladeschritt`, `treffer`, `geladen`, `seiten`, `fusszeile`, `knoepfe`,
    `klick`, `gleiche_query_id`, `begriffe`, `begriff_angefangen`, `geladen_danach`,
    `konten`, `drive_treffer`, `drive_geladen`): `seiten` sind die angefragten
    Seitengrößen in ihrer Reihenfolge; `fusszeile` der Zustand rechts in der Fußzeile;
    `knoepfe` die sichtbaren Knöpfe („Nächste N“, „Alle laden“, „Erneut versuchen“).
    Mit `klick` und ohne `geladen_danach` steht `geladen` für den Stand nach dem Klick
    (davor genau `ladeschritt`). `gleiche_query_id`: die Hauptsuche fragt vor und nach
    dem Klick mit derselben `query_id` und steigendem `query_serial` und setzt beim
    Ladeschritt fort. `begriffe` (`{Begriff: Treffer}`) startet den ähnlichen Begriff
    nach der Hauptsuche (`search_related_term`); `begriff_angefangen`: der Begriff ist
    im Schritt angefangen, aber nicht fertig. `konten` (`{Name: Treffer}`) sucht über
    gestellte Konten (`AccountSearch`). `drive_geladen`: Drive-Zeilen unabhängig vom
    Ladeschritt.
  - `abbrechen` (`ladeschritt`, `treffer`, `abbrechen_nach` oder `fehler_vorubergehend`,
    `fusszeile`, `knoepfe`): der Dienst hält die Seite ab `abbrechen_nach` an, dann
    „Abbrechen“; `fehler_vorubergehend` („Code 1600“) lässt die zweite Seite scheitern.
  - `kein_scrollen` (`ans_ende_scrollen`, `geladen`): ans Ende der Liste scrollen fragt
    nichts nach (Bericht `neue_anfragen`).
  - `sortieren_teilweise` (`sortierung`, `hinweis`, `geladen`): Hinweis über der Liste
    als Text ohne Verweis-Markup (`null` = kein Hinweis); Sortieren fragt nichts nach.
  - `speicher_einstellung` (`arbeitsspeicher_mb`, `standard_mb`, `anzeige`,
    `eingabe_mb`, `anzeige_danach`): `ocr/capacity.specs()` liefert für den Schritt
    `arbeitsspeicher_mb`; geprüft werden Standard, „reicht für etwa N Treffer“, die
    Anzeige nach dem Tippen und die übernommene Wahl.
  - `speicher_grenze` (`speicher_mb`, `ausschnitte_je_treffer`, `geladen_hoechstens`,
    `fusszeile`, `knoepfe`, `drive_treffer`, `drive_geladen_hoechstens`): Laden hört an
    der Grenze auf; Drive meldet „Speichergrenze erreicht“. Bericht `geschaetzt_bytes`,
    `grenze_bytes`.
  - `ende_nas` (`seite_scheitert_ab`, `fehler`, `wiederholungen`, `fusszeile`, `knoepfe`
    oder `drive_treffer`, `drive_scheitert_ab`, `drive_fusszeile`,
    `drive_wiederholungen`): der Dienst liefert bis zur Stelle, danach scheitert jede
    Seite. Die Wiederholung der Universal Search (2, 5, 10 s) liegt im echten Dienst und
    wird hier nicht durchlaufen (`wiederholungen` geht als `wiederholungen_im_dienst` in
    den Bericht); geprüft wird, dass die App an der Stelle genau einmal fragt
    (`anfragen_an_der_stelle`). Drive mit der echten Wiederholung (`drive_wiederholungen`).
  - `migration` (`alt`, `neu`, `nicht_uebernommen`): `Config.from_settings(alt)`.
  - `abbruch_verbindung` (`anfrage_dauer_ms`, `abbrechen_nach_ms`,
    `zurueck_hoechstens_ms`, `ergebnis`, `platz_frei` oder `schliessen`,
    `beendet_hoechstens_ms`, `hart_beendet`): örtlicher Server (127.0.0.1), der annimmt
    und nie antwortet; die Anfrage geht über `HttpsTransport`. Ohne `schliessen` wird
    nach `abbrechen_nach_ms` das Abbruchsignal gesetzt (Bericht `zurueck_ms`, Ergebnis,
    freier Platz). Mit `schliessen` läuft `CloseCoordinator` mit einem Ersatzfenster
    (das Testlauf-Fenster bleibt offen); gemessen bis „bereit zum Schließen“, hartes
    Beenden wird nur aufgezeichnet. Achtung: `abort_reads` schließt dabei alle offenen
    Lesezugriffe des Prozesses. Bericht `schritte` (Schritte des Schließens mit Ausgang);
    verlangt wird `ergebnis` `UserCancelled` und kein fehlgeschlagener Schritt. Seit Runde
    L1 warten Handschlag und Lesen in Scheiben von 50 ms und prüfen dazwischen das
    Abbruchsignal (`api/transport.py` `_sliced`), weil `shutdown` unter Windows den
    wartenden Faden nicht weckt.
  - `fusszeile_schmal` (`fensterbreite`, `knoepfe_sichtbar`, `ueberlappung`): Fenster
    auf `fensterbreite`, nach dem Ladeschritt keine Überlappung der Teile der Fußzeile,
    Knöpfe vollständig, nichts rechts außerhalb. Bericht `fusszeile_gekuerzt`.
    Runde N2: `luecke_vor_downloads` (px vom letzten sichtbaren Element davor), höchstens
    `tokens.SPACE_M`; ausgeblendete Teile halten keinen Platz.
  - `speicher_messung` (`treffer`, `ausschnitte_je_treffer`,
    `abweichung_hoechstens_faktor`, `bericht`): `main.py --speicher-messung N S` in einem
    frischen Prozess (Hauptfenster ohne Anzeige, gestellter Dienst, Einstellungen im
    Zeitordner); im laufenden Testlauf würde freigegebener Speicher früherer Schritte
    wiederverwendet. Bericht `zuwachs_bytes`, `schaetzung_bytes`, je Treffer und
    `verhaeltnis`. Endet der Messprozess mit Fehler: `rueckgabe`, `stdout` und `stderr`
    (je die letzten 20 Zeilen) sowie `fehler` und `stelle` aus dem Messprozess.
- `echt_laden` (`tippen`, `ladeschritt`, `erwartet_geladen`, `klicks`,
  `sortierung_danach`, `bild`, `ohne_halt`): Suche an der NAS (nur lesend), Ladeschritt
  nur im Speicher. Nach jedem Klick wird gewartet, bis die Suche ruht (höchstens 15
  Minuten); „Nächste N“ lädt bis zum doppelten Schritt, nach „Alle laden“ keine Knöpfe.
  `erwartet_geladen` und „Nächste N“ gelten für `geladen_hauptsuche` (Treffer der
  Hauptsuche ohne Schreibweisen aus S-d/S-e und ohne Drive); `geladen` zählt alle
  Zeilen außer Drive und geht nur in den Bericht.
  `sortierung_danach`: Sortieren lädt nichts nach, Bericht `hinweis`. `ohne_halt`: mit
  Ladeschritt 0 hält die Suche nicht an.
### Fundstelle in der Vorschau (Auftrag 42 Z2, Plan 0550)

- `fundstelle` erzeugt PDFs aus `pdf_text` (eine Zeile je Eintrag).
  Ein gestellter Dienst liefert sie und `nas_ausschnitte` erfundene
  Indexausschnitte in einem Hauptfenster mit eigenen Einstellungen im
  Testlauf-Ordner. `suchwort` ist der Suchbegriff, `gefunden_als` und `art`
  beschreiben einen Treffer aus „Schreibweisen im Inhalt“. Die Aktion
  wählt Treffer in der Tabelle, bedient die beiden Knopfpaare und tippt
  `eigener_begriff` ins Suchfeld der Vorschau.
- Die Fälle `trennung`, `nur_nas`, `blaettern`, `nas_blaettern_beim_laden`,
  `eigener_begriff`, `einklappen`, `pdf_wechsel`, `nur_name` und `lang`
  prüfen den Anfangssprung, beide Zähler, den Quellenwechsel, die
  Sichtbarkeit, den Kopf und den Fußtext, die Höhe und den Rollbalken.
  `klicks` und `klicks_beim_laden` enthalten Paare aus Knopfname
  (`bereich_zurueck`, `bereich_weiter`, `vorschau_zurueck`, `vorschau_weiter`)
  und erwartetem Zähler. Beim Fall `nur_nas` zeigt die Vorschau-Suche
  `0 / 0` und der Abschnitt zählt verfügbare Indexausschnitte. Der
  Neustart öffnet ein neues Hauptfenster mit derselben Test-Layoutdatei.
- `fundstelle` meldet mit `bereich_ort` die rechte Informationsspalte
  (`rechte_spalte`, auch im Reiter „Informationen“) oder die Spalte unter dem
  Dokument (`unter_dokument`). Für eine erwartete rechte Spalte wird das
  synthetische Fenster breiter geöffnet. `ueber_dateiinformationen` prüft die
  Lage des sichtbaren Bereichs oberhalb der Überschrift „Dateiinformationen“.
  `dateiinformationen_aus: true` schaltet die Dateiinformationen aus. Die
  Aktion erwartet dann `bereich_sichtbar: false` und prüft das Dokument weiter.
  `spalte_bildlauf` meldet den sichtbaren Bildlauf der Informationsspalte.
  `dateiinformationen_eigener_bildlauf` meldet einen zusätzlichen Bildlauf
  der Metadaten. `bereich_zaehler_abgeschnitten` prüft die Breite und den
  rechten Rand des Abschnittszählers. `dateiname_beim_laden` hält die direkt
  nach der Trefferauswahl sichtbare Formularzeile „Name“ fest.
- Schritt 8 prüft die aktive Stelle im Ausschnitt beim Öffnen und bei
  jedem Klick. `stelle_im_ausschnitt_sichtbar` verlangt das Fundrechteck
  im sichtbaren Bereich. `stelle_mittig_abweichung_zeilen_hoechstens`
  begrenzt den Abstand zur Mitte in Zeilenhöhen, soweit der Rollbalken
  das Zentrieren erlaubt. `aktuelle_stelle_hervorgehoben` prüft die
  kräftige Markierung der aktiven und die schwächere der weiteren Stellen.
- `echt_fundstelle` sucht lesend über „Schreibweisen im Inhalt“ nach
  `suchwort` mit dem Suchpräfix des Testordners aus `ordner_wie_plan`
  und wählt `datei` in der Trefferliste. Für Plan 0550 müssen die
  Testdateien aus Plan 0520 bereits im NAS-Index stehen. Der Schritt
  prüft `zaehler_mindestens`, `quelle_nachher` und
  `wechsel_nas_dokument_hoechstens`.
- Beide Aktionen messen `kein_haenger_ueber_ms` in Millisekunden. Die
  vollständige Zuordnung der Planfelder steht im Nachtrag zu Auftrag 42
  unter „Vorbereitung Claude für Z1 und Z2“.

### Auftrag 44 · O1 Operatoren in Funktionsform (Plan 0600)

`operatoren_funktion` prüft einen synthetischen `suchtext`. Der Schritt erwartet
`anfrage` (das übersetzte NAS-Schlüsselwort, bei Bedarf leer) oder `fehler`
(blockierende Meldung), optional `hinweis` sowie `woerter` in Suchreihenfolge.
Der Bericht enthält außerdem `meldungsbereiche` als halboffene Zeichenbereiche
und `datumsfilter` als die auf oberster Ebene erkannten Datumsangaben. Für die
Vorlage eignen sich die Beispiele 1 bis 10 aus Entwurf 0500d und die bisherigen
Ausdrücke aus Plan 0560.

`echt_operatoren_funktion` vergleicht `suchtext` in Funktionsform mit `alte_form`
über zwei lesende Finder-Zählanfragen am angemeldeten NAS-Konto. Die Messwerte
heißen `treffer_funktionsform` und `treffer_alte_form`. Bei verschiedenen Zahlen
schlägt der Schritt fehl. Der Plan kann für den Vergleich zwei Begriffe aus
seinem Testbestand verwenden.

### Auftrag 44 · O2 Suchhilfe, Formelzeile und Markierungen (Plan 0600)

`operatoren_hilfe` öffnet die Suchhilfe und prüft die unter `muster` erwarteten
Beispiele samt Einfügeknopf und Hinweis zur bisherigen Syntax. Im Bericht
stehen `sichtbar`, `muster`, `einfuegen` und `hinweis` aus den sichtbaren
Bedienelementen. Ein Plan kann `ODER(Rechnung; Quittung)`, `NICHT(Entwurf)` und
`UND(Strom; Gas)` erwarten.
Mit `platzhalter` (Runde 2, 4) klickt der Schritt danach „+“ der ersten Zeile
(„Begriff“) ins geleerte Suchfeld und erwartet die Zeichenbereiche der
eingefügten Platzhalter, z. B. `[[0, 7]]`; der eingefügte Begriff gilt wie
beim Kontextmenü als Platzhalter. Im Bericht stehen zusätzlich `eingefuegt`,
`feld` und `platzhalter`; das Suchfeld ist danach wie vorher.

`operatoren_argument` tippt `suchtext` Taste für Taste ins geleerte Suchfeld
(Strg+A, Entf) und stellt den Cursor mit ← auf `cursor` (Zeichenposition ab
0). Der Schritt erwartet `funktion` und das hervorgehobene `fett` aus dem
Syntaxhinweis im schwebenden Kästchen (Auftrag 44 Nacharbeit 1,
`SearchField.popup_state()`). Beide Werte sind leer, wenn am Cursor keine
Funktion gilt. Der Bericht enthält außerdem `sichtbar`, den vollständigen
`hinweis`, `liste`, `lage` des Kästchens und `geometrie_vorher` und
`geometrie_mit_hinweis` (je `suchleiste` und `filterzeile`: `y`, `hoehe`,
`sichtbar`). Verschiebt sich eins davon mit dem Hinweis, scheitert der Schritt.
Der Hinweis erscheint nur bei aktivem App-Fenster. Die Aktion holt das Fenster
deshalb vorher nach vorn (`raise_()`, `activateWindow()`, höchstens etwa 1 s
Wartezeit) und schreibt `aktiv` in den Bericht. Ist das Fenster danach nicht
aktiv, scheitert der Schritt mit „App-Fenster nicht im Vordergrund.“ und misst
den Hinweis nicht.

`operatoren_fehler` tippt `suchtext` Taste für Taste und wartet die
Tipp-Pause ab. Vor dem Abschicken darf weder eine Meldung noch eine
Markierung erscheinen (Auftrag 44 Nacharbeit 3; Bericht `vor_dem_abschicken`:
`fehler`, `hinweise`, `markierungen`, `leer` mit „(noch keine Suche)“,
`zeile_unter_suchleiste`, `geometrie`). Dann Enter (vorher Esc, falls die Liste
der Funktionsnamen offen ist). Der Schritt erwartet den Textausschnitt
`meldung` und den halboffenen `bereich` `[start, end]`. Der Bericht liest
`meldung` (rote Einträge in „Gesucht wird“), `arten` (Arten aller Einträge),
`markierungen` (Fehlerbereiche, `SearchField.highlights('error')`), `wellig`
(Tippfehler, `marks()`), `ergebnisse` aus der Ergebnisüberschrift (muss „nicht
gesucht“ sein), `zeilen` der Trefferliste (0: keine Treffer der vorigen Suche),
`woerter` (sichtbare Wörter als Links, leer), `zeile_unter_suchleiste` (leer)
und `geometrie_vorher`/`geometrie_nachher` (unverändert). Statt `meldung` und
`bereich` kann der Schritt `hinweis` erwarten, etwa „Klammer ergänzt“ für
`ODER(Rechnung; Angebot`: dann muss der Hinweis grün (`notice`) als letzter
Eintrag der Zeile stehen; der Schritt schickt nicht ab.

Die folgenden vier Aktionen setzen `suchtext` ins Suchfeld, bauen die Zeile
„Gesucht wird“ ohne Tipp-Pause auf und stellen Text, Cursor und Fokus danach
wieder her. Sie senden keine Anfrage. Der Bericht enthält jeweils alle
Messwerte aus dem Widget-Baum: `formel` (`WordLine.full_text()`), `sichtbar`
(Texte aus `visible_items()`), `woerter` (sichtbare anklickbare Wörter),
`gekuerzt` (`elided()`), `zeilen`, `tooltip`, `platzhalter`,
`alte_operatoren` und `paar` (Zeichenbereiche aus `highlights(kind)`,
halboffen, gezählt in Zeichen des Suchtexts).

`operatoren_formel` (Punkt 1) erwartet `formel` als einzeilige Formel, etwa
`Strom · ODER(Rechnung; Angebot) · NICHT(Entwurf)`, optional `woerter` in
Reihenfolge. Oberste Ebene steht mit „·“, `UND` nur innerhalb einer Funktion,
alte Schreibweise in Funktionsform. Beispiel:
`Strom (Rechnung OR Angebot) -Entwurf 2024` ergibt
`Strom · ODER(Rechnung; Angebot) · NICHT(Entwurf) · 2024`.

`operatoren_umbruch` (Punkt 2) erwartet `gekuerzt` (`true` oder `false`). Die
Zeile hat höchstens zwei `zeilen`; bei `gekuerzt` endet sie mit „…“ und
`tooltip` ist die ganze `formel`. Ein langer Suchtext ist etwa vierzehnmal
`ODER(Rechnung1; Angebot1)` mit wechselnden Zahlen.

`operatoren_paar` (Punkt 5) setzt zusätzlich den Cursor auf `cursor`
(Zeichenposition ab 0) und erwartet `paar` als zwei Bereiche, etwa
`[[4, 5], [13, 14]]` für `ODER(a; "b c")` mit Cursor 5, oder eine leere Liste,
wenn am Cursor kein geschlossenes Paar steht. Optional `alte_operatoren`: die
Bereiche von `OR`, `AND`, `NOT`, `&&`, `||`, `!` und `-` im Suchtext.

`operatoren_platzhalter` (Punkt 6) erwartet `platzhalter` als Bereiche der
Platzhalter aus dem Hinweis (`Wort1`, `[Wort2]`, `…`) und `formel` ohne sie;
nur Platzhalter ergeben `formel` leer. Zusätzlich misst der Schritt
`anfrage`, `gesucht` und `fehler` wie `operatoren_funktion`; ein Platzhalter in
`gesucht` oder in der sichtbaren Zeile lässt den Schritt scheitern.

### Auftrag 44 · Nacharbeit nach der Sichtprüfung (Teil App, Pläne 0600 und 0610)

Echter Weg mit Tasten; Feldtext, Cursor und Fokus danach wie vorher. Geometrie
wie bei `operatoren_argument` (`suchleiste`, `filterzeile`: `y`, `hoehe`,
`sichtbar`).

`operatoren_namensliste` (Punkt 2) tippt `suchtext` und erwartet `liste`, die
angebotenen Funktionsnamen (leer, wenn keine Liste erscheint; nur bei Wörtern
aus Großbuchstaben außerhalb von Anführungszeichen). Optional `waehlen`
(`enter` oder `tab`) wählt den markierten Namen; `danach` ist dann der
erwartete Feldtext, etwa `Strom NICHT(` für `Strom N`. Bericht: `liste`,
`gewaehlt`, `lage`, `geometrie_vorher`, `geometrie_mit_liste`, nach der Wahl
`danach`, `hinweis`, `liste_danach`, `fokus_im_feld`, `suche_gestartet`
(Enter in der Liste darf keine Suche starten), `geometrie_danach`.

`operatoren_kontextmenue` (Punkt 5) tippt `suchtext`, setzt den Cursor mit ←
auf `cursor` (ein Wort), öffnet das Kontextmenü an der Cursorstelle
(Rechtsklick-Ereignis) und wählt `eintrag` mit Enter: `alternative`
(„Alternative hinzufügen“, `ODER(Wort; Begriff)`) oder `ausschliessen`
(„Ausschließen“, `NICHT(Wort)`). Optional `text` (Feldtext danach),
`platzhalter` (Bereiche der eingefügten, unveränderten Platzhalter im Feldtext)
und `gesucht` (Suchtext ohne Platzhalter, wie er an die NAS ginge). Bericht:
`eintraege` (Beschriftungen des Menüs, ohne „(OR)“/„(NOT)“), `text`,
`auswahl` (der Platzhalter ist ausgewählt), `platzhalter`, `markiert`
(`highlights('placeholder')`), `gesucht`, `gesucht_woerter` (ohne
Platzhalter). Beispiel: `Strom Rechnung`, Cursor 8, `alternative` ergibt
`Strom ODER(Rechnung; Begriff)`, `platzhalter` `[[21, 28]]`, `gesucht`
`Strom ODER(Rechnung)`.

`operatoren_umfang` (Punkt 8) stellt optional `modus` (`all`, `name`,
`content`) ein, tippt `suchtext`, wartet die Tipp-Pause ab und erwartet
`sichtbar`: der Umfang in „Gesucht wird“ erscheint nur bei Abweichung von der
Voreinstellung. Optional `angezeigt` (Textstück des sichtbaren Umfangs, etwa
`im Dateinamen`) und `tooltip` (Textstück des Tooltips über „Gesucht wird:“,
etwa `in Name oder Inhalt`). Der Tooltip kommt aus einem Tooltip-Ereignis wie
beim Verweilen mit der Maus und darf nie leer sein. „Schreibweisen im …“ steht
nur im Tooltip; in der Zeile ist es ein Fehler (Runde 2, 5). Bericht: `umfang`
(`WordLine.scope_state()`), `tooltip_text`, `tooltip_angezeigt`,
`zeile_breite`, `umfang_breite`, `modus`, `voreinstellung`.

`begriffe_filter` (Punkt 7) öffnet „Ähnliche Begriffe verwalten“ mit dem
Wörterbuch der App und einem eigenen Begriffsspeicher und misst
`haenger_oeffnen_ms`: größte Lücke eines Herzschlags alle 5 ms vom Öffnen,
bis die Wortliste steht (Grenze `oeffnen_hoechstens_ms`, Standard 100). Dann
tippt er `suchwort` Taste für Taste ins Filterfeld; `je_taste_ms` ist je Taste
die Zeit des Tastendrucks plus des gebündelten Filterlaufs danach
(`filter_ms`, Grenze `je_taste_hoechstens_ms`, Standard 100). `rang` ist die
Stelle des genau gleichen Wortes in der gefilterten Liste (erwartet Standard
1). Bericht außerdem `woerter`, `treffer` und `erste` (die ersten fünf Zeilen).
Seit Runde 2 (6) zeigt die Liste Zeilen schubweise (`ROW_BATCH`, je 500);
`woerter` und `treffer` zählen die ganze gefilterte Liste, nicht die gezeigten
Zeilen.
Seit Runde 3 (3) lädt das Fenster das gewählte Wort rechts erst nach der
Tipp-Pause; `filter_ms` und `je_taste_ms` enthalten es nicht mehr. Der Schritt
wartet nach der letzten Taste darauf und meldet `auswahl_ms` (Laden des
gewählten Wortes), `speicherbereinigung_ms` (Dauer jedes Sammellaufs der
Generation 2 während des Tippens), `feld` (Text im Filterfeld; weicht er von
`suchwort` ab, scheitert der Schritt) und `gewaehlt`.

`suchknopf_nachladen` (Runde 2, 1; ersetzt Punkt 12 der Runde 1) meldet
`details_x` (x-Lage von „Details“ im Fenster) und `details_abstand_rechts`
(px vom rechten Rand von „Details“ bis zum nächsten sichtbaren Element rechts
in derselben Zeile: Ladeknöpfe, sonst Ordner/„Downloads“; `null`, wenn dort
nichts steht) in `waehrend`, `angehalten` und `fertig`. Der Abstand muss in
jedem Zustand der Leistenabstand `tokens.SPACE_S` sein. `details_x_laden`
sind zwei Lagen während des Ladens mit verschiedenem Zustandstext (während
und nach der Zählung); sie müssen gleich sein. „Details“ rückt nur, wenn die
Ladeknöpfe erscheinen oder verschwinden. `laden` mit `fall`
`fusszeile_schmal` misst `luecke_vor_downloads` wie vor Punkt 12.

### Auftrag 44 · O3 Ähnliche Begriffe in Ausdrücken (Plan 0600)

`operatoren_begriffe` plant `suchtext` mit einem gestellten Wörterbuch:
`begriffe` ist `{Wort: [Begriff, …]}` (als eigene Begriffe, ohne Wortformen).
Der Schritt erwartet `erwartet` als `{Wort: [gesuchte Begriffe]}`; eine leere
Liste heißt „keine Begriffe“, etwa für ein Wort unter `NICHT`. Optional
`weggelassen`: Zahl der Begriffe, die die Grenze von 1024 Zeichen nicht mehr
zuließ. Der Bericht enthält `gesucht` und `weggelassen`. Beispiel:
`ODER(Vertrag; Angebot) NICHT(Entwurf)` mit
`{"Vertrag": ["Kontrakt"], "Angebot": ["Offerte"], "Entwurf": ["Skizze"]}`
erwartet `{"Vertrag": ["Kontrakt"], "Angebot": ["Offerte"], "Entwurf": []}`.

`operatoren_begriffe_menue` setzt `suchtext` ins Suchfeld, wartet bis zu 20 s
auf die Planung und öffnet das Menü des Wortes `wort` in der Formelzeile. Der
Schritt erwartet mindestens `begriffe_mindestens` (Standard 1) ähnliche
Begriffe im Menü. Der Bericht enthält `menue_begriffe`,
`menue_ueberschriften`, `zahl_am_wort`, `zahl_ohne_operatoren` und `gruppen`
(Überschriften nach `term_groups`, eigene Begriffe zuerst, ohne Übersetzungen
ohne Bedeutungsangabe). Er braucht das eingerichtete Wörterbuch.
`zahl_am_wort` ist der Zusatz „+n“ am Wort wie angezeigt, gelesen nach fertiger
Planung und nach dem Schließen des Menüs; `zahl_ohne_operatoren` derselbe Wert,
wenn nur die Wörter des Ausdrucks ohne Operatoren im Feld stehen. „+n“ zählt
die im Menü angehakten Begriffe (und das Getippte eines ersetzten Wortes),
nicht die geplanten Wortformen; ohne Wahl ist es leer, mit und ohne Funktion.
Der Schritt scheitert, wenn beide Werte abweichen. Optional `zahl`: erwartete
Zahl am Wort als Text wie angezeigt, etwa `"+1"` oder `""` für keine.

`echt_operatoren_begriffe` plant `suchtext` mit dem Wörterbuch und dem
Begriffsspeicher der App und zählt über zwei lesende Finder-Zählanfragen den
Suchtext ohne und mit `ODER(Wort; Begriff …)` je Wort. Der Bericht enthält
`woerter`, `begriffe` (Zahl je Wort), `begriffe_ohne_operatoren` (dieselben
Wörter ohne Operatoren geplant, Zahl je Wort), `treffer_ohne_begriffe` und
`treffer_mit_begriffen`. Gesucht werden je Wort bestätigte Wortformen sowie
eigene und gewählte Begriffe; Bedeutungen und Übersetzungen ohne Wahl im Menü
bleiben aus. Ein Wort ohne solche Begriffe bekommt darum auch ohne Operatoren
keine. Der Schritt scheitert, wenn ein Wort im Ausdruck andere Begriffe
bekommt als ohne Operatoren, wenn kein Wort Begriffe bekommt oder wenn die
Trefferzahl mit Begriffen kleiner ist. Vorgabe: `ODER(Rechnung; Angebot)`.
