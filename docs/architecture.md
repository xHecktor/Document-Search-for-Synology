# Architektur und API-Vertrag

```mermaid
flowchart LR
    UI[Qt Hauptfenster und Dialoge] --> Worker[Qt Worker mit Abbruchkennung]
    Worker --> Service[Such- und Anmeldedienst]
    Service --> API[Gekapselter DSM API Client]
    API --> TLS[Geprüfter HTTPS POST]
    TLS --> NAS[Vorhandener Universal Search Index]
    Service --> Vault[Windows Credential Manager: begrenzter SID]
    Service --> Drive[Explizite Pfadzuordnungen]
    Drive --> File[Existierende lokale Drive-Datei]
    Drive --> SMB[Optionaler SMB-Fallback]
    File --> Open[Windows Dateiöffnung]
    SMB --> Open
    UI --> Config[Nicht geheime lokale Einstellungen]
```

| Modul | Verantwortung |
| --- | --- |
| `api/` | Form-/JSON-Kodierung, TLS, Antwortbegrenzung, Auth v6, Finder v1, API-Informationen |
| `auth/` | SID-Modell, Windows Credential Manager, benannte Prozess-/Threadsperren |
| `search/` | Suchtreffer/Seite, Sitzungshandhabung, begrenzter lesender Retry, lokale Öffnungsaktionen |
| `drive/` | Mehrere Präfixzuordnungen, Existenz und real aufgelöste Ordnergrenzen |
| `config/` | Validierte nicht geheime Werte, atomische UTF-8-Einstellungsspeicherung |
| `ui/` | Qt-Widgets, Tabelle/Sortierproxy, Dialoge, Arbeiter und veraltete Antwortkennungen |
| `preview/` | Begrenzter lesender Zugriff auf ausgewählte lokale PDF-/Text-/DOCX-/ODT-Dateien; keine Indizierung |
| `tests/` | Simulierte API-/Sitzungs-/Pfadtests und echte Qt-Klick-/Arbeiter-Tests |

## Interaktiver NAS-Filtereditor

`CriteriaDialog`, `ConditionRow` und `OrGroup` bleiben der einzige vollständige
Editor. `search/criteria_structure.py` validiert ausschließlich die Positionen
vorhandener Zeilen und einfacher ODER-Gruppen. Lokale Widget-Kennungen verlassen
den Dialog nicht; das gespeicherte Kriterienformat und `criteria.encode()`
bleiben unverändert. Weiterhin gelten 64 Bedingungen und 2–8 Alternativen pro
Gruppe ohne Verschachtelung.

`ui/criteria_drag.py` erfasst Mausbewegungen nur nach einem Griff-Klick und
prüft die mögliche Ablage vor dem Commit. `ui/criteria_interaction.py` hängt
dieselben Editorwidgets um und hält maximal 32 Strukturänderungen für Undo/Redo.
Werte und native Textfeld-Historien werden nicht in Strukturbefehle kopiert.
Entfernte Zeilen bleiben nur so lange erhalten, wie sie die Historie benötigt.
Der Dialog besitzt keinen Suchtransport; der Aufrufer übernimmt erst nach Apply.
`ui/criteria_summary.py` stellt ausschließlich den vorhandenen Klartext aus
`condition_sentence()` dar: zweizeilige Vorschau, Aufklappen und vollständiges
Kopieren. Es enthält keine weitere Suchlogik. Gebogene Vektorpfeile folgen Palette,
Skalierung und deaktiviertem Zustand; die Strukturhistorie bleibt unverändert.
Details, Prüfumfang und offene manuelle Abnahme:
Interaktiver Filtereditor.

## API

Requests gehen per HTTPS-POST an die konfigurierte Basisadresse plus
`/webapi/entry.cgi`. Login: `SYNO.API.Auth`, Version 6, `method=login`,
`session=FileStation`, `format=sid`, `account`, `passwd`, optional `otp_code`.
Die Sitzung entspricht dem vom Auftraggeber erfolgreich ausgeführten
Windows-PowerShell-Test. Die frühere Finder-Sitzung führte bei seiner
App-Anmeldung zu DSM-Fehler 402; die Korrektur muss lokal bestätigt werden.
Der Benutzer gibt den TOTP selbst ein; Seeds werden niemals gespeichert. Optional
registriert Auth 6 nach ausdrücklicher Bestätigung mit `enable_device_token=yes`
und eindeutigem `device_name` ein vertrauenswürdiges Gerät. `did` wird ausschließlich
im Credential Manager gesichert; Folgeanmeldungen verwenden `device_name` und
`device_id` mit Passwort. Abmeldung verwendet `method=logout` und SID. Siehe
SessionManager und API-Diagnose für Quelle und Sicherheitsgrenzen.

