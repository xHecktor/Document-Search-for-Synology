# Windows-Abnahme 0.31.0 nach Auftrag 276

**Status 27.10.2026:** Code A–F in `main`, synthetische Codex-Tests bestanden.
Die hier aufgeführten **realen Windows-, NAS- und Installationsprüfungen sind
noch nicht durchgeführt**. Keine als bestanden werten, bevor ein Ergebnis je
Gerät bzw. Teststand vorliegt.

## Gemeinsame Voraussetzungen und Trennung

- **PC:** Synology Drive ohne Synchronisierung bei Bedarf (Vollsync).
- **Laptop:** Synology Drive mit Synchronisierung bei Bedarf; bestehende
  Zustände „online“, „lokal“ und „dauerhaft angeheftet“ separat erfassen.
- Gleiche App-Quellversion (mindestens 0.31.0), nach Möglichkeit gleicher
  berechtigter NAS-Benutzer und unveränderte Suchfilter. Der letzte öffentlich
  verfügbare Installer ist noch 0.18.0; ein Git-Checkout 0.31.0 ist **keine**
  installierte EXE 0.31.0.
- Die 17 JSON-Pläne verwenden bereits vorhandene, **nur lesbare** NAS-Treffer.
  Alle Kopien gehen in einen neuen lokalen Berichtordner. Einzelne Pläne
  verändern weder Synology-Dateien noch Drive-Pin-Zustände.
- Installations- und Upgradeszenarien ausschließlich in separater Windows
  Sandbox/VM oder einem dafür vorgesehenen Testbenutzer mit Sicherung.
  Nicht auf einem produktiven PC zum Testen vorhandene Programme entfernen.
- Keine automatische Installation, kein Rücksetzen von Einstellungen und kein
  erzwungenes Beenden fremder Prozesse. Reale WinGet-/uv-Aktionen verlangen
  gesonderte bewusste Freigaben; der Testplan führt sie nicht selbst aus.

## Automatisierter Teil

Im Repository `scripts/testlauf/planpaket/alle-pruefen.ps1` startet die
17 JSON-Pläne ohne Rückfragen zwischen den Läufen. Zwei zusätzliche Tests:

| Fall | Automatischer Prüfnachweis | Grenze |
| --- | --- | --- |
| G01 Drive-PDF zweimal herunterladen | Beide Kopien vorhanden, unterschiedliche Zielnamen, identischer SHA-256 und positive Länge | Keine simulierte langsame Leitung; wartet bis beide fertig sind |
| G02 Zwei Drive-Dateien gleichzeitig auswählen und herunterladen | Genau zwei verschiedene Kopien mit positivem Umfang und gültigem SHA-256 | Keine Messung der tatsächlichen parallelen Transferdauer |
| 14 isolierte Regressionsmodule mit `-MitModultests` | Codepfade A–F, Qt-Dialoge und synthetische Fehler | Programme, Registry, Netzwerk/Installer teilweise simuliert |

Die Rohberichte bleiben lokal. `pruefe_berichte.py` erzeugt eine begrenzte
Zusammenfassung ohne Testdateinamen. Fehlende/defekte G-Berichte sind Fehler,
kein stilles „übersprungen“.

## Ergänzende echte Abnahmematrix

Die Felder sind pro Teststand als `OK`, `FEHLER`, `OFFEN` oder `NICHT
ANWENDBAR` zu führen. Ein bloßer automatischer Simulationsnachweis entspricht
**nicht** `OK` für diese Matrix.

