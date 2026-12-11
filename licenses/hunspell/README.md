# Hunspell für Windows (mitgeliefert, Teil S1/S9)

Die App prüft die Rechtschreibung mit echtem Hunspell über `ctypes`
(`document_search/search/hunspell.py`). Unter Windows liegen dafür vier DLLs in
`vendor/hunspell/win64/` (zusammen etwa 3 MB); unter Linux nutzt die App
`libhunspell-1.7` des Systems, unter macOS Homebrew (`brew install hunspell`).

| Datei | Herkunft | Lizenz |
|---|---|---|
| `libhunspell-1.7-0.dll` | Hunspell 1.7.2, MSYS2-Paket `mingw-w64-x86_64-hunspell` | MPL 1.1, GPL 2 oder LGPL 2.1 (Wahl der App: LGPL 2.1) |
| `libstdc++-6.dll`, `libgcc_s_seh-1.dll` | GCC 13.1.0 (Rev6, Built by MSYS2 project), MSYS2-Paket `mingw-w64-x86_64-gcc-libs` | GPL 3 mit GCC Runtime Library Exception 3.1 |
| `libwinpthread-1.dll` | mingw-w64 winpthreads, MSYS2-Paket `mingw-w64-x86_64-libwinpthread` | MIT/BSD (siehe `winpthreads-COPYING`) |

Bezug: Die DLLs sind unverändert aus dem Rad `pyenchant-3.3.0-py3-none-win_amd64.whl`
(PyPI, SHA256 `04a5bd0e022ebe2e8c6d9e498ec3d650602e264ec5486e9c6a1b7f99c9507c49`,
Ordner `enchant/data/mingw64/bin/`) entnommen, das die MSYS2-Builds bündelt; dieselben
DLLs liefen im Labor (01.12.2026). Das MSYS2-Repository
war aus der Arbeitsumgebung nicht erreichbar. Prüfsummen in `licenses/SHA256.json`
(Schlüssel `../vendor/hunspell/win64/…`), Herkunft in `licenses/SOURCES.json`.
`scripts/build_windows.py` prüft die Prüfsummen vor dem Packen.

Quelltext: https://github.com/hunspell/hunspell/tree/v1.7.2 ,
https://github.com/gcc-mirror/gcc/tree/releases/gcc-13.1.0 ,
https://github.com/mingw-w64/mingw-w64/tree/v11.0.0/mingw-w64-libraries/winpthreads ,
Paketrezepte https://github.com/msys2/MINGW-packages (hunspell, gcc).
Die DLLs sind austauschbar (gewöhnliche Dateien neben der Anwendung, keine Signaturprüfung).

Wortlisten (FrequencyWords 2018, Hermit Dave, CC BY-SA 4.0) und LibreOffice-Wörterbücher
sind nicht Teil des Installers; die Listen lädt die App bei Bedarf wie OpenThesaurus
(mit Lizenzdatei, Seite „Programme und Updates“).