Die Finder-Suche verwendet Version 1, `method=search`, `from`/`size`, `keyword`,
`orig_keyword`, leere `indice`, typisierte `criteria_list`, bekannte Suchgewichte und
Referenzsortierung `relevance`/`asc`. Angeforderte Metadaten sind Pfade, Name,
Verzeichnistyp, Erweiterung, Größe und Änderungsdatum. Fehlende optionale Werte
werden nicht erfunden; `readable` und `additional.doc_id` werden berücksichtigt,
wenn DSM sie liefert. Ein stabiler `query_id` und fortlaufender `query_serial`
identifizieren alle Gruppen derselben Suche; `agent=sus` folgt dem nativen Client.

`requestFormat=JSON` wird gemäß untersuchtem Browser-/Referenzvertrag als
JSON-kodierter Parameterwert im POST-Formular umgesetzt: Arrays, Strings, Zahlen,
Booleans werden einmal JSON-kodiert. `api`, `method`, `version` und `_sid` sind
unveränderte Routing-/Authentifizierungswerte. Der Body ist korrekt UTF-8-
formularkodiert, kein pauschales `application/json`-Objekt. Die vollständige
Übereinstimmung mit der konkreten DSM-Version steht für die Windows-Abnahme aus.

Suchgewichte: `name` nutzt `SYNOMDSearchFileName` (8,5; trailing wildcard),
`content` nutzt `SYNOMDTextContent` (1), `all` ergänzt beide um `SYNOMDWildcard` (1).
Diese Felder sind in Referenzquellen belegt; Inhaltstreffer auf dem tatsächlichen
NAS sind zusätzlich lokal zu verifizieren. `search/query.py` übersetzt AND/OR/NOT
mit Klammern/Phrasen in dokumentierte Finder-Operatoren (`&&`, `||`, `!`).
`criteria_list` überträgt Inhaltsbedingungen und freigegebene Metadatenfelder mit
escaped Textwerten bzw. inklusiven Zahlen-/UNIX-Zeitbereichen. Zusätzliche Bedingungen
werden typisiert geprüft; keine beliebigen Feldnamen. Unveränderte einfache Suche
bleibt möglich. Benannte Abfragen sichern Suchtext, Modus und alle Bedingungen lokal.

Die APIs `SYNO.Finder.FileIndexing.Highlight` und `SYNO.Finder.File.Thumbnail`, jeweils
Version 1, sind im offiziellen Universal-Search-Paket 1.5.1 belegt. Vor dem Aufruf
prüft der Client die API-Version und das Requestformat über API.Info. Highlights
verwenden physische `SYNOMDPath` und `additional.doc_id`; Thumbnails verwenden
logische `SYNOMDSharePath`. Suchantworten können `highlight.SYNOMDTextContent`
enthalten; zusätzliche Fundstellen werden nur für die ausgewählte Datei abgerufen.
Bekannte Markierungsgrenzen werden in escaped HTML umgewandelt; fremdes HTML,
Links und Skripte gelangen nicht in die Darstellung. `additional.keyword` erhält
das NAS-normalisierte Highlight-Keyword. Fehlende APIs lassen die übrige Suche weiterarbeiten.
Die konkrete aktuelle DSM-Version wird erst lokal geprüft.

