# Runtime licenses and notices

The application code is MIT. Qt/PySide/Shiboken are used as replaceable shared
libraries under LGPL 3; their license texts and upstream third-party notices are
included here. Qt modules offered only under GPL 3 (Charts, Data Visualization,
Graphs, Virtual Keyboard, Quick 3D, Quick Timeline, Shader Tools and the other
entries of `GPL_ONLY_MARKERS` in `scripts/build_windows.py`) are excluded from the
Windows bundle; the build fails if any of their files remain. Python, pypdf and the PyInstaller bootloader exception
notices are added from the pinned installed distributions during packaging.

There is no restriction on reverse engineering for debugging modifications to
LGPL libraries. The installer uses an ordinary directory with external DLLs;
users may replace compatible Qt/PySide libraries. No signature check prevents that.
The own source, build files and pinned dependency versions are in this repository.

Corresponding upstream source for the shipped Qt 6.10.3 and PySide 6.10.3:
https://github.com/qt/qtbase/tree/v6.10.3
https://github.com/qt/qtimageformats/tree/v6.10.3
https://github.com/qt/qtsvg/tree/v6.10.3
https://github.com/qt/qtwebengine/tree/v6.10.3 (including pinned Chromium/PDFium submodule)
https://github.com/pyside/pyside-setup/tree/v6.10.3

SOURCES.json records the authoritative downloaded notice files; SHA256.json
records their hashes. These are licensing materials, not copied application code.
LibreOffice is optional, separately installed and not part of this installer.

OpenThesaurus is an optional, separately downloaded dictionary, not bundled.
Source and text download: https://www.openthesaurus.de/about/download
https://www.openthesaurus.de/export/OpenThesaurus-Textversion.zip
The app elects the GNU Lesser General Public License (LGPL) offered there.
Downloaded text, its source header and license notice are retained in the local
application data folder and can be removed under Programme und Updates.
No search words are sent to OpenThesaurus.

truststore 0.10.5 (MIT) uses the operating-system HTTPS trust store.
Source: https://github.com/sethmlarson/truststore/tree/v0.10.5

Rechtschreibung (Teil S): Hunspell 1.7.2 wird unter Windows als vier DLLs
mitgeliefert (vendor/hunspell/win64; Herkunft, Lizenzen und Quelltext in
licenses/hunspell/README.md, Prüfsummen in SHA256.json). symspellpy 6.10.2 (MIT,
einschließlich SymSpell von Wolf Garbe) und editdistpy 0.5.0 (MIT) kommen aus
requirements.lock; ihre Lizenztexte fügt build_windows.py beim Packen hinzu.
Die Wortlisten FrequencyWords 2018 (Hermit Dave, CC BY-SA 4.0,
https://github.com/hermitdave/FrequencyWords) sind nicht gebündelt; die App lädt
sie bei Bedarf wie OpenThesaurus und legt je Liste eine Lizenzdatei daneben.
Es werden keine Suchwörter übertragen.
