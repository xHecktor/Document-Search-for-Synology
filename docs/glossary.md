# Terms of the interface

One name per thing. Search filters change the request; result filters act on loaded results.
The left column holds the term of the German interface, the second one the English source text.

| German term | English term | Meaning | No longer used |
| --- | --- | --- | --- |
| Ähnliche Begriffe | Similar terms | Word forms and words of related meaning that are searched for as well | Synonym, Synonymgruppe, Erweiterung, Variante (in the interface), Feste Begriffe |
| Suchfilter | Search filters | Restriction that goes to the NAS with the request (new search) | NAS-Filter, NAS-Bedingung |
| Trefferfilter | Result filters | Restriction of the results already loaded, immediate, without a new request | Ansicht eingrenzen, Eingrenzung, Weitere Eingrenzungen, lokale Filter |
| Programme | Programs | LibreOffice, Tesseract, OCRmyPDF, PaddleOCR, Ghostscript, ABBYY, the app itself | Zusatzprogramme, Komponenten, OCR-Komponenten |
| Anmeldung | Sign-in | User account, password, two-factor code, session | Zugang, Zugangseintrag, Gerätetoken (in the interface) |
| Diesem Gerät vertrauen | Trust this device | DSM device identifier that skips the two-factor prompt on this PC | Gerätetoken, Gerätekennung |
| Verbindung | Connection | Whether DSM can be reached | (unchanged) |
| Speicherorte | Storage locations | Mapping of a NAS folder to a Windows folder | Zuordnung (as a page name), Mapping |
| Zwischenspeicher | Cache | Files cached locally for preview and opening | geladene Dateien |
| Bereit / Wird geprüft / Fehlt / Fehler / Update verfügbar / Vorhanden | Ready / Checking / Missing / Error / Update available / Present | States of programs and languages | Prüfung offen, Einsatzbereit, Erkannt |
| PDF-Prüfung | PDF check | Window and process for checking the text of PDFs | (otherwise the word "Prüfung" only as the state "Wird geprüft") |
| OCR-Kopie | OCR copy | New file `<Name>_OCR.pdf` next to the original | Kopie daneben |


## Preview and backup (0.39.0)

| German term | English term | Meaning |
| --- | --- | --- |
| Bild / Text / Beides | Image / Text / Both | Original image / positioned text on a white page / original with the text layer marked in yellow |
| Ganze Seite | Whole page | Complete page; the wheel and the navigation keys move page by page |
| Zwei Seiten nebeneinander | Two pages side by side | Page 1 alone, then 2+3, 4+5 |
| In OCR | In OCR | The same checkbox operation in the file list and the page list |
| Sicherung | Backup | Recycle bin or .bak next to the original; no replacing without a backup |
| Gemerkte Begriffe | Remembered terms | Added and excluded terms; ↺ brings back an excluded one |


## OCR jobs and terms (0.39.1)

| German term | English term | Meaning |
| --- | --- | --- |
| Übergabeordner | Handoff folder | PDF copies without OCR for the external program |
| Rückgabeordner | Return folder | PDFs with OCR from the external program |
| Ablage | Filing | Where the app stores checked finished PDFs: replace, next to the original, subfolder or own folder |
| Ergebnisnamen | Result names | Pattern for recognizing external PDFs, {name} stands for the source filename without .pdf |
| Fertige automatisch ablegen | File finished results automatically | Switched on per job; always off and locked when replacing |
| Ähnliche Begriffe verwalten | Manage similar terms | Dictionary, edited and own search words in the shared storage |
| Gefunden über | Found via | Search word and all similar terms that returned a result |

Limits of the similar terms: added terms first, then
up to three proven word forms and up to four rated dictionary terms
per word. At most eight requests in total, including the search word;
at most 1,000 results per additional request. Exact, quoted or already
Boolean expressions are not rewritten.