`success`, `hits` und `total` werden geprüft. Die nächste Position folgt der
Anzahl gelieferter Treffer, auch bei kurzen Seiten. Qt zeigt die erste Gruppe
sofort und lädt danach sequenziell Gruppen mit bis zu 100 Treffern. Eine optionale
Ordner-Bevorzugung wird als `sorter_show_directory_first` an DSM übergeben.
Ein `QAbstractTableModel` hält Treffer und aufgelöste Pfade nur im RAM und berechnet
Zellen bei Bedarf. Tabellen-Sortierung betrifft alle bisher geladenen Treffer.
Der Cache gilt für eine einzelne Suche; neue Suche, Einstellungswechsel und
Abmeldung löschen ihn. Keine Persistenz von Suchtreffern und kein zusätzlicher Index.
Ein einstellbares Limit (Standard 50.000, Maximum 100.000) begrenzt den Speicher.
Die nächste Anfrage wird erst nach Übernahme der vorigen Gruppe im UI gestartet.
Abbruch und Suchwechsel verwerfen verspätete Ergebnisse über Auftragskennung und
Suchgeneration. Dateiöffnung läuft unabhängig vom Hintergrundabruf. Fehler
erhalten den bisherigen Cache; Fortsetzen verwendet den letzten bestätigten Offset.
Ein veränderter NAS-Index garantiert keine unveränderliche paginierte Ergebnismenge.
Ein fehlerfreies leeres Ende bei `offset < total` erhält seit 0.6.0 die ursprüngliche
DSM-Gesamtzahl. Die Oberfläche nennt tatsächlich gelieferte Treffer getrennt und
kennzeichnet die Vollständigkeit ausdrücklich als unbestätigt. `search_total_mismatch`
protokolliert ausschließlich Zähler. Geklärt (Browser-Audit und Admin-Gegenprobe, 16.10.2026): `Search.total` zählt alle
passenden Indexeinträge ohne Berechtigungsprüfung, Indicate und die gelieferten Treffer
nur die für den angemeldeten Benutzer sichtbaren (eingeschränkt ~1.200, Administrator 5.312).
Mit gemeldeten Teilergebnissen bleibt stattdessen ein erneuter Abruf am gleichen
Offset verfügbar.
`has_error` und `unavail` werden als Flag/Anzahl übernommen, ohne Inhalte zu loggen.

Zwei per Tastatur bedienbare `QSplitter` trennen Filter, Ergebnistabelle und Vorschau.
`ResultsProxy` filtert ausschließlich Metadaten im RAM; keine Dateiinhalte werden
zum Filtern gelesen. Der Vorschau-Worker prüft erneut Pfadzuordnung, Lesbarkeit,
Root-Zugehörigkeit, lokale Verfügbarkeit und Dateigröße. Online-Platzhalter und
SMB werden nicht automatisch gelesen. Unzugeordnete Bilder verwenden stattdessen
authentifizierte NAS-Thumbnails (8 MiB, keine Originaldatei). Bilder werden im Worker
als QImage mit EXIF-Orientierung, Pixel-/Speicherlimit und maximal 2048 Pixel Kantenlänge
dekodiert. QPixmap wird erst im UI erstellt. Office-Dateien werden optional durch
LibreOffice mit eigenem temporären Profil, deaktivierten Makros/aktiven Inhalten
und Link-Updates als PDF konvertiert. Der Prozess ist abbrechbar und auf 60 Sekunden
begrenzt; keine Originaldatei wird geschrieben. Ohne LibreOffice werden DOCX/ODT
nur als Text gelesen. Dabei werden Archive nicht extrahiert;
XML mit DTD/Entities wird abgewiesen. Text wird als Plaintext dargestellt.
Die Qt-PDF-Ansicht erhält einen begrenzten In-Memory-Puffer; QPdfSearchModel markiert
den aktiven Suchbegriff und erlaubt Fundstellen-Navigation. Text erhält höchstens
200 markierte Bereiche positiver Suchbegriffe; NOT-Ausdrücke werden ausgeschlossen.
Dateiinformationen und NAS-Snippets bleiben auch ohne lokale Dokumentvorschau sichtbar.
Auswahlschritte werden
entprellt, vorherige Aufträge abgebrochen und verspätete Vorschauen verworfen.

Rotierende lokale Diagnoseprotokolle verwenden eine Feld-Allowlist. Protokolliert
werden Version, Ablaufkennungen, Zahlen, Fehlercodes und Codepositionen; niemals
Abfrage-/Antwortpayloads, Exception-Texte, Kontodaten oder Dokumentinhalte.

## Nebenläufigkeit und Sicherheit

Der Qt-Hauptthread führt keine NAS-Requests oder Dateiöffnungen aus. Jeder Auftrag
bekommt eine Kennung und ein Abbruchereignis. Alte/abgebrochene Ergebnisse verändern
die Oberfläche nicht; ausstehende HTTP-Verbindungen enden spätestens nach Timeout.
Fensterschließen wartet asynchron auf ihre Beendigung, damit kein Qt-Arbeiter
während eines laufenden Requests zerstört wird.

