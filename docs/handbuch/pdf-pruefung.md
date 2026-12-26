# PDF-Prüfung und OCR

[English](../manual/pdf-check.md)

Gescannte PDFs haben oft keinen Text, Universal Search findet sie dann nicht. Die
PDF-Prüfung (**Werkzeuge → PDF-Prüfung und OCR …**, Strg+Umschalt+O) findet sie und
macht sie durchsuchbar.

![PDF-Prüfung](../images/pdf-check.png)

## 1. PDF-Dateien auswählen und prüfen

Ordner hinzufügen und **PDFs prüfen**. Die App prüft lokal verfügbare PDFs.
Netzwerkfreigaben benötigen deine ausdrückliche Freigabe. Unveränderte
Dateien werden aus dem gespeicherten Prüfstand übernommen.

Bei auffälligem Text vergleicht Tesseract eine Seite mit dem Seitenbild. Über
den Pfeil neben **PDFs prüfen** startet **Gründlich prüfen (langsamer)** den
Abgleich für jede PDF mit Textseiten. Die Rückfrage zeigt die geschätzte
Zusatzdauer. Während des Abgleichs kannst du die Liste weiter verwenden
und die Prüfung abbrechen.

## 2. Prüfergebnisse auswählen

**Text nicht lesbar** bedeutet, dass die vorhandene Textebene überwiegend
unbrauchbare Zeichen enthält. Bei **Text weicht vom Seitenbild ab** hat
Tesseract auf dem Bild andere Wörter gefunden als in der Textebene.
**Teilweise durchsuchbar** und **Kein extrahierbarer Text** helfen dabei,
Bildseiten für die OCR zu finden. **Seiten für OCR** zählt die Seiten für
den gewählten Modus. Rechts zeigen die Seitenliste und die **Probeerkennung
dieser Seite**, welche Seiten sich bearbeiten lassen. Die Leertaste markiert
die ausgewählten PDFs.

Die Spalte **Hinweise** nennt zum Beispiel Anhänge, Formularwerte, große
Seiten oder zusätzlichen Text im Seitenbild. Ausführliche Erklärungen
stehen im Tooltip, in den Dateiinformationen und im CSV-Export. Der Filter
**Hinweise** zeigt Dateien mit solchen Eigenschaften. Dynamische
XFA-Formulare und PDF-Mappen erscheinen als eigene Ergebnisse.

## 3. OCR

- **In dieser App:** mit Tesseract (über OCRmyPDF) oder PaddleOCR. Sprachen unter
  **OCR-Sprachen**. Bricht die App ab, bietet sie beim nächsten Öffnen an, die
  Warteschlange fortzusetzen.
- **Externes Programm:** Übergabe an einen ABBYY-FineReader-Hot-Folder. Die App
  überwacht Übergabe und Rückgabe und zeigt je Datei den Zustand. Sie zeigt
  auch, ob ABBYY Hot Folder läuft, und warnt, wenn eine PDF drei Minuten nicht
  abgeholt wird. Ob eine Aufgabe gestartet ist, teilt ABBYY der App nicht mit;
  das prüfst du in Hot Folder. **Abbrechen** in der Zeile einer Datei löscht
  ihre Kopie im Übergabeordner und verwirft den Auftrag. Das Original bleibt
  unverändert.

Bei unlesbarem oder abweichendem Text fragt die App nach dem Verfahren.

- **Textebene darüberlegen** ergänzt eine unsichtbare Ebene. Das Seitenbild
  und die Schärfe bleiben erhalten. Die PDF wächst um die neue Ebene.
  Kopieren oder Vorlesen in anderen Programmen kann auch den ursprünglichen
  Text liefern.
- **Seiten als Bild neu aufbauen** entfernt die defekte Textebene. Die
  bearbeiteten Seiten werden zu Bildern. Zoomen kann die Schrift weicher
  zeigen. Links und Formularfelder auf diesen Seiten gehen verloren.

Die gemeinsame Rückfrage bündelt erforderliche Freigaben für geschützte
Dateien, Formularwerte und Originalersatz bei Anhängen. Mit einer OCR-Kopie
kannst du ausgefüllte Formularwerte in den Seitentext übernehmen. Die App
prüft Namen und Inhalt der eingebetteten Anhänge vor dem Ablegen.

**Ablage:** Original ersetzen (immer mit Sicherung), neben dem Original mit
Namenszusatz, in einem Unterordner oder in einem eigenen Ordner. Bei zu wenig
erkanntem Text bleibt das Original erhalten. Das Dateizeitbudget beträgt
900 Sekunden plus 20 Sekunden je betroffener Seite, höchstens das
eingestellte Zeitlimit.

**Rechenleistung:** Unter Einstellungen → Dokumentenverarbeitung zeigt
**Dieser PC** die einmal ermittelten Kerne und den Arbeitsspeicher
(**Neu ermitteln** nach einem Umbau). **Gleichzeitige Seiten** steht auf
**Automatisch** (Kerne minus einer, so viele Seiten wie in den
Arbeitsspeicher passen, höchstens acht) oder auf einer festen Zahl. Darunter
stehen der Speicherbedarf und die voraussichtliche Dauer; sie wird nach jedem
Lauf aus deinen Messungen genauer. Die Zeile unter dem Startknopf nennt die
voraussichtliche Dauer des Auftrags. Ist beim Start wenig Arbeitsspeicher frei,
verarbeitet die App für diesen Lauf weniger Seiten gleichzeitig und meldet das.

## OCR-Ergebnisse

Nach dem Lauf öffnet sich **OCR-Ergebnisse** im Prüfbereich. Wähle eine
Zeile, um die Ergebnisdatei im Textmodus zu sehen. Die Seitenliste hebt
bearbeitete Seiten hervor. **Original zeigen** wechselt zum Original oder
zu seiner Sicherung. Die Spalte **OCR-Ergebnis** auf dem Reiter
**Prüfergebnisse** enthält die gespeicherten Ergebnisse früherer Läufe.
Universal Search findet den ergänzten Text nach der nächsten Indizierung.
