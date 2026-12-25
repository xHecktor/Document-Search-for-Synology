"""Non-secret application settings; passwords and session IDs are excluded."""

import json
import re
import os
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QObject

from ..errors import ConfigurationError
from ..drive.paths import PathMapping
from ..api.transport import normalize_url
from ..photos.map_tiles import DEFAULT_TILE_CONTACT, DEFAULT_TILE_URL, contact_address, tile_template
from .legacy_names import ACCOUNT_COLORS, TEST_RUN_SETTING, new_name
from .accounts import ACCOUNT_FIELDS, WEB_ACCESS, Account, account_id, storage_id
from ..errors import deferred


def _text(settings, key, default=""):
    value = settings.get(key, default)
    if not isinstance(value, str):
        #: %1: key
        raise ConfigurationError(deferred(lambda: ConfigTexts.tr("The setting %1 must contain text."), key))
    return value.strip()


def _number(settings, key, default, lower, upper):
    value = settings.get(key, default)
    try:
        if isinstance(value, bool) or isinstance(value, float):
            raise ValueError
        result = int(value)
    except (ValueError, TypeError):
        raise ConfigurationError(
            #: %1: key
            deferred(lambda: ConfigTexts.tr("The setting %1 must be a whole number."), key)
        ) from None
    if not lower <= result <= upper:
        raise ConfigurationError(
            #: %1: key, %2: lower, %3: upper
            deferred(lambda: ConfigTexts.tr("The setting %1 must be between %2 and %3."), key, lower, upper)
        )
    return result


def _load_step(settings):
    """Migration at the first start. ``preload_results`` off becomes 1,000, on becomes 0;
    ``cache_limit`` and ``drive_max_hits`` are not taken over."""
    from ..search.result_memory import MAX_LOAD_STEP

    if 'load_step' in settings:
        return _number(settings, 'load_step', 0, 0, MAX_LOAD_STEP)
    if 'preload_results' in settings:
        return 0 if _boolean(settings, 'preload_results', True) else 1000
    return 0


def _result_memory(settings):
    from ..search.result_memory import MAX_MEMORY_MB

    if settings.get('result_memory_mb') is None:
        return None
    return _number(settings, 'result_memory_mb', 0, 1, MAX_MEMORY_MB)


def _boolean(settings, key, default):
    value = settings.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    #: %1: key
    raise ConfigurationError(deferred(lambda: ConfigTexts.tr("The setting %1 must be true or false."), key))


def _mappings(settings, key):
    value = settings.get(key, [])
    if len(json.dumps(value)) > 12000:
        raise ConfigurationError(lambda: ConfigTexts.tr("The path mappings are too extensive."))
    try:
        values = json.loads(value or "[]") if isinstance(value, str) else value
    except (ValueError, TypeError):
        raise ConfigurationError(
            #: %1: key
            deferred(lambda: ConfigTexts.tr("The setting %1 contains no valid JSON."), key)
        ) from None
    if not isinstance(values, list) or len(values) > 100:
        raise ConfigurationError(
            lambda: ConfigTexts.tr("Path mappings must be a JSON list with at most 100 entries.")
        )
    result = []
    for value in values:
        if not isinstance(value, dict) or set(value) != {
            "share_prefix",
            "windows_root",
        }:
            raise ConfigurationError(
                lambda: ConfigTexts.tr("Every mapping needs share_prefix and windows_root.")
            )
        mapping = PathMapping(value["share_prefix"], value["windows_root"])
        if key == "local_mappings" and mapping.windows_root.startswith("\\\\"):
            raise ConfigurationError(
                lambda: ConfigTexts.tr("Local Drive folders need a local drive; UNC paths belong to SMB.")
            )
        result.append(mapping)
    return tuple(result)


def _network_servers(settings,key="servers"):
    section=settings.get('network_shares',{})
    values=section.get(key,[]) if isinstance(section,dict) else None
    if not isinstance(values,(list,tuple)) or len(values)>100 or any(not isinstance(v,str) or not v or len(v)>253 or any(c in v for c in '/\\:@ ') for v in values):
        raise ConfigurationError(lambda: ConfigTexts.tr("The confirmed NAS addresses are invalid."))
    return tuple(dict.fromkeys(v.casefold() for v in values))


