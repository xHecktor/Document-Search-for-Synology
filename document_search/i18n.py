"""Load Qt and application translations independently of regional formats."""

from contextlib import contextmanager
from functools import lru_cache
import os
import re
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import PySide6
from PySide6.QtCore import QLibraryInfo, QLocale, QObject, QTranslator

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


def interface_language():
    """The language installed with :func:`install_translations`; None for the English source texts."""
    from PySide6.QtCore import QCoreApplication

    return getattr(QCoreApplication.instance(), "_sds_language", None)


def date_display_format(*, with_time=False):
    """Qt display format for dates in the region of the system: "dd.MM.yyyy" for a German region.

    Order and separators come from the short date format of ``QLocale()``, which is
    ``QLocale.system()`` (the Windows region) unless a test sets a default; the interface
    language does not change them (docs/ui-regeln.md). Day and month get two digits and the
    year four, so empty fields and entered dates read the same way (task 43 D1, 6d).
    """
    text = _numeric_date_format(date_region())
    return text + " HH:mm:ss" if with_time else text


@lru_cache(maxsize=32)
def _numeric_date_format(region):
    short = region.dateFormat(QLocale.FormatType.ShortFormat)
    parts = re.split(r"(d+|M+|y+)", short)
    fields = sorted(part[0] for part in parts if part[:1] in "dMy" and part)
    if fields != ["M", "d", "y"] or any(len(part) > 2 for part in parts if part[:1] in "dM" and part):
        # A short format that names the weekday or the month: ISO keeps every field numeric.
        text = "yyyy-MM-dd"
    else:
        widths = {"d": "dd", "M": "MM", "y": "yyyy"}
        text = "".join(widths[part[0]] if part[:1] in widths and part else part for part in parts)
    return text


_DATE_REGION = []
_REGIONS = []
# Cached presentation can detect test overrides without building a QLocale.
region_revision = 0


@lru_cache(maxsize=1)
def _default_region():
    return QLocale()


@lru_cache(maxsize=32)
def _named_region(name):
    return QLocale(name)


def number_region():
    return _REGIONS[-1] if _REGIONS else _default_region()


def date_region():
    return _named_region(_DATE_REGION[-1]) if _DATE_REGION else number_region()


@contextmanager
def dates_as_in(name):
    """Date formats of the region ``name`` while the block runs; numbers keep the system region.

    This lets a caller set a date format independently of the numeric format.
    """
    global region_revision
    _DATE_REGION.append(name)
    region_revision += 1
    try:
        yield
    finally:
        _DATE_REGION.pop()
        region_revision += 1


@contextmanager
def using_region(name):
    """Dates and numbers as in the region ``name`` ("de_DE", "en_US") while the block runs (tests)."""
    global region_revision
    saved = QLocale()
    region = _named_region(name) if isinstance(name, str) else name
    _REGIONS.append(region)
    QLocale.setDefault(region)
    region_revision += 1
    try:
        yield
    finally:
        QLocale.setDefault(saved)
        _REGIONS.pop()
        region_revision += 1
        if not _REGIONS:
            _default_region.cache_clear()


class DateTexts(QObject):
    pass


def date_placeholder(display_format=None):
    """Placeholder for an empty date field: order and separators of the region, letters of the
    interface language ("TT.MM.JJJJ" in German, "DD.MM.YYYY" in English with a German region)."""
    display_format = display_format or date_display_format()
    #: Letters for day, month and year, in this order, that an empty date field shows,
    #: as in "MM/DD/YYYY". Exactly three letters.
    letters = DateTexts.tr("DMY")
    if len(letters) != 3:
        letters = "DMY"
    mapping = dict(zip("dMy", letters))
    text = "".join(mapping.get(character, character) for character in display_format)
    if interface_language() == "pseudo":
        from .i18n_pseudo import pseudotext

        return pseudotext(text)
    return text


_GERMAN = {}


def german_catalog():
    """The German catalog as its own translator, independent of the interface language."""
    if "translator" not in _GERMAN:
        catalog = TRANSLATIONS / "de.qm"
        source = catalog.with_suffix(".ts")
        if not getattr(sys, "frozen", False) and source.is_file():
            try:
                compile_catalog(source, catalog)
            except (OSError, subprocess.SubprocessError) as exc:
                diagnostics.event("translation_compile_failed", language="de", error=type(exc).__name__)
        translator = QTranslator()
        _GERMAN["translator"] = translator if translator.load(str(catalog)) else None
    return _GERMAN["translator"]


def in_german(function, *text_classes):
    """``function()`` with the ``tr`` of ``text_classes`` answering from the German catalog.

    For search words that should also match in German, whatever the interface language is
    (task 43 D1, 6b). Only for the GUI thread: the classes are patched while ``function`` runs.
    """
    translator = german_catalog()
    saved = {}
    for text_class in text_classes:
        saved[text_class] = text_class.__dict__.get("tr")

        def german(source, disambiguation=None, count=-1, _context=text_class.__name__):
            text = translator.translate(_context, source, disambiguation, count) if translator else ""
            text = text or source
            if count < 0:
                return text
            return text.replace("%Ln", number_region().toString(count)).replace("%n", str(count))

        text_class.tr = staticmethod(german)
    try:
        return function()
    finally:
        for text_class, original in saved.items():
            if original is None:
                del text_class.tr
            else:
                text_class.tr = original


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
