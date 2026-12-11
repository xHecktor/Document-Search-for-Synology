# Speicherstatussymbole für Synology Document Search

Fünf skalierbare SVG-Dateien und PNG-Derivate (16, 24, 32 und 48 Pixel), mit transparentem Hintergrund. Die Formen und Farbtöne sind anhand von Synology-Screenshots vom 26.10.2026 nachgezeichnet.

| Datei | Status | Originalvorlage |
| --- | --- | --- |
| `online_cloud` | Nur online | `image(20261026-084919).png`, erstes Symbol |
| `local_available` | Lokal verfügbar | derselbe Screenshot, zweites Symbol |
| `synology_pinned` | Dauerhaft lokal, explizit angeheftet | derselbe Screenshot, drittes Symbol; außerdem `084121` und `084530` |
| `smb_network` | Über SMB erreichbar | derselbe Screenshot, viertes Symbol |
| `app_cache` | Unsere temporäre Ablage | `image(20261026-084930).png` |

**Wichtig:** `synology_pinned` ist ein **vollständig ausgefüllter Kreis in `#008635` mit weißem Häkchen**, ausdrücklich **kein** grün umrissener Kreis. `local_available` ist der grün umrandete Kreis. `app_cache` ist der **grau** umrandete Kreis. Alle fünf SVGs sind eigenständige Qt-fähige Dateien ohne externe Ressourcen oder Iconfonts.

Das originale `smb_network`-Symbol ist eine **Baum-/Organigrammform**: Kreis oben, senkrechter Stamm, **waagerechter Querbalken**, zwei senkrechte Schenkel zu den unteren Kreisen. **Keine diagonalen Abzweige.** Der Prüftest kontrolliert diese Geometrie.

Die beigelegten Dateien im Ordner `originale/` sind **unveränderte Screenshots**; sie bleiben die maßgebliche visuelle Vorlage. SVGs sind hochauflösende, manuell nachgezeichnete Umsetzungen der Originalformen, also keine binär identischen PNG-Ausschnitte. Vor der Freigabe die tatsächliche Windows-Qt-Darstellung optisch gegen die Originale prüfen.

Codex soll die fertigen Symboldateien als Assets übernehmen, nicht erneut `QStyle`-/Emoji-/Lucide-Symbole für diese Zustände erzeugen. Die fachliche Zuordnung und Tests stehen im Arbeitsauftrag 09.