def _share_autoconnect(settings):
    """``[{remote: '\\\\nas.example\\share', local: 'W:' | ''}]`` per account."""
    values = settings.get('share_autoconnect', [])
    if not isinstance(values, (list, tuple)) or len(values) > 200:
        raise ConfigurationError(lambda: ConfigTexts.tr("The connections for program start are invalid."))
    result = []
    for value in values:
        remote = value.get('remote') if isinstance(value, dict) else None
        local = value.get('local', '') if isinstance(value, dict) else None
        if (not isinstance(remote, str) or not remote.startswith('\\\\') or len(remote) > 1024
                or not isinstance(local, str) or local and not re.fullmatch('[A-Za-z]:', local)):
            raise ConfigurationError(lambda: ConfigTexts.tr("The connections for program start are invalid."))
        entry = (remote, local.upper())
        if entry not in result:
            result.append(entry)
    return tuple(result)


FILE_LIMIT_DEFAULTS = {
    'preview_local_mb': 50,
    'preview_smb_mb': 50,
    'preview_smb_external_mb': 2,
    'preview_online_mb': 20,
    'preview_online_external_mb': 2,
    'open_smb_mb': None,
    'open_smb_external_mb': 10,
    'open_download_confirm_mb': 100,
    'open_online_external_mb': 10,
}
FILE_LIMIT_PAIRS = (
    ('preview_smb_mb', 'open_smb_mb'),
    ('preview_smb_external_mb', 'open_smb_external_mb'),
    ('preview_online_mb', 'open_download_confirm_mb'),
    ('preview_online_external_mb', 'open_online_external_mb'),
)
DOWNLOAD_KEEP_DAYS = (1, 7, 30, 90, 365, None)
MEGABYTE = 1_000_000


def cap_file_limit(preview, opening):
    if opening is None:
        return preview
    return opening if preview is None else min(preview, opening)


def _file_limits(settings):
    limits = {
        key: None if settings.get(key, default) is None else _number(settings, key, default, 0, 100000)
        for key, default in FILE_LIMIT_DEFAULTS.items()
    }
    for preview, opening in FILE_LIMIT_PAIRS:
        limits[preview] = cap_file_limit(limits[preview], limits[opening])
    return limits


def _cache_rules(settings):
    days = settings.get('download_keep_days', 30)
    if days is not None and (type(days) is not int or days not in (0, *DOWNLOAD_KEEP_DAYS)):
        raise ConfigurationError(lambda: ConfigTexts.tr("Invalid retention for cached files."))
    maximum = _number(settings, 'download_cache_mb', 2048, 1, 17180)
    if 'download_cache_mb' in settings and settings.get('download_cache_unit') != 'MB':
        maximum = round(maximum * 1024**2 / MEGABYTE)
    return {'download_keep_days': 1 if days == 0 else days, 'download_cache_mb': maximum}


class ConfigTexts(QObject):
    pass


