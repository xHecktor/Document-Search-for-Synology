"""German names of version 0.47.0 and earlier: the only place that still knows them.

Later versions write English names to settings, histories, caches, logs and the splash channel. Readers translate
the old names with these tables once; everything that is written uses the new names. The module loads nothing,
because ``splash.py`` and the bootstrap need it before the interface.
"""

# Splash screen: a running bootstrap of 0.47.0 starts the splash screen before the update and passes its
# channel to the new ``main.py``. Then the splash screen understands only these names.
SPLASH_OPTION = '--startbild'
SPLASH_OFF_OPTION = '--ohne-startbild'
SPLASH_ENV_CHANNEL = 'SDS_STARTBILD_KANAL'
SPLASH_ENV_PID = 'SDS_STARTBILD_PID'
SPLASH_COMMANDS = {'step': 'schritt', 'alive': 'lebt', 'done': 'fertig', 'state': 'zustand', 'image': 'bild'}
SPLASH_STEPS = {'load': 'laden', 'settings': 'einstellungen', 'take_over': 'uebernehmen', 'window': 'fenster'}
# Options of the test run; both names work.
TEST_RUN_OPTION = '--testlauf'
REPORT_OPTION = '--bericht'
ORIGINAL_DESTINATION_OPTION = '--testlauf-downloadziel-original'
# Keys of old test plans: list of the steps, action of a step (``scripts/convert_test_plan.py`` converts them).
TEST_PLAN_STEPS, TEST_PLAN_ACTION = 'schritte', 'aktion'
# Setting that allows the test-run interface.
TEST_RUN_SETTING = 'testlauf_enabled'
# Colors of the NAS accounts in the settings.
ACCOUNT_COLORS = {'blue': 'blau', 'green': 'gruen', 'violet': 'violett', 'red': 'rot', 'turquoise': 'tuerkis',
                  'brown': 'braun', 'gray': 'grau'}
# Start times next to the settings.
START_TIMES_FILE = 'startzeiten.json'
START_TIMES_STEPS = 'schritte'
# Folder of the thumbnail cache next to the downloaded copies; renamed on first use.
THUMBNAIL_FOLDER = 'Miniaturen'
# Display settings (``layout.ini``): whether the match area of the preview is open.
MATCH_EXPANDED_KEY = 'preview/fundstelle_expanded'
# Until 0.46.1 the key of a collapsed history group ended in the German heading.
HISTORY_GROUPS = {'today': 'Heute', 'week': 'Diese Woche', 'older': 'Älter'}

# Folders of the spelling check next to the settings and in the cache. They keep their names: the name of a built
# suggestion search depends on the path of its list, so moving them would build all languages again.
SPELLING_FOLDER = 'rechtschreibung'
WORDLISTS_FOLDER = 'wortlisten'
# Status of the NAS filters in ``operator-status.json`` (until 0.46.1), and an unknown DSM or package version there.
OPERATOR_STATUSES = {'confirmed': 'bestätigt', 'open': 'offen', 'suspicious': 'verdächtig', 'refuted': 'widerlegt'}
OPERATOR_UNKNOWN_VERSION = 'unbekannt'
# Date of the source in the ``origin`` of a WikDict database.
WIKDICT_SOURCE_DATE = ' · Datenstand '
# Date of a dictionary as display text (until 0.45).
DICTIONARY_DATE = 'Stand %d.%m.%Y'

# Program states (``tool_states.py``): saved proofs and entries of earlier releases hold the display text.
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
LEGACY_CHECK = {
    'purpose': 'Aufgabe', 'setup': 'Einrichtung',
    'model_folder': 'Modellordner', 'runtime_folder': 'Laufzeitordner',
    'abbyy_compression': 'Bildkompression', 'abbyy_usage': 'App-Verbrauch 30 Tage',
    'fine_reader_path': 'FineReader-Programmpfad', 'hot_folder_path': 'Hot-Folder-Programmpfad',
}
LEGACY_MISMATCH = 'Passt nicht'
LEGACY_FAILED_WORDS = ('fehler', 'fehlgeschlagen', 'nicht abgeschlossen')
# PDF check (``pdf_audit/keys.py``): results saved before 0.46.2 hold the display text.
LEGACY_REASONS = {
    "Online-Platzhalter; wird nicht heruntergeladen.": "placeholder",
    "PDF größer als 128 MiB; nicht vollständig geprüft.": "too_large",
    "Keine gültige PDF-Datei oder Größenlimit überschritten.": "invalid",
    "Zertifikatsverschlüsselung wird nicht unterstützt.": "certificate",
    "Öffnungspasswort erforderlich oder Passwort nicht korrekt.": "password",
    "Dynamische Formulare werden erst beim Öffnen aufgebaut. Die PDF-Prüfung kann ihren Inhalt nicht erfassen.": "xfa",
    "Die Dokumente dieser PDF-Mappe liegen als eingebettete Dateien vor.": "collection",
    "Keine Seiten oder mehr als 10.000 Seiten; nicht vollständig geprüft.": "pages",
    "Textmenge einer Seite überschreitet das Prüf-Limit.": "text_limit",
    "PDF beschädigt, nicht erreichbar oder nicht sicher analysierbar.": "damaged",
    "Zeitlimit von 60 Sekunden überschritten.": "timeout",
    "PDF-Prüfprozess konnte die Datei nicht vollständig prüfen.": "worker_failed",
    "Verknüpfung wird nicht automatisch verfolgt.": "link",
    "Datei verweist außerhalb des ausgewählten Ordners.": "outside",
    "Netzwerkzugriff nicht aktiviert.": "network",
    "Datei wurde während der Prüfung verändert.": "changed",
    "Datei nicht erreichbar.": "unreachable",
    "Der Speichergrenzwert des Prüfprozesses konnte nicht gesetzt werden.": "memory_limit",
    "Autorisierte PDF-Vorbereitung fehlgeschlagen.": "preparation_failed",
    "Nicht vollständig lokal verfügbar. Keine Bereitstellung.": "not_local",
    "SMB-Zugriff nicht bestätigt.": "smb_not_confirmed",
}
LEGACY_NOTES = {
    "Auffällig, Abgleich nicht möglich (Tesseract fehlt)": "tesseract_missing",
    "Auffällig, Abgleich nicht möglich (OCR-Sprachpakete fehlen)": "languages_missing",
    "Auffällig, Abgleich konnte nicht abgeschlossen werden.": "incomplete",
}
# Snapshot of the storage status in the log folder; every version overwrites it.
STORAGE_SNAPSHOT_FILE = 'speicherstatus.json'
# Measured OCR times in the data folder; the content is the same.
OCR_TIMES_FILE = 'ocr-dauer.json'
# Manifest of a downloaded copy (and its temporary file) in the cache folder.
DOWNLOAD_MARKERS = ('eintrag.json', 'eintrag.json.tmp')
# Diagnostics log: areas (also the kind ``Programme``) and recorded reasons of failures.
LOG_AREAS = {'programs': 'Programme', 'search': 'Suche', 'connection': 'Verbindung', 'dictionary': 'Wörterbuch',
             'preview': 'Vorschau'}
