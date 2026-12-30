# Document Search for Synology

English · [Deutsch](README.de.md)

A Windows program for searching with Synology Universal Search. It queries the search index
of the NAS and shows results, previews and file locations on the desktop.

![Main window with a search for "Invoice", the result list and a PDF preview](docs/images/en/main-window.png)

## Features

- **Search** in file names and contents, with AND, OR, NOT, phrases and wildcards
- **Search filters** for the query to the NAS: file type, folder, date, size, author and more
- **Result filters** for the loaded results, without a new query
- **Related terms**, translations and correction of typing errors
- **Saved searches** and search history
- **Preview** of PDF, Office, spreadsheets, images and text, with the search term highlighted
- **Opening files** from the Synology Drive folder, through a network share or as a download
- **Synology Drive and Photos:** shared files, photos by album, person, place and date
- **Several NAS accounts**, searched separately or together
- **PDF audit and OCR:** find PDFs without text and add it, with Tesseract, PaddleOCR or
  ABBYY Hot Folder

## Screenshots

### Search filters

Search filters narrow the query to the NAS, for example by extension, date or author. Several
conditions can be combined with AND and OR.

![Window with three search conditions](docs/images/en/search-filter-editor.png)

### Result filters

The left sidebar narrows the loaded results further without asking the NAS again. Here it shows
only PDF files since 1 January 2026.

![Result list narrowed to PDF files since 2026](docs/images/en/result-filters.png)

### Related terms

A click on a search word shows related terms and translations. The app also searches for the
terms you select.

![Menu of a search word with related terms](docs/images/en/related-terms.png)

### Search help

F1 opens the search help with examples of AND, OR, NOT, phrases, wildcards
and dates.

![Search help with examples of the query syntax](docs/images/en/search-help.png)

### Tiles

Results appear as a list or as tiles with a thumbnail.

![Results as tiles with a preview](docs/images/en/view-tiles.png)

### Map

Photos with a location appear on a map. The selection in the list and on the map belong
together; if you like, the list shows only photos in the visible area.

![Photos on the map with the result list on the left](docs/images/en/view-map.png)

### Several NAS accounts

Each account has its own sign-in and color. A search covers one account or several together.

![Settings with two NAS accounts](docs/images/en/settings-accounts.png)

### PDF audit and OCR

The PDF audit finds files without searchable text. Text recognition runs in the app or in an
external program.

![Check results with PDFs without text](docs/images/en/pdf-check.png)

### Setup

On first start, the setup guide leads through connection, sign-in and storage locations.

![Setup guide on first start](docs/images/en/setup-assistant.png)

## Requirements

- Windows 11, 64-bit
- Synology NAS with the **Universal Search** package and the folders you want indexed
  (DSM → Universal Search → Indexed folders)
- a DSM user account with access to these folders

## Installation

1. Download the installer from the
   [releases](https://github.com/xHecktor/Document-Search-for-Synology/releases/latest) and
   run it.
2. Enter the DSM address and user account in the setup guide. Windows stores the password in
   the Credential Manager.
3. Optionally assign storage locations and set up additional programs, such as LibreOffice for
   Office previews.

From source: install Python 3.12 (64-bit) from python.org, download this repository and run
`start.cmd`. The first start sets up the environment.

## Manual

| Page | Contents |
|---|---|
| [Setup](docs/manual/setup.md) | Installation, connection, storage locations |
| [Searching](docs/manual/searching.md) | Query syntax, search filters, related terms, saved searches |
| [Result filters](docs/manual/result-filters.md) | Narrow down loaded results |
| [Preview and opening files](docs/manual/preview-and-opening.md) | Views, preview, storage status, downloads |
| [Settings](docs/manual/settings.md) | All sections of the settings |
| [PDF audit and OCR](docs/manual/pdf-check.md) | Check PDFs and add text |

All pages: [table of contents](docs/manual/README.md). In the app, **Help → Manual** opens the
same pages.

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

## Development

The rules for contributions are in [AGENTS.md](AGENTS.md), changes per version in the
[changelog](CHANGELOG.md). The screenshots show invented sample data and are generated with
`python scripts/github_images.py docs/images`.

## License

[MIT](LICENSE). Synology, DSM and Universal Search are trademarks of Synology Inc. This project
is independent and not affiliated with Synology.
