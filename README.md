# Document Search for Synology

English · [Deutsch](README.de.md)

**Find any document on your Synology in seconds, right from Windows.**

Document Search for Synology is a Windows app for the full-text search of Synology
Universal Search. Type a word, see all matching files on the NAS at once, look at the
preview and open the document with a double click, whether it is stored locally,
synced by Synology Drive or only on the NAS.

![Main window with a search for "Rechnung", the result list and a PDF preview](docs/bilder/hauptfenster.png)

> **No release yet.** The first installer will follow soon. Until then the app starts from the
> source code, see [Ready in three steps](#ready-in-three-steps).

> The user interface is currently German; English is in progress.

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
- **Related terms:** a search for "Rechnung" can also find "Rechnungen" and "Beleg".
- **No second index, no cloud:** the app uses the index on the NAS. Search texts and
  documents do not leave your network.

## More features

### Make scanned PDFs searchable

The PDF check finds PDFs without text, such as scanned contracts, and makes them
searchable with OCR, either with Tesseract inside the app or through an existing ABBYY
FineReader hot folder. The original can be kept.

![PDF check with scanned contracts and page preview](docs/bilder/pdf-pruefung.png)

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

![Size limits at home and away](docs/bilder/einstellungen-dateien.png)

## Ready in three steps

1. **Install:** once there is a release, get the installer from the
   [releases](https://github.com/xHecktor/Document-Search-for-Synology/releases/latest) and run it; Python or Git are not needed. Until then:
   install Python 3.12 (64-bit) from python.org, download this repository (green **Code**
   button → **Download ZIP**, or `git clone`) and run `start.cmd`. The first start sets up
   everything else.
2. **Connect to the NAS:** the setup assistant asks for the DSM address and user account.
   The password is stored in the Windows Credential Manager.
3. **Search.** Everything else is in the [manual](docs/manual/README.md).

![Setup assistant on first start](docs/bilder/einrichtungshilfe.png)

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
`python scripts/github_bilder.py docs/bilder`.</sub>
