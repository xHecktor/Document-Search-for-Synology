"""Load Qt and application translations independently of regional formats."""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import PySide6
from PySide6.QtCore import QLibraryInfo, QTranslator

from . import console_process, diagnostics, i18n_language
from .i18n_language import LANGUAGES, resolve_language


TRANSLATIONS = i18n_language.TRANSLATIONS
LANGUAGE_SETTING_VISIBLE = i18n_language.LANGUAGE_SETTING_VISIBLE


def application_language(preference="auto", *, locale=None):
    return i18n_language.application_language(preference, locale=locale, visible=LANGUAGE_SETTING_VISIBLE)


def key_text(*sequences):
    """Shortcuts as the platform writes them in the interface language: "Strg+Z" in German.

    Several sequences are joined with " / ". Use it for a shortcut inside a tooltip, so the
    tooltip never carries a fixed "Ctrl" or "Strg".
    """
    from PySide6.QtGui import QKeySequence

    native = QKeySequence.SequenceFormat.NativeText
    return " / ".join(QKeySequence(sequence).toString(native) for sequence in sequences)


def compile_catalog(source, target):
    """Refresh a catalog atomically. A warm start only checks timestamps."""
    source, target = Path(source), Path(target)
    if target.is_file() and target.stat().st_mtime_ns >= source.stat().st_mtime_ns:
        return target

    executable = Path(PySide6.__file__).resolve().with_name("lrelease.exe" if os.name == "nt" else "lrelease")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as folder:
        compiled = Path(folder) / target.name
        console_process.run(
            [str(executable), "-nounfinished", str(source), "-qm", str(compiled)],
            purpose="compile_translations", capture_output=True, check=True, timeout=15,
        )
        compiled.replace(target)
    return target


def install_translations(app, language):
    """Install the selected language. Testlauf can supply its own selection."""
    for translator in getattr(app, "_sds_translators", ()):
        app.removeTranslator(translator)
        translator.deleteLater()
    app._sds_translators = []
    app._sds_language = language
    if language is None:
        return

    qt_folder = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    pseudo = language == "pseudo"
    qt_language = "en" if pseudo else language
    catalog = TRANSLATIONS / f"{'de' if pseudo else language}.qm"
    source = catalog.with_suffix(".ts")
    if not getattr(sys, "frozen", False) and source.is_file():
        try:
            compile_catalog(source, catalog)
        except (OSError, subprocess.SubprocessError) as exc:
            diagnostics.event("translation_compile_failed", language=language, error=type(exc).__name__)

    qt = QTranslator(app)
    qt.load(str(qt_folder / f"qtbase_{qt_language}.qm"))
    if pseudo:
        from .i18n_pseudo import PseudoTranslator

        catalog_translator = PseudoTranslator(app, catalog)
    else:
        catalog_translator = QTranslator(app)
        catalog_translator.load(str(catalog))
    for translator in (qt, catalog_translator):
        if not translator.isEmpty() and app.installTranslator(translator):
            app._sds_translators.append(translator)
        else:
            translator.deleteLater()

    return language


@contextmanager
def using_language(app, language):
    previous = getattr(app, "_sds_language", None)
    if language == previous:
        yield
        return
    install_translations(app, language)
    try:
        yield
    finally:
        install_translations(app, previous)
