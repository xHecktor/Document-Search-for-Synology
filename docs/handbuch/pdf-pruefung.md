# PDF-Prüfung und OCR

[English](../manual/pdf-check.md)

Gescannte PDFs haben oft keinen Text, Universal Search findet sie dann nicht. Die
PDF-Prüfung (**Werkzeuge → PDF-Prüfung und OCR …**, Strg+Umschalt+O) findet sie und
macht sie durchsuchbar. OCR heißt: Ein Programm erkennt die Buchstaben im Bild der
Seite. Der erkannte Text liegt unsichtbar über der Seite, sie sieht aus wie vorher.

**Auf dieser Seite:** [Kurz gesagt](#kurz-gesagt) · [Was du brauchst](#was-du-brauchst) ·
[Prüfen](#1-pdf-dateien-auswählen-und-prüfen) · [Auswählen](#2-prüfergebnisse-auswählen) ·
[OCR in dieser App](#3-ocr-in-dieser-app) · [ABBYY](#ocr-mit-abbyy-finereader) · [Ablage](#wohin-die-ergebnisse-kommen) ·
[Ergebnisse](#ocr-ergebnisse) · [Probleme](#wenn-etwas-nicht-klappt)

![PDF-Prüfung](../images/de/pdf-check.png)

## Kurz gesagt

1. **Werkzeuge → PDF-Prüfung und OCR …** öffnen, Ordner hinzufügen, **PDFs prüfen**.
2. In der Liste die PDFs markieren, deren Ergebnis **Kein extrahierbarer Text** oder
   **Teilweise durchsuchbar** ist.
3. In Schritt 3 **In dieser App** lassen, Sprachen prüfen und **OCR starten**.
4. Unter **OCR-Ergebnisse** ansehen. Die neuen Dateien liegen mit dem Zusatz `_OCR` neben
   den Originalen.

Probiere es zuerst mit Kopien von ein paar PDFs aus.

## Was du brauchst

- **Tesseract und OCRmyPDF** für OCR in der App. Beides richtest du in der **Einrichtungshilfe**,
  Schritt Programme, oder unter **Werkzeuge → Einstellungen → Programme und Updates** ein. Deutsch
  und Englisch müssen in Tesseract vorhanden sein, weitere Sprachen über **Sprachen verwalten …**.
- **PaddleOCR** ist optional. Bei **Automatisch** bevorzugt die App es nach bestandenem Selbsttest,
  sonst nimmt sie Tesseract.
- **Ghostscript** ist optional und nur für PDF/A nötig.
- **ABBYY FineReader** brauchst du nur für den Weg über einen Hot Folder.

Alles läuft auf deinem PC. Die App lädt Programme und Sprachmodelle herunter, aber kein Dokument hoch.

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

## 3. OCR in dieser App

![Schritt 3 mit OCR in der App](../images/de/ocr-in-app.png)

- **OCR-Engine:** **Voreinstellung verwenden** nimmt die Einstellung aus **Dokumentenverarbeitung**.
  Für diesen Auftrag kannst du eine andere wählen.
- **OCR-Sprachen:** Wähle nur Sprachen, die in den Dokumenten vorkommen. Zusätzliche Sprachen machen
  die Erkennung langsamer und unsicherer.
- **Textebene:** **Markierte Seiten ergänzen** erkennt nur Bildseiten ohne brauchbaren Text und behält
  vorhandenen digitalen Text. **OCR-Textebene erneuern** ersetzt ein früheres OCR-Ergebnis.
- **Seitenausrichtung** dreht liegende Seiten. **Schräglage** richtet schiefe Scans gerade und verändert
  dabei das Seitenbild. **PDF/A** erzeugt ein Archivformat.
- Die Zeile unten nennt die Zahl der PDFs und Seiten und die voraussichtliche Dauer.

**OCR starten** beginnt den Auftrag, du kannst ihn abbrechen. Bricht die App ab, bietet sie beim
nächsten Öffnen an, die Warteschlange fortzusetzen.

**Unsicher bei einer Seite?** Wähle sie in der Seitenliste und nimm **Probeerkennung dieser Seite**.
Das erkennt nur diese Seite und ändert keine Datei.

### Unlesbarer oder falscher Text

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

## OCR mit ABBYY FineReader

![Übergabe an einen ABBYY Hot Folder](../images/de/ocr-abbyy.png)

ABBYY Hot Folder überwacht einen Ordner und verarbeitet jede PDF, die dort ankommt. Die App legt
Kopien in diesen Ordner und holt die Ergebnisse ab.

**Einmal in ABBYY vorbereiten:**

1. **ABBYY Hot Folder** öffnen und eine Aufgabe anlegen. Eingang ist ein eigener lokaler Ordner,
   Ausgabe ein anderer lokaler Ordner.
2. Als Zeitplan **Jede Minute** und als Format PDF wählen, dazu die Sprachen.
3. Aufgabe starten und Hot Folder geöffnet lassen.

**In der App:**

1. PDFs markieren, in Schritt 3 **Externes Programm** und die ABBYY-Aufgabe wählen. Die App liest
   Ordner und Einstellungen aus der Aufgabe und zeigt Probleme an.
2. **An ABBYY übergeben**. Die Originale bleiben, wo sie sind; übergeben werden nur Kopien.
3. Die Tabelle zeigt jede Datei: **wartet im Eingang**, **in Bearbeitung**, **zurück** oder **Fehler**.
   Die App prüft jede Minute, mit **Jetzt prüfen** sofort.
4. Mit **Fertige automatisch ablegen** legt die App geprüfte Ergebnisse selbst ab, sonst über
   **Ergebnisse ablegen**. Vor dem Ersetzen von Originalen fragt sie immer.

Die App zeigt, ob ABBYY Hot Folder läuft, und warnt, wenn eine PDF drei Minuten nicht abgeholt wird.
Ob eine Aufgabe gestartet ist, teilt ABBYY der App nicht mit; das prüfst du in Hot Folder.
**Abbrechen** in der Zeile einer Datei löscht ihre Kopie im Übergabeordner und verwirft den Auftrag.
Das Original bleibt unverändert.

ABBYY verarbeitet ganze Dateien, die Auswahl einzelner Seiten gilt hier nicht. Mit **Anderes Programm**
bindest du jedes andere OCR-Programm an, das aus einem Ordner liest und in einen anderen schreibt.

## Wohin die Ergebnisse kommen

| Auswahl | Ergebnis |
|---|---|
| **Neben dem Original** | Neue Datei mit Zusatz, zum Beispiel `Vertrag_OCR.pdf` |
| **Unterordner neben dem Original** | Gleicher Name in einem Unterordner |
| **Eigener Ordner** | Alle Ergebnisse in einem Ordner deiner Wahl |
| **Original ersetzen** | Die durchsuchbare PDF tritt an die Stelle des Originals, immer mit Sicherung |

Die Beispielzeile zeigt den Pfad, der entsteht. Bei zu wenig erkanntem Text bleibt das Original
erhalten. Den Standard legst du unter **Einstellungen → Dokumentenverarbeitung** fest, je Auftrag
kannst du ihn ändern.

## Geschwindigkeit

![Einstellungen für die Texterkennung](../images/de/settings-ocr.png)

Das Zeitbudget je Datei beträgt 900 Sekunden plus 20 Sekunden je betroffener Seite, höchstens das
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

![OCR-Ergebnisse](../images/de/ocr-results.png)

Nach dem Lauf öffnet sich **OCR-Ergebnisse** im Prüfbereich. Wähle eine
Zeile, um die Ergebnisdatei im Textmodus zu sehen. Die Seitenliste hebt
bearbeitete Seiten hervor. **Original zeigen** wechselt zum Original oder
zu seiner Sicherung. Die Spalte **OCR-Ergebnis** auf dem Reiter
**Prüfergebnisse** enthält die gespeicherten Ergebnisse früherer Läufe.
Universal Search findet den ergänzten Text nach der nächsten Indizierung.

## Wenn etwas nicht klappt

**Der Startknopf ist grau.** Zeig mit der Maus darauf. Der Hinweis nennt den Grund, etwa dass keine
PDF markiert ist oder alle markierten schon durchsuchbar sind.

**Tesseract fehlt.** Unter **Einstellungen → Programme und Updates** einrichten und prüfen.

**Der Text ist schlecht erkannt.** Prüfe die Sprachen. Am besten gelingen Scans ab 300 dpi. Bei
schiefen Seiten **Schräglage** einschalten.

**ABBYY legt nicht los.** Sieh auf den Hinweis in der mittleren Karte. Öffne Hot Folder über den Knopf
dort und prüfe, ob die Aufgabe gestartet ist und ihr Zeitplan auf **Jede Minute** steht.

**Die NAS findet den Text noch nicht.** Universal Search muss die neue Datei erst indizieren. Prüfe, ob
ihr Ordner zu den indexierten Ordnern gehört.