LOG_REASONS = {
    'A requirement or request could not be confirmed.': 'Voraussetzung oder Anfrage konnte nicht bestätigt werden.',
    'Network or file access failed.': 'Netzwerk- oder Dateizugriff fehlgeschlagen.',
    'Invalid value while drawing': 'Ungültiger Wert bei der Darstellung',
    'Wrong data type while drawing': 'Unpassender Datentyp bei der Darstellung',
    'Expected value is missing': 'Erwarteter Wert fehlt',
    'Invalid cell index': 'Ungültiger Zellindex',
    'File access failed': 'Dateizugriff fehlgeschlagen',
    'Unexpected error in the interface': 'Unerwarteter Fehler in der Oberfläche',
}
# API diagnosis (``api_diagnostics/values.py``): results, versions and lights in stored and exported reports.
DIAGNOSTIC_VALUES = {
    'unknown': 'unbekannt', 'confirmed': 'Bestätigt', 'contradicted': 'Widersprüchlich',
    'not_verifiable': 'Nicht überprüfbar', 'not_confirmed': 'Nicht bestätigt',
    'green': 'grün', 'yellow': 'gelb', 'red': 'rot', 'grey': 'grau',
}
# Marks for removed content in stored reports and captured requests.
REDACTION_MARKS = {'[anonymized]': '[anonymisiert]', '[removed]': '[entfernt]', '[truncated]': '[begrenzt]',
                   '[search-term]': '[suchbegriff]'}
# Log field ``connection`` of share_autoconnect for a connection without a drive letter (up to 0.46.5).
SHARE_NO_DRIVE = 'ohne Laufwerk'
# Session states of the sign-in manager (``auth/states.py``) as display texts.
SESSION_STATES = {
    'Verbunden': 'connected',
    'Anmeldung erforderlich': 'signed_out',
    'Abgemeldet': 'logged_out',
    'Verbindung wird geprüft': 'checking',
    'Sitzung wird geprüft': 'checking_session',
    'Wiederanmeldung läuft': 'reauthenticating',
    'Sitzung abgelaufen': 'expired',
    'DSM nicht erreichbar': 'offline',
    'Kennwort abgelehnt': 'password_rejected',
}
# Origin text of a copied OCR model in inventories without the key ``copied``.
LEGACY_COPIED_MODEL = 'Aus System kopiert'
# Messages of earlier releases without a key: download progress, words of messages that point to the log,
# OCR result of a file with certificate encryption.
LEGACY_DOWNLOAD_PROGRESS = r'([0-9.]+) MB von ([0-9.]+) MB'
LEGACY_LOGGED_WORDS = ('Signatur', 'Setup', 'Download', 'Ghostscript –')
LEGACY_CERTIFICATE = 'Zertifikatsverschlüsselung'
# Message of a skipped OCR result without a reason key.
LEGACY_SEARCHABLE = 'Übersprungen: bereits durchsuchbar'
# Windows credentials of the first versions: name part and the kinds in the user name.
CREDENTIAL_PREFIX = 'synology-document-search-labor'
CREDENTIAL_DEVICE = '|geraet'
CREDENTIAL_SIGN_IN = '|passwort'
# Folders in the home folder until 0.35 and their folder in the data folder; one name had a typing error.
HOME_FOLDERS = (('SDS-Labor', 'Labor'), ('SDS-Abnahme', 'Abnahme'), ('SDS-Abahme', 'Abnahme'))


def new_name(table, value):
    """New name for an old one from a table ``{new: old}``; other values unchanged."""
    return next((new for new, old in table.items() if old == value), value)


def splash_line(line):
    """Line of the channel as version 0.47.0 understands it."""
    command, separator, rest = line.partition(' ')
    if command == 'step':
        rest = ' '.join(SPLASH_STEPS.get(word, word) for word in rest.split(' ', 1))
    return SPLASH_COMMANDS.get(command, command) + separator + rest


def splash_line_from_old(line):
    """Line of a channel of version 0.47.0 in the current names; current lines unchanged."""
    command, separator, rest = line.partition(' ')
    command = new_name(SPLASH_COMMANDS, command)
    if command == 'step':
        rest = ' '.join(new_name(SPLASH_STEPS, word) for word in rest.split(' ', 1))
    return command + separator + rest
