"""Stable keys for program states, actions and sources; only their text is translated.

`ToolInfo.status`, `.action` and `.source` hold display texts or, from producers
that run in worker threads, the key itself (`state_key`, `step_key`, `source_only`).
Program logic compares `state`, `step` and `source_key`; windows show
`status_text`, `action_text` and `source_text`, translated in the GUI thread.
Entries saved by earlier releases carry only the German text, kept in `LEGACY_*`.
"""
from PySide6.QtCore import QObject


class ToolStateTexts(QObject):
    pass


STATUS = {
    'unchecked': lambda: ToolStateTexts.tr("Not checked"),
    'update_unknown': lambda: ToolStateTexts.tr("Update not checkable"),
    'path_not_found': lambda: ToolStateTexts.tr("Program path not found"),
    'not_installed': lambda: ToolStateTexts.tr("Optional, not installed"),
    'broken': lambda: ToolStateTexts.tr("Faulty installation"),
    'unsupported_version': lambda: ToolStateTexts.tr("Unsupported version"),
    'models_missing': lambda: ToolStateTexts.tr("Language models missing"),
    'model_config_missing': lambda: ToolStateTexts.tr("Model configuration missing"),
    'update_available': lambda: ToolStateTexts.tr("Update available"),
    'current': lambda: ToolStateTexts.tr("Up to date"),
    'language_check_failed': lambda: ToolStateTexts.tr("Language check failed"),
    'version_unreadable': lambda: ToolStateTexts.tr("Version format not recognized"),
    'path_uncheckable': lambda: ToolStateTexts.tr("Program path not checkable"),
    'setup_unconfirmed': lambda: ToolStateTexts.tr("Setup not confirmed"),
    'stopped': lambda: ToolStateTexts.tr("Further steps stopped"),
    'confirm_languages': lambda: ToolStateTexts.tr("Confirm language transfer"),
    'function_check_failed': lambda: ToolStateTexts.tr("Installed, function check failed"),
    'present': lambda: ToolStateTexts.tr("Present"),
    'ready': lambda: ToolStateTexts.tr("Ready"),
    'language_check_pending': lambda: ToolStateTexts.tr("Installed, language check pending"),
    'check_uv': lambda: ToolStateTexts.tr("Check the uv installation"),
    'check_prerequisites': lambda: ToolStateTexts.tr("Check prerequisites"),
    'uv_present': lambda: ToolStateTexts.tr("uv already present"),
    'uv_ready': lambda: ToolStateTexts.tr("Prerequisite uv present"),
    'uv_unconfirmed': lambda: ToolStateTexts.tr("uv setup not confirmed"),
    'pin_active': lambda: ToolStateTexts.tr("Version pin still active"),
    'foreign_runtime': lambda: ToolStateTexts.tr("Foreign runtime not checked"),
    'runtime_unconfirmed': lambda: ToolStateTexts.tr("Runtime not confirmed"),
    'language_pack_missing': lambda: ToolStateTexts.tr("Language pack missing"),
    'model_update_available': lambda: ToolStateTexts.tr("Model update available"),
    'check_model_files': lambda: ToolStateTexts.tr("Check model files"),
    'error': lambda: ToolStateTexts.tr("Error"),
    'unknown': lambda: ToolStateTexts.tr("Unknown"),
    'missing': lambda: ToolStateTexts.tr("Missing"),
    'cancelled': lambda: ToolStateTexts.tr("Canceled"),
    'setup_unfinished': lambda: ToolStateTexts.tr("Setup not completed"),
    'installed_present': lambda: ToolStateTexts.tr("Installed, present"),
    'preview_check_failed': lambda: ToolStateTexts.tr("Installed, preview check failed"),
    'not_started': lambda: ToolStateTexts.tr("Not started"),
    'settings_changed': lambda: ToolStateTexts.tr("Settings changed, check again"),
    'not_completed': lambda: ToolStateTexts.tr("Not completed"),
    'check_cancelled': lambda: ToolStateTexts.tr("Check canceled"),
    'function_passed': lambda: ToolStateTexts.tr("Function check passed"),
    'function_failed': lambda: ToolStateTexts.tr("Function check failed"),
    'check_impossible': lambda: ToolStateTexts.tr("Check not possible"),
    'models_checked': lambda: ToolStateTexts.tr("Language models checked"),
    'model_removed': lambda: ToolStateTexts.tr("Model removed, check the function again"),
    'demo_unchecked': lambda: ToolStateTexts.tr("Demo mode, not checked"),
    'path_changed': lambda: ToolStateTexts.tr("Program path changed, check again"),
    'removal_cancelled': lambda: ToolStateTexts.tr("Uninstallation canceled"),
    'removal_unconfirmed': lambda: ToolStateTexts.tr("Uninstallation not confirmed"),
    'runtime_removed_other': lambda: ToolStateTexts.tr("Selected runtime removed, another one detected"),
    'uninstalled': lambda: ToolStateTexts.tr("Uninstalled"),
    'via_ocr_setup': lambda: ToolStateTexts.tr("Check in the OCR setup"),
    # A job waits for or runs in its worker.
    'installing': lambda: ToolStateTexts.tr("Installing or updating"),
    'uninstalling': lambda: ToolStateTexts.tr("Uninstalling"),
    'installing_models': lambda: ToolStateTexts.tr("Installing language models"),
    'removing_model': lambda: ToolStateTexts.tr("Removing language model"),
    'checking_release': lambda: ToolStateTexts.tr("Checking the release"),
    'checking': lambda: ToolStateTexts.tr("Checking"),
}
# Job states: the program is being checked or changed.
ACTIVE = frozenset({'installing', 'uninstalling', 'installing_models', 'removing_model', 'checking_release',
                    'checking'})

