# Document Search for Synology

English · [Deutsch](README.de.md)

**Find any document on your Synology in seconds, right from Windows.**

Document Search for Synology is a Windows app for the full-text search of Synology
Universal Search. Type a word, see all matching files on the NAS at once, look at the
preview and open the document with a double click, whether it is stored locally,
synced by Synology Drive or only on the NAS.

![Main window with a search for "Invoice", the result list and a PDF preview](docs/images/en/main-window.png)

[What it does](#why) · [Scanned PDFs and OCR](#make-scanned-pdfs-searchable) · [Installation](#ready-in-three-steps) ·
[Privacy](#privacy) · [Manual](docs/manual/README.md)

## Why?

Universal Search already indexes everything on the NAS, file names and contents. In the
browser, however, searching is awkward: a small list, no real preview, and every file has
to be downloaded first. This app turns it into a fast search on the desktop.

- **Full text, not just file names:** finds the invoice even if the company name appears
  only inside the PDF.
- **Preview without opening:** PDF, Office, images, text and spreadsheets inside the app,
  with the search word highlighted.
- **Opens the file where it is:** locally, in the Synology Drive folder, through the network
  share or as a download from the NAS. Large files only after asking, with separate limits
  when you are away from home.
- **Scanned PDFs become searchable:** the app finds PDFs without text and adds it with OCR,
  on your own PC.
- **Related terms:** a search for "invoice" can also find "invoices" and "bill".
- **No second index, no cloud:** the app uses the index on the NAS. Search texts and
  documents do not leave your network.

## Make scanned PDFs searchable

A scanned contract is only a picture. Universal Search cannot read it, so you find it by its file
name at best. The window **PDF audit and OCR** solves this in three steps. OCR means that a program
recognizes the letters in the picture; the text then lies invisibly above the page, and the page
looks the same as before.

**1. Find the PDFs without text.** Choose folders and check them. For every PDF you see whether it is
searchable, partly searchable or without text, and which pages are affected. The app also notices
text layers that are unreadable or do not match the page.

![Check results: contracts and certificates without text, with page list and preview](docs/images/en/pdf-check.png)

**2. Recognize the text.** Mark the PDFs, choose the languages and start. The recognition runs on your
PC with Tesseract or PaddleOCR; no document is uploaded. You decide where the result goes: next to the
original, into a subfolder, into a folder of its own, or in place of the original, which is then kept
as a backup.

![OCR in the app: engine, languages, text layer and where the result is stored](docs/images/en/ocr-in-app.png)

**3. Check the result.** Every file shows how many pages received text. The preview shows the
recognized text at its place on the page, and one click switches to the original. After the next
indexing run on the NAS, Universal Search finds the contents.

![OCR results with the recognized text in the preview](docs/images/en/ocr-results.png)

**You already use ABBYY FineReader?** Then hand the PDFs over to a Hot Folder task. The app shows for
every file whether it is waiting, in progress or returned, files the results in the right place, and
tells you when Hot Folder is not running. Single files can be canceled.

![Handoff to an ABBYY Hot Folder with the state of every file](docs/images/en/ocr-abbyy.png)

Step by step: [PDF audit and OCR](docs/manual/pdf-check.md) in the manual.

## More features

### Find what is meant, not only what is typed

Click a word below the search box to add related terms, translations or your own terms. The app
suggests corrections for typing errors and also finds other spellings.

![Menu of a search word with related terms](docs/images/en/related-terms.png)

### Result filters, saved searches and Synology Drive

- Narrow results by file type, folder, availability or source without a new search on the NAS.
- Save frequent searches and start them again with one click.
- Also files that others shared with you in Synology Drive.
- Several NAS accounts side by side, for example a work and a private account, with one search
  across all of them.

### Synology Photos

Photos from your personal and shared space in Synology Photos appear in the same search. Narrow
them by album, place, tag, person or date, or show them on a map.

### Settings that make sense

How large may a file be before the app asks? At home it can be more than on the road. The
app detects where you are.

![Size limits at home and away](docs/images/en/settings-files.png)

## Ready in three steps

1. **Install:** get the installer from the
   [releases](https://github.com/xHecktor/Document-Search-for-Synology/releases/latest) and run it; Python or Git are not needed.
   To start from the source code instead: install Python 3.12 (64-bit) from python.org, download this repository (green **Code**
   button → **Download ZIP**, or `git clone`) and run `start.cmd`. The first start sets up
   everything else.
2. **Connect to the NAS:** the setup assistant asks for the DSM address and user account.
   The password is stored in the Windows Credential Manager.
3. **Search.** Everything else is in the [manual](docs/manual/README.md).

![Setup assistant on first start](docs/images/en/setup-assistant.png)

Optionally the setup assistant maps NAS folders to Windows folders and sets up helper
programs such as LibreOffice (Office preview) or Tesseract (OCR), each only after you confirm.

## Requirements

- Windows 11, 64-bit
- Synology NAS with the **Universal Search** package and the folders you want indexed
  (DSM → Universal Search → Indexed folders)
- a DSM user account with access to these folders

## Privacy

The app talks to your NAS. Search texts, documents and file names do not leave your network.
There is no telemetry and no cloud AI. The app connects to the internet only for these purposes:

- **GitHub:** at start it asks for a new version (can be switched off in the settings). Once per
  language it downloads word lists for the spelling check.
- **OpenStreetMap:** the photo map loads map tiles from tile.openstreetmap.org. OpenStreetMap thus
  sees which map areas you look at, and the request names this project as contact.
- **Only when you set them up:** dictionaries for related terms (OpenThesaurus, WikDict), OCR
  models (GitHub, Hugging Face) and helper programs (Python packages from PyPI, also at the first start
  from source code).
- **Only when you click it:** "Open in browser" on a photo opens its place in the map service you
  chose.

Credentials are kept by Windows, settings and cache in your user profile. "Share diagnostics"
removes file names, paths, search words, host names and user names unless you choose otherwise.

## More

- [Manual](docs/manual/README.md): setup, searching, preview, size limits, OCR, shortcuts
- [Changes per version](CHANGELOG.md)

License: [MIT](LICENSE). Synology, DSM and Universal Search are trademarks of Synology Inc.
This project is independent and not affiliated with Synology.

<sub>All images show invented sample data. Regenerate them with
`python scripts/github_images.py docs/images`.</sub>