| ID | Reale Prüfung | Erwartetes Ergebnis | Teststand |
| --- | --- | --- | --- |
| A01 | Kleine, große (innerhalb eingestellter Grenze) und mehrere bewusst ausgewählte Dateien laden | Jede Datei korrekt; Fortschritt mit plausiblen Bytes, Größen, Geschwindigkeit und Restzeit, falls bekannt; Abschluss erkennbar | PC + Laptop |
| A02 | Gedrosselte Verbindung während laufender Übertragung; Suche, Filter, Ansichten, Auswahl und lokale PDF weiter bedienen | GUI bleibt reaktionsfähig, Such-/Vorschauworker laufen unabhängig | PC + Laptop |
| A03 | Einen laufenden Download, dann einen Auftrag bzw. alle Wartenden abbrechen | Andere Datei bei Einzelabbruch unverändert; keine neuen Teilreste; veröffentlichte fertige Kopien bleiben erhalten | PC + Laptop |
| A04 | Während eines Transfers Internet/NAS trennen, Sitzung ablaufen lassen, danach erneut testen | Fehler pro Datei sichtbar; weitere freigegebene Aufgaben kontrolliert; keine behauptete Vollständigkeit | PC + Laptop |
| A05 | Gleiche Datei zweimal bzw. in zwei App-Instanzen laden und gleichen Zielnamen verwenden | Keine beschädigte Dopplung; Zielkonflikte werden mit getrennten Namen gelöst | PC + Laptop |
| A06 | 200-MiB-Standardgrenze, ausdrücklich höhere zulässige Grenze bis 2048 MiB, zu wenig lokaler Platz | Grenzen gelten und Fehler bleiben nachvollziehbar; kein unbeschränktes Herunterladen | Testgerät mit Testdateien |
| A07 | App mit Transfer schließen; Wiederstart | Keine offenen temporären Kopien; fertige Dateien vorhanden; kein fälschlich zugesagtes Fortsetzen | PC + Laptop |
| B01 | Trefferzahlen Universal Search vs. geladene/angezeigte Treffer unter Berechtigungen | Native Zähler separat; technisches `Search.total` nicht mit für Benutzer sichtbarer Summe verwechselt | 1 Gerät, Gegenprobe 2. Gerät |
| B02 | Drive geteilt, Paginierung, Ausschlussfilter, lokale Eingrenzung und parallele Quelle | Drive-Anteile nicht fälschlich in nativen Gesamtzähler eingerechnet; unvollständiger Zustand erkennbar | 1 Gerät, Gegenprobe bei Differenz |
| C01 | App-Start offline/online und „Hilfe → Nach Updates suchen“ | Keine blockierende Installation; erkannte Version und Herkunft korrekt, Offline ≠ aktuell | PC + Laptop |
| C02 | Git-Update aus sauberem/dirty/abweichendem/gesperrtem Testcheckout | Kein Überschreiben lokaler Dateien; unsichere Zustände brechen ab | Separater Git-Testcheckout |
| C03 | Bereits installierte EXE und echter signierter Release-Installer, falls künftig verfügbar | Prüfung von Versionsgleichheit, Hash, Abbruch und Altversion nach Neustart | Sandbox; derzeit OFFEN mangels neuem Release |
| D01 | LibreOffice fehlt, vorhanden, aktuell, veraltet und benutzerdefiniert | Korrekte Erkennung; fremde Instanzen nicht ungefragt ersetzt; Angebot nur bei sicherer Herkunft | Windows-Sandbox |
| D02 | Bestätigte echte LibreOffice-Installation/Aktualisierung | WinGet/UAC/Version und reale synthetische ODT→PDF-Vorschau korrekt; Suche/Download parallel möglich | Windows-Sandbox |
| E01 | Tesseract fehlt/ist vorhanden; Deutsch und Englisch, Modelle, andere Installation | Version und Sprachpakete korrekt; keine Überschreibung fremder Modelle | Windows-Sandbox |
| E02 | WinGet-Tesseract und optionales Sprachmodell-Setup, dann OCR eines neu erzeugten Testbilds | Tatsächliche Erkennung in installierter EXE, auch nach PATH-Aktualisierung | Windows-Sandbox |
| E03 | uv fehlt; bestätigte uv-Einrichtung; isoliertes OCRmyPDF, Version/Pin/Upgrade | Keine Veränderung von Conda, App-venv oder fremden pip/pipx-Tools; echtes synthetisches Bild-PDF wird durchsuchbar | Windows-Sandbox |
| E04 | Abbruch, Offline/Proxy, Rechte, Dateisperren und lange OCR während Versionscheck | Ehrliche Fehler und offen bleibender Funktionsstatus, keine blockierte Suche | Windows-Sandbox |
| F01 | Inno-Setup tatsächlich bauen und Neuinstallation mit keiner/einer/mehreren der drei Zusatzoptionen | Abgewählte Komponenten bleiben abgewählt; Kern-App unabhängig installiert; Assistent mit Einzelbestätigungen | Windows-Sandbox |
| F02 | Alle acht Auswahlkombinationen, besonders OCRmyPDF ohne Tesseract und ohne uv | Voraussetzungen werden gesondert angeboten und können abgelehnt werden | Windows-Sandbox |
| F03 | Erneutes Setup, App-Upgrade, `/SILENT` und `/VERYSILENT` auch mit `/TASKS` | Keine erneute/heimliche Installation von Fremdprogrammen | Windows-Sandbox |
| F04 | App deinstallieren | LibreOffice, Tesseract, OCRmyPDF, uv und Sprachmodelle nicht mit entfernt | Windows-Sandbox |
| F05 | Einrichtungsassistent/Einstellungen bei großer Schrift, ungespeicherten Änderungen und nebenläufigen Vorgängen | Keine abgeschnittenen Steuerelemente; Entwürfe bleiben erhalten; Bedienoberfläche bleibt aktiv | PC/Sandbox |

## Bekannte Grenzen, die nicht als Fehler ausgelegt werden dürfen

1. Die neue Downloadverwaltung setzt das bekannte NAS-Dateilimit nicht außer Kraft.
   Ein Download über der eingestellten Größe muss begründet abgewiesen werden.
2. Bei unbekannter Gesamtlänge gibt es keine seriöse Prozent-/Restzeitangabe;
   ein Aktivitätsindikator genügt. Ein blockierter NAS-Aufruf kann bis zum
   konfigurierten Timeout warten, auch nach Abbruch.
3. `G01` und `G02` prüfen weder laufende Abbruchknöpfe noch den Zustand der
   Downloadübersicht **während** langsamer Übertragung; dafür A02/A03 real.
4. Der App-Installer 0.31.0 ist noch nicht als offizielles Release vorhanden;
   Source-Code-Prüfungen ersetzen weder Inno-Compiler noch Installationstest.
5. Keine Originaldokumente, vollständigen Logdateien, Screenshots mit Namen,
   Freigabepfade, IP-Adressen, Sitzungen, Hashlisten persönlicher Dateien oder
   detaillierte WinGet-Prozesslisten zu GitHub hochladen. Negative Nachweise
   ebenfalls lokal belassen, bis sie datenschutzkonform abstrahiert sind.

## Abnahmeprotokoll ohne personenbezogene Inhalte

Für jedes Gerät nur App-Version und Quellart, Windows-Version, Test-ID, Status
und einen knappen technisch anonymisierten Fehlergrund erfassen. Originale
Bericht-ZIPs bleiben beim jeweiligen Benutzer und werden nicht committed.
Die automatisch erstellte `pruefergebnis-ohne-inhalte.json` kann intern zur
Statistik dienen; auch diese erst vor einer Veröffentlichung auf Datenfreiheit
prüfen. **Freigabe erst nach echten Laptop-/PC-Läufen und separater Installer-
Sandbox-Abnahme.**