ACTION = {
    'install': lambda: ToolStateTexts.tr("Install"),
    'add_languages': lambda: ToolStateTexts.tr("Add languages"),
    'upgrade': lambda: ToolStateTexts.tr("Update"),
    'install_uv': lambda: ToolStateTexts.tr("Install uv"),
    'unpin_upgrade': lambda: ToolStateTexts.tr("Release pin and update"),
    'self_test': lambda: ToolStateTexts.tr("Function check"),
    'setup_isolated': lambda: ToolStateTexts.tr("Set up isolated"),
    'open_abbyy': lambda: ToolStateTexts.tr("Open in ABBYY"),
    'set_up': lambda: ToolStateTexts.tr("Set up"),
}

SOURCE = {
    'winget': lambda: ToolStateTexts.tr("WinGet"),
    'manual': lambda: ToolStateTexts.tr("Manual or custom"),
    'winget_bound': lambda: ToolStateTexts.tr("WinGet mapping"),
    'manual_pip': lambda: ToolStateTexts.tr("Manual, pip or pipx"),
    'uv': lambda: ToolStateTexts.tr("Isolated uv tool"),
    'uv_pinned': lambda: ToolStateTexts.tr("Isolated uv tool with version pin"),
    'uv_custom': lambda: ToolStateTexts.tr("uv with custom requirements"),
    'isolated_runtime': lambda: ToolStateTexts.tr("Isolated Windows CPU runtime"),
    'abbyy_installed': lambda: ToolStateTexts.tr("Existing ABBYY installation"),
    'custom': lambda: ToolStateTexts.tr("Custom"),
    'local_program': lambda: ToolStateTexts.tr("Local program"),
    'registered': lambda: ToolStateTexts.tr("Registered installation"),
    'vendor_download': lambda: ToolStateTexts.tr("Official vendor download"),
}

