"""Stable keys for program states, actions and sources; only their text is translated.

`ToolInfo.status`, `.action` and `.source` hold display texts. Program logic
compares `state`, `step` and `source_key`. Entries saved by earlier releases and
producers that set no key yet carry only the German text, kept in `LEGACY_*`.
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
}

ACTION = {
    'install': lambda: ToolStateTexts.tr("Install"),
    'add_languages': lambda: ToolStateTexts.tr("Add languages"),
    'upgrade': lambda: ToolStateTexts.tr("Update"),
    'install_uv': lambda: ToolStateTexts.tr("Install uv"),
    'unpin_upgrade': lambda: ToolStateTexts.tr("Release pin and update"),
    'self_test': lambda: ToolStateTexts.tr("Function check"),
    'setup_isolated': lambda: ToolStateTexts.tr("Set up isolated"),
    'open_abbyy': lambda: ToolStateTexts.tr("Open in ABBYY"),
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
}

# German display texts of earlier releases; identifiers, not shown again.
LEGACY_STATUS = {
    'unchecked': 'Nicht geprüft', 'update_unknown': 'Update nicht prüfbar', 'unsupported_version': 'Nicht unterstützte Version',
    'update_available': 'Update verfügbar', 'current': 'Aktuell', 'confirm_languages': 'Sprachübernahme bestätigen',
    'present': 'Vorhanden', 'ready': 'Bereit', 'uv_present': 'uv bereits vorhanden', 'uv_ready': 'Voraussetzung uv vorhanden',
    'error': 'Fehler', 'unknown': 'Unbekannt', 'checking': 'Prüfe',
}
LEGACY_ACTION = {
    'install': 'Installieren', 'add_languages': 'Sprachen ergänzen', 'upgrade': 'Aktualisieren', 'install_uv': 'uv installieren',
    'unpin_upgrade': 'Pin lösen und aktualisieren', 'self_test': 'Funktionsprüfung',
}
LEGACY_SOURCE = {
    'winget_bound': 'WinGet-Zuordnung', 'isolated_runtime': 'Isolierte Windows-CPU-Laufzeit', 'uv': 'Isoliertes uv-Tool',
    'uv_pinned': 'Isoliertes uv-Tool mit Versionspin',
}
FAILED = frozenset({'broken', 'language_check_failed', 'function_check_failed', 'error'})


def status(key):
    """Keyword arguments for `dataclasses.replace` or `ToolInfo`."""
    return dict(status=STATUS[key](), state=key)


def action(key=''):
    return dict(action=ACTION[key]() if key else '', step=key)


def source(key=''):
    return dict(source=SOURCE[key]() if key else '', source_key=key)


def current_state(info):
    """The key, unless code that sets no key replaced the status text since."""
    state = getattr(info, 'state', '')
    if state in STATUS and info.status not in (STATUS[state](), LEGACY_STATUS.get(state)):
        return ''
    return state


def has_status(info, *keys):
    state = current_state(info)
    if state:
        return state in keys
    if 'mismatch' in keys and info.status.startswith('Passt nicht'):
        return True
    texts = {LEGACY_STATUS[key] for key in keys if key in LEGACY_STATUS} | {STATUS[key]() for key in keys if key in STATUS}
    return info.status in texts


def has_action(info, *keys):
    step = getattr(info, 'step', '')
    if step in ACTION and info.action != ACTION[step]():
        step = ''
    if step:
        return step in keys
    texts = {LEGACY_ACTION[key] for key in keys if key in LEGACY_ACTION} | {ACTION[key]() for key in keys if key in ACTION}
    return bool(info.action) and info.action in texts


def has_source(info, *keys):
    key = getattr(info, 'source_key', '')
    if key in SOURCE and info.source != SOURCE[key]():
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
    'model_folder': lambda: ToolStateTexts.tr("Model folder"),
    'runtime_folder': lambda: ToolStateTexts.tr("Runtime folder"),
    'abbyy_compression': lambda: ToolStateTexts.tr("Image compression"),
    'abbyy_usage': lambda: ToolStateTexts.tr("App usage 30 days"),
    'fine_reader_path': lambda: ToolStateTexts.tr("FineReader program path"),
    'hot_folder_path': lambda: ToolStateTexts.tr("Hot Folder program path"),
}
CHECK_SOURCE = {
    'model_folder': 'Model folder', 'runtime_folder': 'Runtime folder',
    'abbyy_compression': 'Image compression', 'abbyy_usage': 'App usage 30 days',
    'fine_reader_path': 'FineReader program path', 'hot_folder_path': 'Hot Folder program path',
}
LEGACY_CHECK = {
    'model_folder': 'Modellordner', 'runtime_folder': 'Laufzeitordner',
    'abbyy_compression': 'Bildkompression', 'abbyy_usage': 'App-Verbrauch 30 Tage',
    'fine_reader_path': 'FineReader-Programmpfad', 'hot_folder_path': 'Hot-Folder-Programmpfad',
}


def check_label(key):
    return CHECK[key]()


def check_value(info, key, default=''):
    values = dict(getattr(info, 'checks', ()) or ())
    for label in (CHECK[key](), CHECK_SOURCE[key], LEGACY_CHECK[key]):
        if label in values:
            return values[label]
    return default