Standardmäßig erfordert Wiederanmeldung frisches Passwort und gegebenenfalls
TOTP. Nach ausdrücklicher Zustimmung dürfen Gerätekennung und zusätzlich das
Passwort ausschließlich im Credential Manager liegen. Der SessionManager akzeptiert
servergültige SIDs ohne lokale TTL-Entscheidung und begrenzt Wiederanmeldungen. Auth-Sperren
koordinieren mehrere Prozesse; kurze State-Sperren schützen SID-Vergleich und
Entfernung. Ein später fehlgeschlagener Request mit altem SID kann einen neuen
Login nicht aus dem Cache entfernen. Ein abgebrochener Login speichert keinen SID.

Pfade werden zunächst lexikalisch und unter Windows zusätzlich nach Auflösung von
Junctions/Symlinks geprüft. Vor Dateiöffnung werden Existenz und Zugehörigkeit zur
vorgesehenen Wurzel erneut geprüft. Ein Datei-/Junction-Austausch zwischen Prüfung
und Windows-Shellöffnung lässt sich mit `os.startfile` nicht atomar verhindern;
konfigurierte Ordner müssen dem lokalen Benutzer vertrauen. Kein lokaler Index,
keine Änderung der Originaldateien und keine versteckten Downloads. Nur die
bewusst gestartete PDF-Prüfung durchläuft die ausgewählten Ordner; sie erzeugt
keinen Volltextindex.


## Erweiterung 0.4.0

Vorschau rechts/unten benutzt einen umschaltbaren Splitter mit getrennt gespeicherten
Zuständen und Zoommodi. Das ausgelagerte Vorschaufenster verwendet dieselbe Pane;
Schließen dockt sie wieder an. Qt speichert Geometrie und Tabellenkopfzustand.
TypedConditionValue erzeugt Kalender, numerische Bereiche, Größenumrechnung und
Namenslisten. Finder.UserGrp liefert Namen/IDs; fehlende API-Rechte verhindern keine
manuelle Pfadzuordnung. Filterfacetten werden ausschließlich aus geladenen Metadaten
gezählt. Alle serverseitigen Bedingungen werden vor dem ersten Suchabruf aufgebaut.

Die PDF-Prüfung ist vom Suchindex getrennt: ein QThread plant sequenzielle Dateien,
ein begrenzter Kindprozess analysiert jede PDF mit pypdf. Text verlässt den Parser
nicht. SQLite speichert nur Identität, Größen-/Zeitfingerprint und Prüfstatus mit
Seitennummern; maximal 25.000 Einträge und ungefähr 64 MiB. Fortsetzen ist erneutes
Durchlaufen mit Wiederverwendung unveränderter Resultate. Netzwerkorte brauchen
explizite Zustimmung; Placeholder/Junction-Prüfungen erfolgen vor Parserstart.

Windows-/NAS-Pfadvorschläge zeigen ihre Herkunft. Windows SyncRootManager wird nur
für registrierte Synology-Provider des aktuellen Benutzers gelesen; SMB wird über
Win32_LogicalDisk vorgeschlagen. Finder.Folder liefert die benutzerdefinierte Gruppe,
FileStation.List die zugänglichen Freigaben. Interne Volume-Pfade bleiben Hinweise
und werden nie automatisch in einen SYNOMDSharePath umgewandelt.

PyInstaller erzeugt ein dynamisch gebündeltes Windows-x64-Verzeichnis; Inno Setup
installiert es pro Benutzer. Der gefrorene Programmeinstieg verzweigt für den
PDF-Worker vor GUI-Importen. Native Smoke-Tests benutzen synthetische Dateien und
einen eigenen kurzlebigen Credential-Manager-Eintrag. Installer-Updates lesen
GitHub-Releases, prüfen die Asset-Prüfsumme und starten erst nach Bestätigung.
Ein optionaler GitHub-Lesetoken wird separat vom DSM-SID geschützt gespeichert;
bei Downloadweiterleitung werden Auth-Header entfernt. Kein NAS-Zugriff im Build.

## Erweiterung 0.12.0: Suche, Hilfe und Filter

