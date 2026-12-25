# Hunspell for Windows (shipped with the app)

The app checks spelling with the real Hunspell through `ctypes`
(`document_search/search/hunspell.py`). For Windows, four DLLs are in
`vendor/hunspell/win64/` (about 3 MB together); on Linux the app uses
`libhunspell-1.7` of the system, on macOS Homebrew (`brew install hunspell`).

| File | Origin | License |
|---|---|---|
| `libhunspell-1.7-0.dll` | Hunspell 1.7.2, MSYS2 package `mingw-w64-x86_64-hunspell` | MPL 1.1, GPL 2 or LGPL 2.1 (chosen by the app: LGPL 2.1) |
| `libstdc++-6.dll`, `libgcc_s_seh-1.dll` | GCC 13.1.0 (Rev6, Built by MSYS2 project), MSYS2 package `mingw-w64-x86_64-gcc-libs` | GPL 3 with GCC Runtime Library Exception 3.1 |
| `libwinpthread-1.dll` | mingw-w64 winpthreads, MSYS2 package `mingw-w64-x86_64-libwinpthread` | MIT/BSD (see `winpthreads-COPYING`) |

Source of the files: the DLLs are taken unchanged from the wheel `pyenchant-3.3.0-py3-none-win_amd64.whl`
(PyPI, SHA256 `04a5bd0e022ebe2e8c6d9e498ec3d650602e264ec5486e9c6a1b7f99c9507c49`,
folder `enchant/data/mingw64/bin/`), which bundles the MSYS2 builds; the same
DLLs were tried out before they were adopted. The MSYS2 repository
could not be reached from the working environment. Checksums in `licenses/SHA256.json`
(keys `../vendor/hunspell/win64/…`), origin in `licenses/SOURCES.json`.
`scripts/build_windows.py` verifies the checksums before packaging.

Source code: https://github.com/hunspell/hunspell/tree/v1.7.2 ,
https://github.com/gcc-mirror/gcc/tree/releases/gcc-13.1.0 ,
https://github.com/mingw-w64/mingw-w64/tree/v11.0.0/mingw-w64-libraries/winpthreads ,
package recipes https://github.com/msys2/MINGW-packages (hunspell, gcc).
The DLLs can be replaced (ordinary files next to the application, no signature check).

Word lists (FrequencyWords 2018, Hermit Dave, CC BY-SA 4.0) and LibreOffice dictionaries
are not part of the installer; the app downloads the lists on demand like OpenThesaurus
(with a license file, page "Programs and updates").
