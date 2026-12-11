# Synthetische Altdaten aus 0.35.1

Die Dateien wurden mit dem unveränderten Anwendungscode von Commit
`2c42d2a9d2b60fc4f968c8c2dfe48089446d7600` erzeugt, nicht mit den neuen
Serialisierern aus 0.36.0. Alle Konten, Wörter, Dateien und Pfade sind synthetisch.
Es fand keine NAS-Anmeldung statt.

- `settings.json`: `Config` und `SettingsStore.save`, mit eigenen Synonymen,
  Verlauf, Sitzungsregeln sowie abweichenden ABBYY- und OCR-Werten.
- `search-history.json`: `SearchHistory.add` und `add_query`, Schema 2;
  anschließend der vorhandene Zeitstempel durch einen festen synthetischen ersetzt.
- `saved-searches.json`: `SavedSearches.save_query`, Schema 2.
- `v040/saved-searches.json`: `SavedSearches.save` mit dem bisherigen `Filters`.
- `v071/saved-searches.json`: vorhandene synthetische Altformat-Fixture aus
  `tests/fixtures/legacy-searches-v071.json` desselben Commits.
- `pdf-audit.sqlite`: `AuditCache.put` und `save_scan`, Algorithmus 3, fester
  Zeitpunkt. Enthält ausschließlich `checks` und `last_scan`, keine Markierungen.
- `SDS-Labor`: bisheriges INI-Format aus dem Laborskript `einstellungen.py` und
  eine synthetische Protokolldatei für die geprüfte Ordnerübernahme.

`tests/test_bedienkonzept_d_0360.py` prüft Originalwerte, Sicherungen, Verlauf,
Suchformate, PDF-Prüfstand ohne Markierungen, Idempotenz, Dateikollisionen,
Verknüpfungen, während der Übernahme geänderte Quellen und SQLite-WAL.
Die native Prüfung echter Daten übernimmt der Anwender nach dem Merge.