| Modul | Verantwortung |
| --- | --- |
| `search/interpretation.py` | Klartext-Lesart des Suchtexts (Operatoren, Datumsumschreibung, Warnungen, blockierende Fehler); reine Anzeige |
| `search/condition_text.py` | Klartext je NAS-Bedingung; Quelle für Chips und `NasQuery.summary_items()` |
| `search/criteria.py` | zusätzlich `PRESENTED_OPERATORS`, `FIELD_GROUPS`, `relative_days` |
| `search/operator_status.py` | Prüfstatus je Feld und Operator (Stand 16.10.2026) und Prüfstand je NAS |
| `search/local_match.py` | lokale Nachbildung der NAS-Filtersemantik; gemeinsam für Filtervalidierung und Schnellweg |
| `api_diagnostics/nas_check.py` | „NAS prüfen“: Reihenfolge bestehender Prüfungen, Ampeln, Prüfstand |
| `ui/search_bar.py`, `ui/search_help.py` | Suchfeld, Modusmenü, Interpretationszeile, Hinweiszeile, Hilfe |
| `ui/chip_bar.py`, `ui/nas_filters.py` | NAS-Filter als Chips und deren Entwurfszustand |

Gesendet wird unverändert, was `native_request()` aus dem Suchtext erzeugt. Die
Interpretation liest denselben Text nur. Der Schnellweg wendet einen enger
werdenden Filter auf die vollständig geladene Treffermenge im RAM an und startet
die NAS-Suche zur Bestätigung im Hintergrund; bei Abweichung ersetzt das
NAS-Ergebnis die Ansicht, protokolliert werden nur Zähler.

## Erweiterung 0.13.0: Synology Drive bei Bedarf (in 0.14.1 veröffentlicht)

`drive/paths.py` trennt `LOCAL`, `ONLINE`, `UNAVAILABLE` und ungeprüfte SMB-Pfade
(`REMOTE`). `is_local` bezeichnet die Drive-Zuordnung; `content_available`
bezeichnet tatsächlich lokal verfügbaren Inhalt. Lokale Verfügbarkeitsfilter
nutzen den Inhaltstatus, die Tabelle kennzeichnet Online-Dateien ausdrücklich.
Windows-Kanonisierung in `drive/metadata.py` nutzt Reparse-Metadaten statt eines
Inhaltszugriffs und prüft Root-Zugehörigkeit weiterhin vor jeder Öffnung.

Die automatische Vorschau darf nur lokale Inhalte oder begrenzte NAS-Bildminiaturen
lesen. Ein Online-Ergebnis trägt lediglich einen Online-Hinweis. Der Klick auf
„Vollständige Vorschau laden“ startet `DocumentService.prepare_full_preview` in
einem Worker. Erst nach Metadaten-/Größenprüfung folgt die Bestätigung im UI.
Auswahl- und Auftragskennungen verhindern eine Freigabe für inzwischen andere Treffer.

`preview/access.py` hält einen Metadaten-Snapshot und die auf einen Leseauftrag
beschränkte Freigabe. `preview/on_demand.py` startet `main.py --preview-worker`
beziehungsweise den gefrorenen Programmeinstieg vor GUI-Importen. Nur dieser
bestätigte Auftrag darf die Online-Sperre in `preview/reader.py` passieren.
Dateizugriff `rb`, Prüfung von Größe/Identität vor und nach dem Lesen, höchstens
Limit plus ein Erkennungsbyte; kein HTTP-Originaldownload. Anschließend arbeiten
die bestehenden Viewer auf einer begrenzten privaten temporären Kopie, die wieder
entfernt wird. Der eigene Leseprozess hat 60 Sekunden Zeitlimit und wird bei
Abbruch beendet; eine vom Provider begonnene Hydrierung kann weiterlaufen.

Suchprotokoll, Index, Trefferzählung und gespeicherte Suchen bleiben unverändert.
PDF-Miniaturen der NAS und Windows-Cache-only-Miniaturen sind ohne Live-Nachweis
nicht automatisch aktiv. Nachweise und Windows-Abnahme.

## Erweiterung 0.14.0: bestätigte Dateilisten