# German display texts of earlier releases; identifiers, not shown again.
LEGACY_STATUS = {
    'unchecked': 'Nicht geprüft', 'update_unknown': 'Update nicht prüfbar', 'unsupported_version': 'Nicht unterstützte Version',
    'update_available': 'Update verfügbar', 'current': 'Aktuell', 'confirm_languages': 'Sprachübernahme bestätigen',
    'present': 'Vorhanden', 'ready': 'Bereit', 'uv_present': 'uv bereits vorhanden', 'uv_ready': 'Voraussetzung uv vorhanden',
    'error': 'Fehler', 'unknown': 'Unbekannt', 'checking': 'Prüfe', 'missing': 'Fehlt',
    'not_installed': 'Optional, nicht installiert', 'path_not_found': 'Programmpfad nicht gefunden',
    'broken': 'Fehlerhafte Installation', 'cancelled': 'Abgebrochen', 'setup_unfinished': 'Einrichtung nicht abgeschlossen',
    'setup_unconfirmed': 'Einrichtung nicht bestätigt', 'installed_present': 'Installiert, Vorhanden',
    'preview_check_failed': 'Installiert, Vorschauprüfung fehlgeschlagen', 'not_started': 'Nicht gestartet',
    'settings_changed': 'Einstellungen geändert, erneut prüfen', 'not_completed': 'Nicht abgeschlossen',
    'check_cancelled': 'Prüfung abgebrochen', 'function_passed': 'Funktionsprüfung bestanden',
    'function_failed': 'Funktionsprüfung fehlgeschlagen', 'check_impossible': 'Prüfung nicht möglich',
    'models_checked': 'Sprachmodelle funktionsgeprüft', 'model_removed': 'Modell entfernt, Funktion erneut prüfen',
    'demo_unchecked': 'Demomodus, nicht geprüft', 'path_changed': 'Programmpfad geändert, erneut prüfen',
    'removal_cancelled': 'Deinstallation abgebrochen', 'removal_unconfirmed': 'Deinstallation nicht bestätigt',
    'runtime_removed_other': 'Ausgewählte Laufzeit entfernt, weitere erkannt', 'uninstalled': 'Deinstalliert',
    'via_ocr_setup': 'Über OCR-Einrichtung prüfen', 'stopped': 'Weitere Schritte gestoppt',
    'installing': 'Installiere oder aktualisiere', 'uninstalling': 'Deinstalliere',
    'installing_models': 'Installiere Sprachmodelle', 'removing_model': 'Entferne Sprachmodell',
    'checking_release': 'Release prüfen',
}
LEGACY_ACTION = {
    'install': 'Installieren', 'add_languages': 'Sprachen ergänzen', 'upgrade': 'Aktualisieren', 'install_uv': 'uv installieren',
    'unpin_upgrade': 'Pin lösen und aktualisieren', 'self_test': 'Funktionsprüfung', 'set_up': 'Einrichten',
}
LEGACY_SOURCE = {
    'winget_bound': 'WinGet-Zuordnung', 'isolated_runtime': 'Isolierte Windows-CPU-Laufzeit', 'uv': 'Isoliertes uv-Tool',
    'uv_pinned': 'Isoliertes uv-Tool mit Versionspin', 'manual': 'Manuell oder benutzerdefiniert',
    'winget': 'WinGet', 'local_program': 'Lokales Programm', 'registered': 'Registrierte Installation',
    'vendor_download': 'Offizieller Herstellerdownload',
}
FAILED = frozenset({'broken', 'language_check_failed', 'function_check_failed', 'error', 'function_failed',
                    'preview_check_failed', 'not_completed', 'setup_unfinished'})


def status(key):
    """Keyword arguments for `dataclasses.replace` or `ToolInfo`."""
    return dict(status=STATUS[key](), state=key)


def action(key=''):
    return dict(action=ACTION[key]() if key else '', step=key)


def source(key=''):
    return dict(source=SOURCE[key]() if key else '', source_key=key)


def state_key(key):
    """Like `status`, without translating: for producers in worker threads and stored states."""
    return dict(status=key, state=key)


def step_key(key=''):
    return dict(action=key, step=key)


def source_only(key=''):
    return dict(source=key, source_key=key)


def current_state(info):
    """The key, unless code that sets no key replaced the status text since."""
    state = getattr(info, 'state', '')
    if state in STATUS and info.status not in (state, STATUS[state](), LEGACY_STATUS.get(state)):
        return ''
    return state


def _legacy(table, text):
    return next((key for key, value in table.items() if value == text), '')


def status_text(info):
    """Displayed program state; call it in the GUI thread."""
    from .tool_messages import is_message, message_text

    state = current_state(info) or (info.status if info.status in STATUS else _legacy(LEGACY_STATUS, info.status))
    if state in STATUS:
        return STATUS[state]()
    if is_message(info.status):
        return message_text(info.status)
    return info.status


