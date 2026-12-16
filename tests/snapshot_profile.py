"""An invented "full" user profile for the text-snapshot isolation tests.

The profile holds what a real computer brings along: saved layout values in the
store of the application and in the store of earlier versions (registry under
Windows), small saved window, splitter and column sizes, a recently used search
filter, installed programs with versions and sizes on the program search path,
a LibreOffice installation with a spelling dictionary and a thesaurus, a
program receipt, OCR capacity values and a diagnosis log folder. Every value is
invented. The profile lives in a temporary folder and is removed afterwards.
"""

from contextlib import contextmanager
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory

from PySide6.QtCore import QByteArray, QSettings
from PySide6.QtWidgets import QWidget

PROGRAMS = {
    "tesseract": "tesseract 5.4.1",
    "soffice": "LibreOffice 24.8.1.2 synthetic",
    "gswin64c": "10.04.0",
    "gs": "10.04.0",
    "ocrmypdf": "16.5.0",
    "hunspell": "Hunspell 1.7.2",
    "winget": "v1.9.0",
}
# A recently chosen search filter as the filter picker stores it.
RECENT_FIELDS = ["SYNOMDExtension", "SYNOMDAcquisitionDate", "SYNOMDAuthors"]


def _executable(folder, name, answer):
    if os.name == "nt":
        path = folder / f"{name}.cmd"
        path.write_text(f"@echo {answer}\r\n", encoding="ascii")
    else:
        path = folder / name
        path.write_text("\n".join(("#!/bin/sh", f"echo '{answer}'", "")), encoding="ascii")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _sized(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:
        handle.truncate(size)
    return path


def _small_geometry():
    widget = QWidget()
    widget.resize(320, 240)
    geometry = widget.saveGeometry()
    widget.deleteLater()
    return geometry


def shrunk(value):
    """A saved value as a crowded profile would hold it: small sizes, other choices."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, (QByteArray, bytes)):
        return _small_geometry()
    if isinstance(value, (list, tuple)) and value and all(
            isinstance(item, int) or (isinstance(item, str) and item.isdigit()) for item in value):
        return [24 for _ in value]
    if isinstance(value, str) and value in {"true", "false"}:
        return "false" if value == "true" else "true"
    return value


@contextmanager
def recorded_layout_values():
    """Record the layout values the application saves while the block runs.

    Column widths that are only read (a table the snapshot never resizes) are recorded
    with their column count, so that the full profile can hold small widths for them too.
    """
    from document_search.ui.kit.table import ColumnLayout

    values = {}
    original_set, original_restore = QSettings.setValue, ColumnLayout._restore

    def record(settings, key, value):
        values[key] = value
        return original_set(settings, key, value)

    def restore(layout):
        if layout.key and layout.key not in values:
            values[layout.key] = [100] * layout.view.horizontalHeader().count()
        return original_restore(layout)

    QSettings.setValue, ColumnLayout._restore = record, restore
    try:
        yield values
    finally:
        QSettings.setValue, ColumnLayout._restore = original_set, original_restore


def _layout(path, values):
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    for key, value in values.items():
        settings.setValue(key, shrunk(value))
    settings.setValue("geometry", _small_geometry())
    settings.setValue("preview_visible", True)
    settings.setValue("preview/technical", True)
    settings.setValue("filter_picker/recent", RECENT_FIELDS)
    settings.sync()
    return settings


@contextmanager
def full_profile(layout_values=None):
    """Run the block with the invented full profile as the user's profile."""
    from document_search import diagnostics
    from document_search.ui import layout_store
    from document_search.ui.kit import style

    layout_values = dict(layout_values or {})
    names = ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "XDG_DATA_HOME", "XDG_CONFIG_HOME",
             "XDG_CACHE_HOME", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData", "PATH")
    saved_environment = {name: os.environ.get(name) for name in names}
    saved_kit = style._LAYOUT_SETTINGS
    saved_handlers = list(diagnostics.LOGGER.handlers)
    saved_level = diagnostics.LOGGER.level
    with TemporaryDirectory() as directory:
        root = Path(directory)
        home = root / "home"
        local = home / "AppData" / "Local"
        programs = root / "Programs"
        folders = dict(HOME=home, USERPROFILE=home, LOCALAPPDATA=local, APPDATA=home / "AppData" / "Roaming",
                       XDG_DATA_HOME=local, XDG_CONFIG_HOME=home / ".config", XDG_CACHE_HOME=home / ".cache",
                       ProgramFiles=programs, ProgramData=root / "ProgramData")
        folders.update({"ProgramFiles(x86)": programs, "ProgramW6432": programs})
        for folder in folders.values():
            folder.mkdir(parents=True, exist_ok=True)
        # Programs on the search path, LibreOffice with dictionaries below its share folder.
        office = programs / "LibreOffice"
        binary = office / "program"
        binary.mkdir(parents=True)
        for name, answer in PROGRAMS.items():
            _executable(binary, name, answer)
        _sized(binary / "soffice.exe", 535_552)
        extensions = office / "share" / "extensions" / "dict-de"
        (extensions).mkdir(parents=True)
        (extensions / "de_DE_frami.aff").write_text("SET UTF-8\n", encoding="utf-8")
        lines = {"de_DE_frami.dic": ("1", "synthetisch"), "th_de_DE_v2.dat": ("UTF-8", "synthetisch|1", "-|synthetic"),
                 "th_de_DE_v2.idx": ("UTF-8", "1", "synthetisch|6")}
        for name, rows in lines.items():
            (extensions / name).write_text("\n".join((*rows, "")), encoding="utf-8")
        _sized(programs / "Tesseract-OCR" / "tesseract.exe", 1_048_576)
        # Work data of the application.
        data = local / "SynologyDocumentSearch"
        data.mkdir(parents=True)
        (data / "components.json").write_text(
            '{"schema": 1, "ocrmypdf": {"path": "%s", "version": "16.5.0"}}'
            % str(binary / "ocrmypdf").replace("\\", "/"), encoding="utf-8")
        (data / "ocr-pc.json").write_text('{"cores": 2, "memory_mb": 1024}', encoding="utf-8")
        _sized(data / "office-cache" / "synthetic.pdf", 2048)
        app_folder = local / "SynologyDocumentSearch" / "Synology-Document-Search"
        app_folder.mkdir(parents=True)
        kit_layout = _layout(app_folder / "layout.ini", layout_values)
        legacy = _layout(root / "legacy-layout.ini", layout_values)
        # The invented program paths of the snapshots, as a real computer may have them: outside
        # Windows they are relative paths, below the working folder of the profile.
        for name in ("C:/Program Files/LibreOffice/program/soffice.exe",
                     "C:/Program Files/Tesseract-OCR/tesseract.exe"):
            if os.name != "nt":
                _sized(root / name, 535_552)
        working_folder = Path.cwd()
        try:
            os.chdir(root)
            for name, folder in folders.items():
                os.environ[name] = str(folder)
            os.environ["PATH"] = os.pathsep.join((str(binary), saved_environment["PATH"] or ""))
            style.set_layout_settings(kit_layout)
            previous_legacy = layout_store.replace_legacy_layout(legacy)
            diagnostics.configure(app_folder / "logs")
            try:
                yield root
            finally:
                layout_store.replace_legacy_layout(previous_legacy)
        finally:
            diagnostics.shutdown()
            for handler in saved_handlers:
                diagnostics.LOGGER.addHandler(handler)
            diagnostics.LOGGER.setLevel(saved_level)
            style.set_layout_settings(saved_kit)
            for name, value in saved_environment.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
            os.chdir(working_folder)
