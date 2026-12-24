"""Task 43 C: the languages the user's documents are written in.

The only place that knows which languages are chosen and which of them is the main language. Spelling, spellings
in the content, word forms, synonyms and translations ask here; the interface language plays no part.

``document_languages`` empty means "not set" (settings from before this choice): German is always on, every other
language unless it is switched off in ``disabled_thesauri``. As soon as languages are chosen, only these count;
from ``disabled_thesauri`` only regional entries such as ``de-ch`` still apply.
"""
from dataclasses import dataclass
import re

GERMAN = 'de'
ENGLISH = 'en'
MAIN_OVERRIDE = None  # Teil S10: the test run sets the main language for the duration of a step


def normalized(language):
    return str(language or '').replace('_', '-').casefold()


def base_code(language):
    return normalized(language).split('-')[0]


def is_code(value):
    """Whether ``value`` can be stored as a document language: two or three letters, no region."""
    return isinstance(value, str) and re.fullmatch('[a-z]{2,3}', value) is not None


def user_region():
    """Language and region of the user (on Windows from the user LCID), e.g. ``de-de``."""
    from locale import getlocale, windows_locale
    from os import name

    region = getlocale()[0] or ''
    if name == 'nt':
        try:
            from ctypes import windll

            region = windows_locale.get(windll.kernel32.GetUserDefaultLCID(), region)
        except (AttributeError, OSError):
            pass
    return normalized(region)


def first_start_languages(locale=None):
    """Default without a settings file: the language of the Windows interface, with German also English."""
    from PySide6.QtCore import QLocale

    system = QLocale.system() if locale is None else locale
    for tag in system.uiLanguages():
        code = base_code(tag)
        if is_code(code) and code != 'und':
            return (GERMAN, ENGLISH) if code == GERMAN else (code,)
    return (ENGLISH,)


@dataclass(frozen=True)
class DocumentLanguages:
    chosen: tuple = ()
    disabled: tuple = ()
    region: str | None = None

    @classmethod
    def of(cls, dictionary):
        """The current choice of a ``Thesaurus``; ``None`` and simple stand-ins count as not set."""
        return cls(tuple(getattr(dictionary, 'document_languages', ()) or ()),
                   tuple(getattr(dictionary, 'disabled_thesauri', ()) or ()),
                   getattr(dictionary, 'spelling_region', None))

    def selected(self, language):
        """Whether a language or the package of a region (``de-ch``) is chosen."""
        variant = normalized(language)
        code = variant.split('-')[0]
        off = {normalized(value) for value in self.disabled}
        if not self.chosen:
            return code == GERMAN or (code not in off and variant not in off)
        return code in self.chosen and (variant == code or variant not in off)

    def select(self, dictionaries):
        return tuple(item for item in dictionaries if self.selected(item.language))

    def urgent(self, language):
        """Whether the search waits for the dictionaries of this language: chosen, or without a choice the main
        languages. The other installed ones are often about 60 and take minutes."""
        return base_code(language) in (self.chosen or (self.first, self.main, ENGLISH))

    @property
    def german(self):
        """Whether German sources and rules apply (OpenThesaurus, WikDict, compounds, umlauts)."""
        return self.selected(GERMAN)

    @property
    def main(self):
        """Language of the Windows region if chosen, otherwise German, English, the first chosen by code."""
        if MAIN_OVERRIDE:
            return MAIN_OVERRIDE
        code = base_code(user_region() if self.region is None else self.region)
        if not self.chosen:
            return code if is_code(code) else GERMAN
        return next((item for item in (code, GERMAN, ENGLISH) if item in self.chosen), min(self.chosen))

    @property
    def first(self):
        """Language of a word that several chosen languages know: German, otherwise the main language."""
        return GERMAN if self.german else self.main

    @property
    def unmarked(self):
        """Language of words without a recognised language and of terms without a language label."""
        return self.main if self.chosen else GERMAN

    def marked(self, language):
        """Whether a term of this language carries its language in the display."""
        return bool(language) and base_code(language) != self.unmarked

    def recognizes(self, language, *, translated=False):
        """Whether a word may count as a word of this language. ``translated``: the word comes from a WikDict
        pair; with German chosen its pairs are switched on separately (``disabled_translations``)."""
        return not self.chosen or base_code(language) in self.chosen or translated and self.german