def _step(info):
    step = getattr(info, 'step', '')
    if step in ACTION and info.action not in (step, ACTION[step](), LEGACY_ACTION.get(step)):
        step = ''
    return step or _legacy(LEGACY_ACTION, info.action)


def action_text(info):
    step = _step(info)
    return ACTION[step]() if step in ACTION else info.action


def _source(info):
    key = getattr(info, 'source_key', '')
    if key in SOURCE and info.source not in (key, SOURCE[key](), LEGACY_SOURCE.get(key)):
        key = ''
    return key or _legacy(LEGACY_SOURCE, info.source)


def source_text(info):
    key = _source(info)
    return SOURCE[key]() if key in SOURCE else info.source


def check_text(label, value):
    """A row of `ToolInfo.checks`; producers in worker threads store keys."""
    from .tool_messages import message_text

    key = label if label in CHECK else _legacy(CHECK_SOURCE, label) or _legacy(LEGACY_CHECK, label)
    return (CHECK[key]() if key else label), message_text(value)


def has_status(info, *keys):
    state = current_state(info)
    if state:
        return state in keys
    if 'mismatch' in keys and info.status.startswith('Passt nicht'):
        return True
    texts = {LEGACY_STATUS[key] for key in keys if key in LEGACY_STATUS} | {STATUS[key]() for key in keys if key in STATUS}
    return info.status in texts or info.status in keys


def has_action(info, *keys):
    step = getattr(info, 'step', '')
    if step in ACTION and info.action not in (step, ACTION[step]()):
        step = ''
    if step:
        return step in keys
    texts = {LEGACY_ACTION[key] for key in keys if key in LEGACY_ACTION} | {ACTION[key]() for key in keys if key in ACTION}
    return bool(info.action) and info.action in texts


def has_source(info, *keys):
    key = getattr(info, 'source_key', '')
    if key in SOURCE and info.source not in (key, SOURCE[key]()):
        key = ''
    if key:
        return key in keys
    texts = {LEGACY_SOURCE[key] for key in keys if key in LEGACY_SOURCE} | {SOURCE[key]() for key in keys if key in SOURCE}
    return bool(info.source) and info.source in texts


def failed(info):
    state = current_state(info)
    if state:
        return state in FAILED
    return any(word in info.status.casefold() for word in ('fehler', 'fehlgeschlagen', 'nicht abgeschlossen'))


# Labels of `ToolInfo.checks` that program logic reads back. Proofs saved
# earlier or in another language carry the English source or German label.
CHECK = {
    'purpose': lambda: ToolStateTexts.tr("Task"),
    'setup': lambda: ToolStateTexts.tr("Setup"),
    'model_folder': lambda: ToolStateTexts.tr("Model folder"),
    'runtime_folder': lambda: ToolStateTexts.tr("Runtime folder"),
    'abbyy_compression': lambda: ToolStateTexts.tr("Image compression"),
    'abbyy_usage': lambda: ToolStateTexts.tr("App usage 30 days"),
    'fine_reader_path': lambda: ToolStateTexts.tr("FineReader program path"),
    'hot_folder_path': lambda: ToolStateTexts.tr("Hot Folder program path"),
}
CHECK_SOURCE = {
    'purpose': 'Task', 'setup': 'Setup',
    'model_folder': 'Model folder', 'runtime_folder': 'Runtime folder',
    'abbyy_compression': 'Image compression', 'abbyy_usage': 'App usage 30 days',
    'fine_reader_path': 'FineReader program path', 'hot_folder_path': 'Hot Folder program path',
}
LEGACY_CHECK = {
    'purpose': 'Aufgabe', 'setup': 'Einrichtung',
    'model_folder': 'Modellordner', 'runtime_folder': 'Laufzeitordner',
    'abbyy_compression': 'Bildkompression', 'abbyy_usage': 'App-Verbrauch 30 Tage',
    'fine_reader_path': 'FineReader-Programmpfad', 'hot_folder_path': 'Hot-Folder-Programmpfad',
}


def check_label(key):
    return CHECK[key]()


def check_value(info, key, default=''):
    values = dict(getattr(info, 'checks', ()) or ())
    for label in (key, CHECK[key](), CHECK_SOURCE[key], LEGACY_CHECK[key]):
        if label in values:
            return values[label]
    return default
