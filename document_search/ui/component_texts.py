"""Texts and states of the program and dictionary rows, shared by the component table and its details."""
from PySide6.QtCore import QObject

from ..formatting import number
from ..tool_messages import SEPARATOR, message_key


class ComponentTexts(QObject):
    pass


PROGRAM_LICENSES = {
    'libreoffice': 'MPL 2.0',
    'tesseract': 'Apache 2.0',
    'ocrmypdf': 'MPL 2.0',
    'paddleocr': 'Apache 2.0',
    'ghostscript': lambda: ComponentTexts.tr("AGPL or commercial license"),
    'abbyy': lambda: ComponentTexts.tr("proprietary license"),
}


def program_license(key):
    value = PROGRAM_LICENSES[key]
    return value() if callable(value) else value


SPELLING_KEYS = ('hunspell', 'wordlists')
HUNSPELL_BUILD = 'MSYS2 mingw-w64-x86_64-hunspell 1.7.2'


def hunspell_license():
    return ComponentTexts.tr("MPL 1.1, GPL 2 or LGPL 2.1")


def wordlist_note():
    #: %1 is the Search page, %2 its Spelling section.
    text = ComponentTexts.tr("Built in the background, once and after a dictionary change; searching continues. Only languages chosen under %1 › %2. License CC BY-SA 4.0 (Hermit Dave, FrequencyWords).")
    return text.replace('%1', ComponentTexts.tr("Search")).replace('%2', ComponentTexts.tr("Spelling"))


# State keys of the dictionary rows, with their text and tone.
DICTIONARY_STATES = {
    'ready': (lambda: ComponentTexts.tr("Ready"), 'ready'),
    'loaded': (lambda: ComponentTexts.tr("Loaded"), 'ready'),
    'update': (lambda: ComponentTexts.tr("Update available"), 'warning'),
    'busy': (lambda: ComponentTexts.tr("In progress"), 'checking'),
    'checking': (lambda: ComponentTexts.tr("Being checked"), 'checking'),
    'error': (lambda: ComponentTexts.tr("Error"), 'error'),
    'setting_up': (lambda: ComponentTexts.tr("Being set up"), 'checking'),
    'not_found': (lambda: ComponentTexts.tr("Not found"), 'error'),
    'not_loaded': (lambda: ComponentTexts.tr("Not loaded"), 'neutral'),
}
# `Thesaurus.state()` reports these keys.
_THESAURUS_STATES = {'checking': 'checking', 'error': 'error', 'ready': 'ready', 'not_loaded': 'not_loaded'}


def dictionary_state_text(key):
    return DICTIONARY_STATES[key][0]() if key in DICTIONARY_STATES else key


def dictionary_level(key):
    return DICTIONARY_STATES[key][1] if key in DICTIONARY_STATES else 'neutral'


def wordlist_base_of(dictionary):
    from .main.spelling_setup import wordlist_base
    return wordlist_base(dictionary)


def wordlist_state_text(state):
    """State of one language as in draft 0452e L ("Ready · 94 MB", "Building … 60 %")."""
    from .settings_dictionaries import size_label
    kind = state['zustand']
    if kind == 'bereit':
        return ComponentTexts.tr("Ready · %1").replace('%1', size_label(state.get('groesse', 0)))
    if kind == 'baut':
        return ComponentTexts.tr("Building … %1 %").replace('%1', number(state.get('prozent', 0)))
    if kind == 'laedt':
        return ComponentTexts.tr("Loading …")
    if kind == 'fehler':
        return ComponentTexts.tr("Error")
    if kind == 'keine_liste':
        return ComponentTexts.tr("No list available")
    return ComponentTexts.tr("Waiting")


def spelling_row(key, dictionary, flow):
    """Rows "Spelling (Hunspell …)" and "Word lists (FrequencyWords)" (draft 0452e L); column 3 is a state key."""
    import os
    from ..search import hunspell

    if key == 'hunspell':
        ready, version, _ = hunspell.library_state()
        name = ComponentTexts.tr("Spelling (Hunspell, bundled)") if os.name == 'nt' else ComponentTexts.tr("Spelling (Hunspell, system)")
        return [name, version or '–', '–', 'ready' if ready else 'not_found']
    states = getattr(dictionary, 'wordlist_states', {}) or {}
    counted = [state for state in states.values() if state['zustand'] != 'keine_liste']
    done = sum(state['zustand'] == 'bereit' for state in counted)
    total = len(counted)
    running = flow is not None and flow.wordlist_setup() is not None and flow.wordlist_setup().running()
    #: %1 counts the languages ready, %n all languages.
    installed = ComponentTexts.tr("%1 of %n language(s)", '', total).replace('%1', number(done)) if total else '–'
    if any(state['zustand'] == 'fehler' for state in counted) and not running:
        status = 'error'
    elif total and done == total:
        status = 'ready'
    elif running or any(state['zustand'] in ('baut', 'laedt', 'wartet') for state in counted):
        status = 'setting_up'
    else:
        status = 'not_loaded'
    return [ComponentTexts.tr("Word lists (FrequencyWords)"), installed, ComponentTexts.tr("As of %1").replace('%1', '2018'), status]


def component_status(info):
    from .theme import component_state
    return component_state(info)[1]


def download_fraction(status):
    """Share of a download from its progress message, None when the status reports none."""
    import re
    if message_key(status) == 'download_progress':
        values = status.split(SEPARATOR)[1:3]
    else:
        match = re.search(r'([0-9.]+) MB von ([0-9.]+) MB', status)
        values = match.groups() if match else ()
    try:
        done, total = (float(value) for value in values)
    except ValueError:
        return None
    return done / max(.1, total)


def development_branch_text():
    return ComponentTexts.tr("Development branch (updates only for main)")


# Ghostscript failures whose details are in the log.
_LOGGED_MESSAGES = frozenset({'ghostscript_stage_failed', 'signature_unreadable', 'signature_invalid', 'installer_changed',
                              'ghostscript_setup_failed', 'download_timeout', 'download_too_large', 'download_incomplete',
                              'download_target', 'download_source'})


def log_worthy(message):
    """Whether a Ghostscript message points to the log; messages of earlier releases are German text."""
    key = message_key(message)
    if key:
        return key in _LOGGED_MESSAGES
    return any(word in message for word in ('Signatur', 'Setup', 'Download', 'Ghostscript –'))
