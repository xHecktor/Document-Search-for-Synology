"""Choose the UI language. Imports only QtCore, so the start screen process can use it."""

from pathlib import Path

from PySide6.QtCore import QLocale

TRANSLATIONS = Path(__file__).resolve().parents[1] / "translations"
LANGUAGES = ("en", "de")
LANGUAGE_SETTING_VISIBLE = False


def resolve_language(preference="auto", *, locale=None):
    if preference in LANGUAGES:
        return preference
    system_locale = QLocale.system() if locale is None else locale
    for tag in system_locale.uiLanguages():
        language = tag.split("-", 1)[0].lower()
        if language in LANGUAGES:
            return language
    return "en"


def application_language(preference="auto", *, locale=None, visible=None):
    """German while the language setting is hidden, otherwise the resolved preference."""
    if not (LANGUAGE_SETTING_VISIBLE if visible is None else visible):
        return "de"
    return resolve_language(preference, locale=locale)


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
