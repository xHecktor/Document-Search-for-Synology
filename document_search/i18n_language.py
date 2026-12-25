"""Choose the UI language. Imports only QtCore, so the start screen process can use it."""

from pathlib import Path

from PySide6.QtCore import QLocale

TRANSLATIONS = Path(__file__).resolve().parents[1] / "translations"
LANGUAGES = ("en", "de")


def resolve_language(preference="auto", *, locale=None):
    if preference in LANGUAGES:
        return preference
    system_locale = QLocale.system() if locale is None else locale
    for tag in system_locale.uiLanguages():
        language = tag.split("-", 1)[0].lower()
        if language in LANGUAGES:
            return language
    return "en"


def language_changes(preference, started):
    """The interface would load another language than with the preference ``started`` of this run."""
    return resolve_language(preference) != resolve_language(started)


def saved_preference(folder):
    """Language chosen in the settings of this folder, for the start screen; "auto" if it cannot be read."""
    import json

    try:
        value = json.loads((Path(folder) / "settings.json").read_bytes().decode("utf-8-sig"))["ui_language"]
    except (OSError, ValueError, KeyError, TypeError):
        return "auto"
    return value if value in LANGUAGES else "auto"


def install_compiled_catalog(app, language):
    """Start screen: load an existing compiled catalog without compiling it.

    The English catalog only holds the singular and plural forms; without it the source texts appear.
    """
    from PySide6.QtCore import QTranslator

    translator = QTranslator(app)
    if translator.load(str(TRANSLATIONS / f"{language}.qm")) and app.installTranslator(translator):
        app._sds_start_translator = translator
        return True
    translator.deleteLater()
    return False
