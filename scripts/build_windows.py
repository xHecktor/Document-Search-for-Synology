"""Native Windows x64 one-directory bundle and per-user Inno Setup installer."""

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from document_search import __version__


def main():
    if os.name != "nt" or struct.calcsize("P") != 8:
        raise RuntimeError("Windows x64 is required; no cross-build is claimed.")
    from PySide6.QtCore import qVersion

    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    data = (ROOT / "Images/app.png").read_bytes()
    width, height = struct.unpack(">II", data[16:24])
    if max(width, height) > 256:
        raise RuntimeError("Icon dimensions must not exceed 256.")
    (build / "app.ico").write_bytes(
        struct.pack("<HHH", 0, 1, 1)
        + struct.pack(
            "<BBBBHHII", width % 256, height % 256, 0, 0, 1, 32, len(data), 22
        )
        + data
    )
    notices = ROOT / "licenses/runtime"
    notices.mkdir(parents=True, exist_ok=True)
    for name in ("pypdf", "pyinstaller", "altgraph", "symspellpy", "editdistpy"):
        dist = importlib.metadata.distribution(name)
        for member in dist.files:
            filename = Path(str(member)).name.lower()
            if filename.startswith(("license", "copying")):
                source = Path(dist.locate_file(member))
                if source.is_file():
                    shutil.copyfile(source, notices / (name + "-" + source.name))
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.exists():
        shutil.copyfile(python_license, notices / "Python-LICENSE.txt")
    shutil.copyfile(ROOT / "LICENSE", notices / "Application-MIT.txt")
    version = tuple(map(int, __version__.split("."))) + (0,)
    (build / "windows-version.txt").write_text(
        f"""VSVersionInfo(ffi=FixedFileInfo(filevers={version!r},prodvers={version!r},mask=0x3f,flags=0,OS=0x40004,fileType=1,subtype=0,date=(0,0)),kids=[StringFileInfo([StringTable('040904B0',[StringStruct('FileDescription','Document Search for Synology'),StringStruct('FileVersion','{__version__}'),StringStruct('ProductName','Document Search for Synology'),StringStruct('ProductVersion','{__version__}')])]),VarFileInfo([VarStruct('Translation',[1033,1200])])])""",
        encoding="utf-8",
    )
    hunspell = hunspell_binaries() + webview2_binaries()
    translation_datas = translation_data(build)
    spec = f"""from pathlib import Path
root=Path({str(ROOT)!r})
a=Analysis([str(root/'main.py')],pathex=[str(root)],binaries={hunspell!r},datas=[(str(root/'Images'),'Images'),(str(root/'document_search/ocr/paddle_plugin.py'),'document_search/ocr'),(str(root/'document_search/ocr/paddle-windows.lock'),'document_search/ocr'),(str(root/'document_search/ocr/paddle-family-models.json'),'document_search/ocr'),(str(root/'licenses'),'licenses'),(str(root/'document_search/ui/resources'),'document_search/ui/resources')],hiddenimports=['document_search.pdf_audit.worker','document_search.ocr.worker','document_search.ocr.discovery','document_search.self_test','document_search.ui.document_preview','document_search.search.wordlists','symspellpy','editdistpy','PySide6.QtSvg','PySide6.QtQuick','PySide6.QtWebView'],excludes=['tkinter','unittest','PySide6.QtWebEngineCore','PySide6.QtWebEngineWidgets','PySide6.QtWebEngineQuick','PySide6.QtCharts','PySide6.QtDataVisualization','PySide6.QtVirtualKeyboard'],noarchive=False)
from scripts.build_windows import keep_qt_translation
a.datas += {translation_datas!r}
for relative in ('tests/fixtures/ocr_scan.png', 'tests/fixtures/texte_de/vorschau.json', 'tests/fixtures/texte_de/hauptfenster.json', 'tests/fixtures/texte_de/ocr.json', 'tests/fixtures/texte_de/filterleiste.json'):
    a.datas.append((relative, str(root/relative), 'DATA'))
# No GPL-only Qt module is part of this application (licenses/README.md); QtQuick pulls their QML in.
gpl_only={GPL_ONLY_MARKERS!r}
a.binaries=[entry for entry in a.binaries if not any(name in entry[0].lower().replace('\\\\','/') for name in gpl_only)]
a.datas=[entry for entry in a.datas if not any(name in entry[0].lower().replace('\\\\','/') for name in gpl_only)]
a.datas=[entry for entry in a.datas if keep_qt_translation(entry[0])]
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='SynologyDocumentSearch',debug=False,strip=False,upx=False,console=False,icon=str(root/'build/app.ico'),version=str(root/'build/windows-version.txt'))
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='SynologyDocumentSearch')
"""
    spec_file = build / "SynologyDocumentSearch.spec"
    spec_file.write_text(spec, encoding="utf-8")
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(spec_file)],
        cwd=ROOT,
        check=True,
    )
    # The application no longer uses Qt WebEngine (developer tools moved to
    # Spyder). Anything a PyInstaller hook still collects is removed here and
    # listed for deletion on update, together with the patterns in installer.iss.
    base_size, removed_size = split_webengine(ROOT / "dist")
    found = gpl_only_files(ROOT / "dist/SynologyDocumentSearch")
    if found:
        raise RuntimeError("GPL-only Qt files in the bundle: " + ", ".join(found[:10]))
    missing = missing_bundle_files(ROOT / "dist/SynologyDocumentSearch")
    if missing:
        raise RuntimeError("Required files missing in the bundle: " + ", ".join(missing))
    extra = ROOT / "dist/SynologyDocumentSearch-webengine"
    (build / "webengine-cleanup.iss").write_text(webengine_cleanup(extra), encoding="utf-8-sig")
    shutil.rmtree(extra, ignore_errors=True)
    print(f"Base files {base_size / 2**20:.1f} MiB, removed WebEngine {removed_size / 2**20:.1f} MiB")
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Inno Setup 6/ISCC.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Inno Setup 6/ISCC.exe",
    ]
    compiler = next((path for path in candidates if path.is_file()), None)
    if compiler is None:
        raise RuntimeError(
            "Inno Setup 6 compiler is required; use the documented Windows runner."
        )
    subprocess.run(
        [
            str(compiler),
            "/DAppVersion=" + __version__,
            str(ROOT / "packaging/installer.iss"),
        ],
        cwd=ROOT,
        check=True,
    )
    installer = (
        ROOT / "dist" / f"Synology-Document-Search-{__version__}-Windows-x64.exe"
    )
    checksum = hashlib.sha256(installer.read_bytes()).hexdigest()
    (ROOT / "dist/SHA256SUMS").write_text(
        checksum + "  " + installer.name + "\n", encoding="ascii"
    )
    manifest = {
        "version": __version__,
        "python": sys.version.split()[0],
        "qt": qVersion(),
        "platform": "windows-x64",
        "installer": installer.name,
        "sha256": checksum,
        "size_mib": dict(
            base=round(base_size / 2**20, 1), removed_webengine=round(removed_size / 2**20, 1)
        ),
        "qt_binaries": [
            str(path.relative_to(ROOT / "dist/SynologyDocumentSearch"))
            for path in (ROOT / "dist/SynologyDocumentSearch").rglob("Qt6*.dll")
        ],
    }
    (ROOT / "dist/build-manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print("Windows installer built:", installer.name, checksum)


def translation_data(build):
    from document_search.i18n import TRANSLATIONS, compile_catalog

    catalogs = {name: compile_catalog(TRANSLATIONS / f"{name}.ts", build / f"translations/{name}.qm")
                for name in ("de", "en")}
    return [(f"translations/{name}.qm", str(catalog), "DATA") for name, catalog in catalogs.items()]


def keep_qt_translation(destination):
    path = destination.lower().replace("\\", "/")
    if not (path.startswith("pyside6/") and "/translations/" in path and path.endswith(".qm")):
        return True
    locale = Path(path).stem.rsplit("_", 1)[-1]
    return locale in {"de", "en"}


def hunspell_binaries():
    """Teil S9: die vier Hunspell-DLLs (vendor/hunspell/win64) nach Prüfsumme in licenses/SHA256.json.

    Ziel im Bündel: ``vendor/hunspell/win64`` unter ``sys._MEIPASS`` (``hunspell.bundled_folder``)."""
    manifest = json.loads((ROOT / "licenses/SHA256.json").read_text(encoding="utf-8"))
    entries = []
    for name in ("libhunspell-1.7-0.dll", "libstdc++-6.dll", "libgcc_s_seh-1.dll", "libwinpthread-1.dll"):
        path = ROOT / "vendor/hunspell/win64" / name
        expected = manifest.get("../vendor/hunspell/win64/" + name)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Hunspell-DLL fehlt oder weicht ab: {name}")
        entries.append((str(path), "vendor/hunspell/win64"))
    return entries


def webview2_binaries():
    """Teil W7: das WebView2-Plugin der Fotokarte (``QT_WEBVIEW_PLUGIN=webview2``).

    Die PyInstaller-Hooks sammeln ``PySide6/plugins/webview`` nicht ein; ohne die Datei bleibt die
    Karte im installierten Programm leer."""
    import PySide6

    path = Path(PySide6.__file__).parent / "plugins/webview/qtwebview_webview2.dll"
    if not path.is_file():
        raise RuntimeError(f"WebView2-Plugin fehlt: {path}")
    return [(str(path), "PySide6/plugins/webview")]


# Dateien, ohne die das gebaute Programm einen Teil verliert (relativ zum Programmordner).
REQUIRED_BUNDLE_FILES = (
    "_internal/PySide6/plugins/webview/qtwebview_webview2.dll",
    "_internal/PySide6/qml/QtWebView/qmldir",
    "_internal/PySide6/qml/QtQuick/qmldir",
    "_internal/PySide6/translations/qtbase_de.qm",
    "_internal/PySide6/translations/qtbase_en.qm",
    "_internal/vendor/hunspell/win64/libhunspell-1.7-0.dll",
    "_internal/translations/de.qm",
    "_internal/translations/en.qm",
)


def missing_bundle_files(base):
    """Pflichtdateien aus ``REQUIRED_BUNDLE_FILES``, die unter ``base`` fehlen."""
    return [name for name in REQUIRED_BUNDLE_FILES if not (Path(base) / name).is_file()]


# Teil W7: Qt-Module, die nur unter GPL 3 (oder kommerziell) stehen. QtQuick und QtWebView
# (Fotokarte) ziehen über die PySide6-Hooks die gesamte QML-Sammlung mit; die App braucht davon
# nur QtQuick und QtWebView. Verglichen wird mit dem Zielpfad in Kleinbuchstaben und "/".
GPL_ONLY_MARKERS = (
    "virtualkeyboard",
    "qtvkb",
    "qtcharts",
    "qt6charts",
    "datavisualization",
    "quick3d",
    "/qt3d/",
    "qt6graphs",
    "qtgraphs",
    "graphsplugin",
    "quicktimeline",
    "qtquick/timeline/",
    "shadertools",
    "bodymovin",
    "lottie",
    "grpc",
    "protobuf",
    "httpserver",
    "networkauth",
    "spatialaudio",
)


def gpl_only(name):
    """True, wenn ``name`` (Zielpfad im Bündel) zu einem reinen GPL-Modul gehört."""
    normal = str(name).lower().replace("\\", "/")
    return any(marker in normal for marker in GPL_ONLY_MARKERS)


def gpl_only_files(base):
    """Relative Pfade unter ``base``, die nach dem Bau noch zu einem reinen GPL-Modul gehören."""
    base = Path(base)
    return sorted(
        path.relative_to(base).as_posix()
        for path in base.rglob("*")
        if path.is_file() and gpl_only(path.relative_to(base).as_posix())
    )


WEBENGINE_MARKERS = (
    "webengine",
    "qtwebengine_locales",
    "icudtl.dat",
    "v8_context_snapshot",
)


def webengine_cleanup(extra):
    """Delete exactly these WebEngine files on every update.

    The list comes from the split tree, including QML descendants and
    translation files. Broad legacy patterns in installer.iss additionally
    cover payloads from older Qt versions. All paths remain under {app}.
    """
    extra = Path(extra)
    lines = ["; Generated from the optional payload by build_windows.py"]
    for path in sorted(extra.rglob("*")):
        if not path.is_file():
            continue
        relative = "\\".join(path.relative_to(extra).parts)
        if any(char in relative for char in "\r\n\0"):
            raise ValueError("Invalid optional component path")
        relative = relative.replace("{", "{{").replace('"', '""')
        lines.append('Type: files; Name: "{app}\\' + relative + '"')
    return "\n".join(lines) + "\n"


def split_webengine(dist):
    """Move Qt WebEngine files out of the application tree.

    Returns (base bytes, WebEngine bytes). The caller lists and discards them.
    """
    base = dist / "SynologyDocumentSearch"
    extra = dist / "SynologyDocumentSearch-webengine"
    if extra.exists():
        shutil.rmtree(extra)
    moved = 0
    for path in sorted(base.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        relative = path.relative_to(base)
        if not path.is_file() or not any(
            marker in str(relative).lower() for marker in WEBENGINE_MARKERS
        ):
            continue
        target = extra / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        moved += path.stat().st_size
        shutil.move(str(path), str(target))
    remaining = sum(p.stat().st_size for p in base.rglob("*") if p.is_file())
    return remaining, moved


if __name__ == "__main__":
    main()
