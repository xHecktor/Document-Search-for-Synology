# Begriffe der Oberfläche

Ein Name je Sache. Suchfilter ändern die Anfrage; Trefferfilter wirken auf geladene Treffer.

| Begriff | Bedeutung | Nicht mehr verwenden |
| --- | --- | --- |
| Ähnliche Begriffe | Wortformen und bedeutungsverwandte Wörter, die zusätzlich gesucht werden | Synonym, Synonymgruppe, Erweiterung, Variante (in der Oberfläche), Feste Begriffe |
| Suchfilter | Eingrenzung, die mit der Anfrage an die NAS geht (neue Suche) | NAS-Filter, NAS-Bedingung |
| Trefferfilter | Eingrenzung der bereits geladenen Treffer, sofort, ohne neue Anfrage | Ansicht eingrenzen, Eingrenzung, Weitere Eingrenzungen, lokale Filter |
| Programme | LibreOffice, Tesseract, OCRmyPDF, PaddleOCR, Ghostscript, ABBYY, die App selbst | Zusatzprogramme, Komponenten, OCR-Komponenten |
| Anmeldung | Benutzerkonto, Passwort, Zwei-Faktor-Code, Sitzung | Zugang, Zugangseintrag, Gerätetoken (in der Oberfläche) |
| Diesem Gerät vertrauen | DSM-Gerätekennung, die die Zwei-Faktor-Abfrage auf diesem PC überspringt | Gerätetoken, Gerätekennung |
| Verbindung | Erreichbarkeit der DSM | (unverändert) |
| Speicherorte | Zuordnung NAS-Ordner zu Windows-Ordner | Zuordnung (als Seitenname), Mapping |
| Zwischenspeicher | lokal zwischengespeicherte Dateien für Vorschau und Öffnen | geladene Dateien |
| Bereit / Wird geprüft / Fehlt / Fehler / Update verfügbar / Vorhanden | Zustände von Programmen und Sprachen | Prüfung offen, Einsatzbereit, Erkannt |
| PDF-Prüfung | Fenster und Vorgang für die Textprüfung von PDFs | (Wort „Prüfung“ sonst nur als Zustand „Wird geprüft“) |
| OCR-Kopie | neue Datei `<Name>_OCR.pdf` neben dem Original | Kopie daneben |


## Vorschau und Sicherung (0.39.0)

| Begriff | Bedeutung |
| --- | --- |
| Bild / Text / Beides | Originalbild / Positionstext auf weißer Seite / Original mit gelb markierter Textebene |
| Ganze Seite | Vollständige Seite, Rad und Navigationstasten blättern seitenweise |
| Zwei Seiten nebeneinander | Seite 1 einzeln, danach 2+3, 4+5 |
| In OCR | Gemeinsame Kästchenbedienung der Datei- und Seitenliste |
| Sicherung | Papierkorb oder .bak neben dem Original; kein Ersetzen ohne Sicherung |
| Gemerkte Begriffe | Hinzugefügte und ausgeschlossene Begriffe; ↺ holt einen Ausschluss zurück |


## OCR-Aufträge und Begriffe (0.39.1)

| Begriff | Bedeutung |
| --- | --- |
| Übergabeordner | PDF-Kopien ohne OCR für das externe Programm |
| Rückgabeordner | PDFs mit OCR vom externen Programm |
| Ablage | Wo die App geprüfte fertige PDFs speichert: ersetzen, daneben, Unterordner oder eigener Ordner |
| Ergebnisnamen | Muster zur Erkennung externer PDFs, {name} steht für den Quelldateinamen ohne .pdf |
| Fertige automatisch ablegen | Je Auftrag eingeschaltet; beim Ersetzen immer aus und gesperrt |
| Ähnliche Begriffe verwalten | Wörterbuch, bearbeitete und eigene Suchwörter im gemeinsamen Speicher |
| Gefunden über | Suchwort und alle ähnlichen Begriffe, die einen Treffer geliefert haben |

Begrenzung der ähnlichen Begriffe: hinzugefügte Begriffe zuerst, anschließend
bis zu drei nachgewiesene Wortformen und bis zu vier bewertete Wörterbuchbegriffe
je Wort. Insgesamt höchstens acht Anfragen einschließlich des Suchworts;
je zusätzlicher Anfrage höchstens 1.000 Treffer. Exakte, zitierte oder bereits
boolesche Ausdrücke werden nicht umgeschrieben.