@dataclass(frozen=True)
class Config:
    dsm_url: str = ""
    username: str = ""
    two_factor: bool = True
    keep_connection: bool = True
    logout_on_exit: bool = False
    legacy_credentials_checked: bool = False
    dsm_idle_minutes: int = 0
    page_size: int = 20
    timeout_seconds: int = 8
    session_minutes: int = 15
    ca_bundle: str = ""
    local_mappings: tuple[PathMapping, ...] = ()
    smb_mappings: tuple[PathMapping, ...] = ()
    network_servers: tuple[str, ...] = ()
    network_not_this_nas: tuple[str, ...] = ()
    share_autoconnect: tuple[tuple[str, str], ...] = ()
    smb_fallback: bool = True  # Compatibility only; each mapping defines its access.
    storage_pin_strategy: str = "unverified"
    default_mode: str = "all"
    directories_first: bool = False
    # Results per load step (0 = all) and memory for results in MB
    # (None = default derived from the RAM, follows "Determine again" of the text recognition).
    load_step: int = 0
    result_memory_mb: int | None = None
    diagnostic_logging: bool = True
    ui_language: str = "auto"
    test_run_enabled: bool = False
    preview_render_diagnostics: bool = False
    preview_whole_page: bool = False
    nas_check_requests: int = 300
    nas_check_seconds: int = 900
    office_executable: str = ""

    history_enabled: bool = True
    history_limit: int = 200
    history_days: int = 180
    spelling_enabled: bool = True
    # Also search spellings in the filename (on by default).
    name_spellings: bool = True
    # Also search split words and umlauts in the content (on by default).
    content_spellings: bool = True
    expand_default: bool = False
    # Hidden settings: they bring back the hidden button "Similar terms"
    # (otherwise always on) and the choice of the search mode.
    related_button_visible: bool = False
    mode_selector_visible: bool = False
    remember_related_choices: bool = False
    suggest_few: bool = True
    synonym_groups: tuple = ()
    disabled_synonym_groups: tuple = ()
    preview_default: str = "auto"
    default_zoom: str = "auto"
    result_view: str = "snippets"
    info_visible: bool = True
    preview_information: str = "beside"
    ocr_executable: str = ""
    tesseract_executable: str = ""
    ghostscript_executable: str = ""
    ocr_tessdata: str = ""
    # Languages of the documents; empty: not set (``search/document_languages.py``).
    document_languages: tuple = ()
    disabled_thesauri: tuple = ()
    disabled_translations: tuple = ()
    ocr_engine: str = 'auto'
    ocr_fallback: bool = False
    ocr_default_mode: str = 'auto'
    ocr_rotate_pages: bool = True
    ocr_deskew: bool = False
    ocr_pdfa: bool = False
    abbyy_task_name: str = ''
    abbyy_page_reserve: int = 4500
    paddle_runtime: str = ''
    abbyy_executable: str = ''
    abbyy_hotfolder_executable: str = ''
    abbyy_hotfolder_input: str = ''
    abbyy_hotfolder_output: str = ''
    ocr_languages: str = "deu+eng"
    external_ocr_directory: str = ""
    external_ocr_structure: str = "preserve"
    external_ocr_result_directory: str = ""
    external_ocr_patterns: str = "{name}_OCR;{name}-OCR;{name} OCR;{name} (2)"
    ocr_placement: str = 'adjacent'
    ocr_name_suffix: str = '_OCR'
    ocr_subfolder: str = 'OCR'
    ocr_destination_directory: str = ''
    ocr_preserve_structure: bool = True
    external_ocr_recursive: bool = True
    pdf_audit_cache_limit: int = 25000
    ocr_max_mb: int = 256
    ocr_timeout_seconds: int = 3600
    ocr_parallel: int = 0
    include_drive_shared: bool = True
    preview_local_mb: int | None = FILE_LIMIT_DEFAULTS['preview_local_mb']
    preview_smb_mb: int | None = FILE_LIMIT_DEFAULTS['preview_smb_mb']
    preview_smb_external_mb: int | None = FILE_LIMIT_DEFAULTS['preview_smb_external_mb']
    preview_online_mb: int | None = FILE_LIMIT_DEFAULTS['preview_online_mb']
    preview_online_external_mb: int | None = FILE_LIMIT_DEFAULTS['preview_online_external_mb']
    open_smb_mb: int | None = FILE_LIMIT_DEFAULTS['open_smb_mb']
    open_smb_external_mb: int | None = FILE_LIMIT_DEFAULTS['open_smb_external_mb']
    open_download_confirm_mb: int | None = FILE_LIMIT_DEFAULTS['open_download_confirm_mb']
    open_online_external_mb: int | None = FILE_LIMIT_DEFAULTS['open_online_external_mb']
    drive_web_url: str = ""
    dsm_browser: str = "windows"
    browser_default_account_id: str = ""
    doubleclick_browser: bool = False
    doubleclick_action: str = 'open'
    download_keep_days: int | None = 30
    download_cache_mb: int = 2048
    download_directory: str = ''
    download_destination: str = 'windows'
    check_updates_on_start: bool = True

    photos_personal: bool = True
    photos_shared: bool = True
    photos_pair_raw: bool = True
    photos_filename_date: bool = True
    photos_map_provider: str = 'osm'
    photos_tile_url: str = DEFAULT_TILE_URL
    photos_tile_contact: str = DEFAULT_TILE_CONTACT
    photos_infer_place: bool = True
    photos_infer_share: int = 75
    photos_infer_days: int = 0
    photos_show_tags: bool = True
    photos_show_people: bool = True
    photos_show_places: bool = True
    photos_show_concepts: bool = True
    photos_show_albums: bool = True

    accounts: tuple[Account, ...] = ()
    main_account_id: str = ""
    active_account_id: str = ""
    account_storage_id: str = ""
    account_disabled: bool = False
    photos_web_url: str = ""
    file_station_web_url: str = ""
    drive_web_access: str = 'dsm'
    photos_web_access: str = 'dsm'
    file_station_web_access: str = 'dsm'

    @property
    def account_id(self):
        return (self.account_storage_id or account_id(self.dsm_url, self.username)) if self.dsm_url and self.username else ""

    def for_account(self, identifier):
        accounts, main = self._account_settings()
        account = next((item for item in accounts if item.id == identifier), None)
        if account is None:
            raise ConfigurationError(lambda: ConfigTexts.tr("The NAS account is not set up."))
        settings = account.settings()
        settings.update(keep_connection=self.keep_connection, logout_on_exit=self.logout_on_exit)
        return replace(self, accounts=accounts, main_account_id=main,
                       active_account_id=identifier, **settings)

    def with_nas_network_shares(self, address, servers, rejected):
        changes = dict(network_servers=tuple(servers), network_not_this_nas=tuple(rejected))
        accounts, _ = self._account_settings()
        accounts = tuple(replace(item, **changes) if item.dsm_url == address else item for item in accounts)
        return replace(self, accounts=accounts, **(changes if self.dsm_url == address else {}))

    def with_share_autoconnect(self, identifier, entries):
        """Replace the connections an account connects when the app starts."""
        entries = tuple(dict.fromkeys((str(remote), str(local).upper()) for remote, local in entries))
        accounts, _ = self._account_settings()
        accounts = tuple(replace(item, share_autoconnect=entries) if item.id == identifier else item for item in accounts)
        own = dict(share_autoconnect=entries) if identifier == self.account_id or not self.accounts else {}
        return replace(self, accounts=accounts, **own)

    def with_account_settings(self):
        accounts, main = self._account_settings()
        profile_owner = self.browser_default_account_id
        if profile_owner != "none" and profile_owner not in {item.id for item in accounts}:
            profile_owner = main
        return replace(self, accounts=accounts, main_account_id=main, active_account_id=self.account_id,
                       browser_default_account_id=profile_owner)

    def _account_settings(self):
        if not self.account_id:
            return self.accounts, self.main_account_id
        active = self.active_account_id or self.main_account_id or self.account_id
        previous = next((item for item in self.accounts if item.id == active), None)
        current = Account.from_config(
            self, name=previous.name if previous else '', color=previous.color if previous else '',
            used=(item.color for item in self.accounts),
        )
        if any((item.id == current.id or (item.dsm_url, item.username) == (current.dsm_url, current.username))
               and item.id != active for item in self.accounts):
            raise ConfigurationError(lambda: ConfigTexts.tr("This NAS account is already set up."))
        accounts = tuple(current if item.id == active else item for item in self.accounts)
        if previous is None:
            accounts += (current,)
        main = self.main_account_id
        return accounts, current.id if not main or active == main else main

    @classmethod
    def from_settings(cls, settings):
        settings = {} if settings is None else settings
        if not isinstance(settings, dict):
            raise ConfigurationError(lambda: ConfigTexts.tr("The application settings are invalid."))
        rows = settings.get('accounts', [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ConfigurationError(lambda: ConfigTexts.tr("The NAS accounts must be saved as a list."))
        accounts = []
        for row in rows:
            accounts.append(Account.from_config(cls._from_flat(row), name=row.get('name', ''),
                                                color=new_name(ACCOUNT_COLORS, row.get('color', '')),
                                                used=(item.color for item in accounts)))
        identifiers = {item.id for item in accounts}
        if len(identifiers) != len(accounts):
            raise ConfigurationError(lambda: ConfigTexts.tr("A NAS account is set up more than once."))
        main = _text(settings, 'main_account_id')
        active = _text(settings, 'active_account_id', main)
        if accounts and (main not in identifiers or active not in identifiers) or not accounts and (main or active):
            raise ConfigurationError(lambda: ConfigTexts.tr("The main account or the active NAS account is missing."))
        selected = next((item for item in accounts if item.id == active), None)
        if selected:
            settings = dict(selected.to_settings(), **settings)
        config = replace(cls._from_flat(settings), accounts=tuple(accounts),
                         main_account_id=main, active_account_id=active)
        if selected and not all('network_shares' in row for row in rows):
            # Legacy settings only stored the active NAS's confirmed aliases.
            config = config.with_nas_network_shares(selected.dsm_url, config.network_servers, config.network_not_this_nas)
        return config.with_account_settings() if accounts else config

    @classmethod
    def _from_flat(cls, settings):
        if settings is None:
            settings = {}
        if not isinstance(settings, dict):
            raise ConfigurationError(lambda: ConfigTexts.tr("The application settings are invalid."))
        _number(settings, "schema_version", 1, 1, 2)
        url = _text(settings, "dsm_url")
        username = _text(settings, "username")
        mode = _text(settings, "default_mode", "all")
        if mode not in {"all", "name", "content"}:
            raise ConfigurationError(lambda: ConfigTexts.tr("The default search mode is invalid."))
        if len(username) > 512:
            raise ConfigurationError(lambda: ConfigTexts.tr("The DSM user name is too long."))
        from ..search.expansion import validate_groups,validate_disabled

        groups = validate_groups(settings.get("synonym_groups", ()))
        from ..storage_status import PIN_STRATEGIES
        choices = {
            'dsm_browser': {'windows', 'chrome', 'edge', 'firefox'},
            'ocr_placement': {'replace','adjacent','subfolder','folder'},
            'external_ocr_structure': {'preserve','flat'},
            'ocr_engine': {'auto','paddleocr','tesseract','abbyy'},
            'ocr_default_mode': {'auto','missing','mixed','redo'},
            "storage_pin_strategy": PIN_STRATEGIES,
            "preview_default": {"auto", "right", "bottom"},
            "preview_information": {"beside", "tabs", "auto"},
            "default_zoom": {"auto", "page", "width", "custom", "actual"},
            "result_view": {"compact", "snippets", "tiles_medium", "tiles_large", "map"},
        }
        for key, allowed in choices.items():
            if settings.get(key, getattr(cls, key)) not in allowed:
                raise ConfigurationError(lambda: ConfigTexts.tr("Invalid display setting."))
        directory = _text(settings,'download_directory')
        from pathlib import PureWindowsPath
        if directory and not (Path(directory).is_absolute() or PureWindowsPath(directory).is_absolute()):
            raise ConfigurationError(lambda: ConfigTexts.tr("The download folder must be an absolute path."))
        action = settings.get('doubleclick_action', 'browser' if _boolean(settings, 'doubleclick_browser', False) else 'open')
        if action not in {'open','browser','download','preview','local_browser'}:
            raise ConfigurationError(lambda: ConfigTexts.tr("Invalid double-click action."))
        destination = settings.get('download_destination', 'folder' if directory else 'windows')
        if destination not in {'windows', 'folder', 'ask'}:
            raise ConfigurationError(lambda: ConfigTexts.tr("Invalid download destination."))
        if destination == 'folder' and not directory:
            raise ConfigurationError(lambda: ConfigTexts.tr("First choose a fixed download folder."))
        external_directory=_text(settings,'external_ocr_directory')
        if external_directory and not (Path(external_directory).is_absolute() or PureWindowsPath(external_directory).is_absolute()):
            raise ConfigurationError(lambda: ConfigTexts.tr("The exchange folder must be an absolute path."))
        import re

        languages = _text(settings, "ocr_languages", "deu+eng")
        if not re.fullmatch(r"[A-Za-z_]{2,20}(?:\+[A-Za-z_]{2,20}){0,5}", languages):
            raise ConfigurationError(
                lambda: ConfigTexts.tr("Give OCR languages as language codes, for example deu+eng.")
            )
        disabled_thesauri = settings.get('disabled_thesauri', ())
        if not isinstance(disabled_thesauri, (list, tuple)) or any(
            not isinstance(code, str) or not re.fullmatch(r'[a-z]{2,3}(?:-[a-z0-9]+)*', code)
            for code in disabled_thesauri
        ):
            raise ConfigurationError(lambda: ConfigTexts.tr("Invalid language selection for LibreOffice thesauri."))
        disabled_translations = settings.get('disabled_translations', ())
        if not isinstance(disabled_translations, (tuple, list)) or any(
            not isinstance(code, str) or not re.fullmatch('[a-z]{2,3}', code) or code == 'de'
            for code in disabled_translations
        ):
            raise ConfigurationError(lambda: ConfigTexts.tr("Invalid selection of WikDict language pairs."))
        from ..search.document_languages import is_code
        document_languages = settings.get('document_languages', ())
        if not isinstance(document_languages, (list, tuple)) or not all(map(is_code, document_languages)):
            raise ConfigurationError(lambda: ConfigTexts.tr("Invalid selection of the languages of your documents."))
        def web_access(service):
            key = service + '_web_access'
            url_key = service + '_web_url'
            value = _text(settings, key, 'alias' if _text(settings, url_key) else 'dsm')
            if value not in WEB_ACCESS:
                raise ConfigurationError(lambda: ConfigTexts.tr("Invalid access route for the NAS application."))
            return value

        return cls(
            photos_show_tags=_boolean(settings, 'photos_show_tags', True),
            photos_show_people=_boolean(settings, 'photos_show_people', True),
            photos_show_places=_boolean(settings, 'photos_show_places', True),
            photos_show_concepts=_boolean(settings, 'photos_show_concepts', True),
            photos_show_albums=_boolean(settings, 'photos_show_albums', True),
            photos_personal=_boolean(settings, 'photos_personal', True),
            photos_shared=_boolean(settings, 'photos_shared', True),
            photos_pair_raw=_boolean(settings, 'photos_pair_raw', True),
            photos_filename_date=_boolean(settings, 'photos_filename_date', True),
            photos_infer_place=_boolean(settings, 'photos_infer_place', True),
            photos_infer_share=_number(settings, 'photos_infer_share', 75, 50, 100),
            photos_infer_days=_number(settings, 'photos_infer_days', 0, 0, 31),
            photos_tile_url=tile_template(_text(settings, 'photos_tile_url', DEFAULT_TILE_URL)),
            photos_tile_contact=contact_address(_text(settings, 'photos_tile_contact', DEFAULT_TILE_CONTACT)),
            photos_map_provider='google' if settings.get('photos_map_provider') == 'google' else 'osm',
            include_drive_shared=_boolean(settings, "include_drive_shared", True),
            **_file_limits(settings),
            **_cache_rules(settings),
            drive_web_url=normalize_url(_text(settings, "drive_web_url")) if _text(settings, "drive_web_url") else "",
            dsm_browser=_text(settings, 'dsm_browser', 'windows'),
            account_storage_id=storage_id(_text(settings, 'account_storage_id')),
            account_disabled=_boolean(settings, 'account_disabled', False),
            photos_web_url=normalize_url(_text(settings, 'photos_web_url')) if _text(settings, 'photos_web_url') else '',
            file_station_web_url=normalize_url(_text(settings, 'file_station_web_url')) if _text(settings, 'file_station_web_url') else '',
            drive_web_access=web_access('drive'),
            photos_web_access=web_access('photos'),
            file_station_web_access=web_access('file_station'),
            browser_default_account_id=_text(settings, 'browser_default_account_id'),
            doubleclick_browser=False,  # Legacy value is migrated to doubleclick_action above.
            doubleclick_action=action,
            download_directory=_text(settings, 'download_directory'),
            download_destination=destination,
            check_updates_on_start=_boolean(settings, 'check_updates_on_start', True),
            history_enabled=_boolean(settings, "history_enabled", True),
            history_limit=_number(settings,"history_limit",200,1,2000),
            history_days=_number(settings,"history_days",180,1,3650),
            spelling_enabled=_boolean(settings, "spelling_enabled", True),
            name_spellings=_boolean(settings, "name_spellings", True),
            content_spellings=_boolean(settings, "content_spellings", True),
            expand_default=_boolean(settings, "expand_default", False),
            related_button_visible=_boolean(settings, "related_button_visible", False),
            mode_selector_visible=_boolean(settings, "mode_selector_visible", False),
            remember_related_choices=_boolean(settings, "remember_related_choices", False),
            suggest_few=_boolean(settings, "suggest_few", True),
            synonym_groups=groups,
            disabled_synonym_groups=validate_disabled(settings.get("disabled_synonym_groups",())),
            document_languages=tuple(dict.fromkeys(document_languages)),
            disabled_thesauri=tuple(dict.fromkeys(disabled_thesauri)),
            disabled_translations=tuple(dict.fromkeys(disabled_translations)),
            preview_default=_text(settings, "preview_default", "auto"),
            default_zoom=_text(settings, "default_zoom", "auto"),
            result_view=_text(settings, "result_view", "snippets"),
            info_visible=_boolean(settings, "info_visible", True),
            preview_information=_text(settings, "preview_information", "beside"),
            ocr_executable=_text(settings, "ocr_executable"),
            tesseract_executable=_text(settings, "tesseract_executable"),
            ocr_tessdata=_text(settings, "ocr_tessdata"),
            ocr_engine='auto' if _text(settings,'ocr_engine','auto')=='abbyy' else _text(settings,'ocr_engine','auto'),
            ocr_fallback=_boolean(settings,'ocr_fallback',False),
            ocr_default_mode='redo' if _text(settings,'ocr_default_mode','auto')=='redo' else 'auto',
            ocr_rotate_pages=_boolean(settings,'ocr_rotate_pages',True),
            ocr_deskew=_boolean(settings,'ocr_deskew',False),
            ocr_pdfa=_boolean(settings,'ocr_pdfa',False),
            abbyy_task_name=_text(settings,'abbyy_task_name'),
            abbyy_page_reserve=_number(settings,'abbyy_page_reserve',4500,1,5000),
            paddle_runtime=_text(settings,'paddle_runtime'),
            abbyy_executable=_text(settings,'abbyy_executable'),
            abbyy_hotfolder_executable=_text(settings,'abbyy_hotfolder_executable'),
            abbyy_hotfolder_input=_text(settings,'abbyy_hotfolder_input'),
            abbyy_hotfolder_output=_text(settings,'abbyy_hotfolder_output'),
            ocr_languages=languages,
            external_ocr_directory=external_directory,
            external_ocr_structure=_text(settings,'external_ocr_structure','preserve'),
            external_ocr_result_directory=_text(settings,'external_ocr_result_directory'),
            external_ocr_patterns=_text(settings,'external_ocr_patterns',cls.external_ocr_patterns),
            ocr_placement=_text(settings,'ocr_placement','adjacent'),
            ocr_name_suffix=_text(settings,'ocr_name_suffix','_OCR'),
            ocr_subfolder=_text(settings,'ocr_subfolder','OCR'),
            ocr_destination_directory=_text(settings,'ocr_destination_directory'),
            ocr_preserve_structure=_boolean(settings,'ocr_preserve_structure',True),
            external_ocr_recursive=_boolean(settings,'external_ocr_recursive',True),
            pdf_audit_cache_limit=_number(settings,'pdf_audit_cache_limit',25000,100,100000),
            ocr_max_mb=_number(settings, "ocr_max_mb", 256, 1, 1024),
            ocr_timeout_seconds=_number(settings, "ocr_timeout_seconds", 3600, 30, 3600),
            ocr_parallel=_number(settings, 'ocr_parallel', 0, 0, 256),
            dsm_url=normalize_url(url) if url else "",
            username=username,
            two_factor=_boolean(settings, "two_factor", True),
            keep_connection=_boolean(settings, "keep_connection", True),
            logout_on_exit=_boolean(settings, 'logout_on_exit', False),
            legacy_credentials_checked=_boolean(settings,'legacy_credentials_checked',False),
            dsm_idle_minutes=_number(settings, "dsm_idle_minutes", 0, 0, 240),
            page_size=_number(settings, "page_size", 20, 1, 100),
            timeout_seconds=_number(settings, "timeout_seconds", 8, 1, 30),
            session_minutes=_number(settings, "session_minutes", 15, 1, 60),
            ca_bundle=_text(settings, "ca_bundle"),
            network_servers=_network_servers(settings),
            network_not_this_nas=_network_servers(settings,"not_this_nas"),
            share_autoconnect=_share_autoconnect(settings),
            local_mappings=_mappings(settings, "local_mappings"),
            smb_mappings=_mappings(settings, "smb_mappings"),
            smb_fallback=True,
            storage_pin_strategy=_text(settings, "storage_pin_strategy", "unverified"),
            default_mode=mode,
            directories_first=_boolean(settings, "directories_first", False),
            load_step=_load_step(settings),
            result_memory_mb=_result_memory(settings),
            diagnostic_logging=_boolean(settings, "diagnostic_logging", True),
            ui_language=_text(settings, "ui_language", "auto"),
            test_run_enabled=_boolean(settings, "test_run_enabled", _boolean(settings, TEST_RUN_SETTING, False)),
            preview_render_diagnostics=False,
            preview_whole_page=False,
            nas_check_requests=_number(settings,'nas_check_requests',300,20,1000),
            nas_check_seconds=_number(settings,'nas_check_seconds',900,60,1800),
            office_executable=_text(settings, "office_executable"),
            ghostscript_executable=_text(settings, 'ghostscript_executable'),
        )

    def require_connection(self):
        if not self.dsm_url or not self.username:
            raise ConfigurationError(
                lambda: ConfigTexts.tr("Enter the DSM address and user name in the settings first.")
            )

    def to_settings(self):
        values = {
            key: getattr(self, key)
            for key in (
                "dsm_url", 'photos_personal', 'photos_shared', 'photos_pair_raw',
                'photos_filename_date', 'photos_map_provider', 'photos_tile_url', 'photos_tile_contact', 'photos_infer_place', 'photos_infer_share', 'photos_infer_days',
                'photos_show_tags', 'photos_show_people', 'photos_show_places', 'photos_show_concepts', 'photos_show_albums',
                "include_drive_shared", *FILE_LIMIT_DEFAULTS, "drive_web_url", "doubleclick_browser",
                'doubleclick_action', 'download_keep_days', 'download_cache_mb', 'download_directory',
                'download_destination', 'check_updates_on_start', 'dsm_browser', 'browser_default_account_id',
                'account_storage_id', 'account_disabled', 'photos_web_url', 'file_station_web_url',
                'drive_web_access', 'photos_web_access', 'file_station_web_access',
                "username",
                "two_factor",
                "keep_connection",
                "logout_on_exit", "legacy_credentials_checked",
                "dsm_idle_minutes",
                "page_size",
                "timeout_seconds",
                "session_minutes",
                "ca_bundle",
                "storage_pin_strategy",
                "default_mode",
                "directories_first",
                "load_step",
                "result_memory_mb",
                "diagnostic_logging",
                "ui_language",
                "test_run_enabled",
                "nas_check_requests", "nas_check_seconds",
                "office_executable",
                "ghostscript_executable",
                "history_enabled", "history_limit", "history_days",
                "spelling_enabled", "name_spellings", "content_spellings",
                "expand_default", "remember_related_choices",
                "related_button_visible", "mode_selector_visible",
                "suggest_few",
                "synonym_groups", "disabled_synonym_groups", "disabled_thesauri", "disabled_translations",
                "preview_default",
                "default_zoom",
                "result_view",
                "info_visible", "preview_information",
                "ocr_executable",
                "tesseract_executable",
                "ocr_tessdata",
                'ocr_rotate_pages','ocr_deskew','ocr_pdfa','abbyy_task_name','abbyy_page_reserve','ocr_engine','ocr_fallback','ocr_default_mode','paddle_runtime','abbyy_executable',
                'abbyy_hotfolder_executable','abbyy_hotfolder_input','abbyy_hotfolder_output',
                "ocr_languages",
                'ocr_placement','ocr_name_suffix','ocr_subfolder','ocr_destination_directory','ocr_preserve_structure','external_ocr_recursive',
                "external_ocr_directory", "external_ocr_structure", "external_ocr_result_directory", "external_ocr_patterns", "pdf_audit_cache_limit",
                "ocr_max_mb",
                "ocr_timeout_seconds", 'ocr_parallel',
            )
        }
        values["network_shares"] = {"servers":list(self.network_servers),"not_this_nas":list(self.network_not_this_nas)}
        values["share_autoconnect"] = [{"remote": remote, "local": local} for remote, local in self.share_autoconnect]
        if self.document_languages:  # not set: the settings file stays without this key
            values['document_languages'] = self.document_languages
        values["schema_version"] = 2
        values["download_cache_unit"] = "MB"
        for key in ("local_mappings", "smb_mappings"):
            values[key] = [
                {"share_prefix": m.share_prefix, "windows_root": m.windows_root}
                for m in getattr(self, key)
            ]
        if self.accounts:
            accounts, main = self._account_settings()
            values["accounts"] = [account.to_settings() for account in accounts]
            values["main_account_id"] = main
            values["active_account_id"] = self.account_id
            values["account_storage_id"] = self.account_id
        return values


class SettingsStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def account_data(self, config):
        return self.path.parent / 'accounts' / config.account_id if config.account_id else self.path.parent

    def migrate_account_data(self, config):
        if not config.main_account_id:
            return
        from ..data_migration import local_path
        from ..download_lock import entry_lock

        parent = local_path(self.path.parent)
        target = local_path(self.account_data(config.for_account(config.main_account_id)))
        with entry_lock(parent, 'account-data-v1'):
            target.mkdir(parents=True, exist_ok=True)
            for name in ('search-history.json', 'saved-searches.json'):
                source = local_path(parent / name)
                destination = local_path(target / name)
                if source.exists() and not destination.exists():
                    source.rename(destination)

    def load(self) -> Config:
        if not self.path.exists():
            from ..search.document_languages import first_start_languages

            return Config(document_languages=first_start_languages())
        try:
            raw = self.path.read_bytes()
            values = json.loads(raw.decode("utf-8-sig"))
            config = Config.from_settings(values).with_account_settings()
            primary = next((account for account in config.accounts if account.id == config.main_account_id), None)
            enabled = next((account for account in config.accounts if not account.account_disabled), None)
            target = primary if primary is not None and not primary.account_disabled else enabled or primary
            if target is not None and config.active_account_id != target.id:
                config = config.for_account(target.id)
            if int(values.get("schema_version", 1)) < 2:
                try:
                    with self.path.with_name(self.path.name + ".v040.bak").open(
                        "xb"
                    ) as output:
                        output.write(raw)
                except FileExistsError:
                    pass
            if os.name=='nt' and any(not mapping.windows_root.startswith('\\\\') for mapping in config.smb_mappings):
                from ..drive.windows_shares import WindowsShares
                from ..drive.share_migration import migrate_mappings
                converted,warnings=migrate_mappings(config,WindowsShares())
                if converted!=config:
                    backup=self.path.with_name(self.path.name+'.v03910.bak')
                    try:
                        with backup.open('xb') as output:output.write(raw)
                    except FileExistsError:pass
                    self.save(converted);config=converted
            if 'accounts' not in values and config.main_account_id:
                self.migrate_account_data(config)
                self.save(config)
            return config
        except (ValueError, OSError):
            raise ConfigurationError(
                lambda: ConfigTexts.tr("The local settings file cannot be read.")
            ) from None

    def save(self, config: Config):
        config = config.with_account_settings()
        if config.main_account_id and config.active_account_id not in ('', config.main_account_id):
            config = config.for_account(config.main_account_id)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(
            prefix="settings-", suffix=".tmp", dir=self.path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump(config.to_settings(), output, ensure_ascii=False, indent=2)
                output.write("\n")
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)