`preview/batch.py` erzeugt im Hintergrund unveränderliche Auftragslisten aus
bewusst markierten Treffern oder der vollständig geladenen, aktuell gefilterten
Ergebnisliste. Die Vorbereitung liest ausschließlich Metadaten, dedupliziert
Windows-Ziele und hält pro Online-Datei einen `PreviewRequest`. Die UI bestätigt
Dateianzahl und Gesamtgröße vor jedem Inhaltszugriff oder gemeinsamen Shellaufruf.
`ui/batch_actions.py` startet anschließend nacheinander einen Task pro Eintrag.
Die bestehenden Einzelfreigaben, Limits und isolierten Leseprozesse gelten
unverändert für jeden Eintrag. Ergebnisse aktualisieren die Pfadmetadaten im
RAM-Modell; nur ein aktuell ausgewähltes Dokument wird im Viewer angezeigt.
Dateilisten werden bei Abschluss/Abbruch freigegeben. Es gibt keine globale
Online-Leseerlaubnis und keinen persistenten zusätzlichen Vorschaucache.


## Entwicklerwerkzeuge (seit 0.16.0 integriert)

Einziger UI-Einstieg: obere Menüleiste → Werkzeuge → Entwicklerwerkzeuge.
`ui/developer_center.py` enthält `DeveloperToolsDialog(QDialog)` und erzeugt nur
Prüfungen, optional nachgeladenes Browser-Audit und gemeinsamen Verlauf.
Der alte Diagnose-Dialog und seine Vererbung sind entfernt.
`ui/diagnostic_jobs.py` steuert ohne konkrete Widgetabhängigkeit genau einen
kooperativen QThread: Fortschritt wird im GUI-Thread zugestellt, Abschluss erst
nach `QThread.finished`; Epochennummern verwerfen alte Signale nach Invalidierung.
Schließen/Escape und Programmende warten asynchron auf das tatsächliche Ende.
Auch `NasCheckDialog` verwendet diesen Controller.

`ui/diagnostic_specials.py` baut die sichtbare Prüftabelle und den vorhandenen
`ApiCatalogPanel` auf und meldet Auswahlaktionen über Signale. Der eigene
`SessionTrialDialog` sammelt ausdrücklich bestätigte Messparameter; die Operation
verwendet weiterhin `session_trial.trial/evidence`. Der Guard `trial_active` gilt
schon während der Vorbereitung und wird im Worker-finally freigegeben.
`native_reference_import.py` liefert explizite Importergebnisse, statt eine fremde
Dialogmethode mit zufällig passenden Attributen aufzurufen.

`api_diagnostics/probe_catalog.py` ist ein GUI-freier Aufrufer desselben
`DiagnosticRunner`/`FilterValidator`. JSON kann nur bestehende typisierte
Metadaten-Positiv-/Gegenproben beschreiben. Die doppelte Sicherheit bleibt erhalten:
Katalogvalidierung vor Start und Positivliste/Budget im tatsächlichen Transport.
Es gibt keine URL-/API-/Methoden-/Import- oder Python-Erweiterung im Katalog.

`api_diagnostics/reports.py` bietet das versionierte öffentliche Berichtsschema,
eine sichere Projektion vorhandener Berichte, Importvalidierung und Export.
`DiagnosticStore` behält unveränderte Tabellen und detaillierte Altberichte.
Externe Zusammenfassungen ersetzen keinen bestehenden lokalen Bericht.
Vergleiche verlangen passende Anwendung, Prüfart und bestätigten lokalen Kontext.
Zweimal unbekannt ist nicht kompatibel. Import verwirft behauptete Kontexthashes;
Export enthält keinen dauerhaften NAS-/Kontohash. Reine Laufzeit-
Änderungen werden nicht als veränderter Filterwirkungsnachweis gewertet.

Die eigenständigen Python-Einstiege in `scripts/spyder/` verwenden die generierte,
prüfsummengesicherte bestehende Engine. Kein Qt-Start und keine installierte App
für JSON-Prüfungen; der Browserweg benötigt separat Playwright/Edge.
`browser_observation.py` stellt nur kontrollierte Beobachtungsinfrastruktur bereit.
Semantik neuer Anwendungen wird ausschließlich durch belegte Freigaben im separaten
Untersuchungsprogramm eingeführt. Die Hauptanwendung lädt solche Programme nicht.
Keine leeren Adapter, kein Marketplace und kein neuer lokaler Suchindex.

Die bestehende Universal-Search-Ticketprüfung in `browser_audit_qt.py` ist unverändert.
Die fachlichen Regeln von Keep-alive, Login und Gerätevertrauen bleiben unverändert.
Die Sitzungsmessungs-Oberfläche und ihre Steuerung sind vollständig entkoppelt.
Bestandsaufnahme, Prüffälle,
Abschlussarchitektur, neue Anwendungen.
