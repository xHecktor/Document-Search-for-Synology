"""Account identities and the settings that follow a DSM account."""

from dataclasses import dataclass
import hashlib
import json
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

from ..api.transport import normalize_url
from ..drive.paths import PathMapping
from ..errors import ConfigurationError
from PySide6.QtCore import QObject


class AccountsErrorTexts(QObject):
    pass



def account_id(url, username):
    endpoint = urlsplit(normalize_url(url))
    host = endpoint.hostname
    if ':' in host:
        host = '[' + host + ']'
    if endpoint.port not in (None, 443):
        host += ':' + str(endpoint.port)
    user = unicodedata.normalize('NFC', username.strip())
    if not user:
        raise ConfigurationError(lambda: AccountsErrorTexts.tr("A NAS account needs a user name."))
    address = urlunsplit(('https', host, endpoint.path, '', ''))
    return hashlib.sha256(json.dumps([address, user], ensure_ascii=False).encode()).hexdigest()


def account_abbreviation(identifier):
    return f'K-{identifier[:10]}' if identifier else ''


NAS_FIELDS = ('dsm_url', 'drive_web_url', 'photos_web_url', 'file_station_web_url', 'ca_bundle',
              'timeout_seconds', 'drive_web_access', 'photos_web_access', 'file_station_web_access')
WEB_ACCESS = ('dsm', 'alias', 'port', 'domain')


def storage_id(value):
    if value and not re.fullmatch('[0-9a-f]{64}', value):
        raise ConfigurationError(lambda: AccountsErrorTexts.tr("Invalid storage ID for the NAS account."))
    return value


ACCOUNT_FIELDS = (
    'dsm_url', 'username', 'two_factor', 'keep_connection', 'logout_on_exit',
    'local_mappings', 'smb_mappings', 'download_directory', 'download_destination',
    'download_keep_days', 'download_cache_mb', 'storage_pin_strategy',
    'history_enabled', 'history_limit', 'history_days', 'photos_personal', 'photos_shared',
    'account_storage_id', 'account_disabled', 'network_servers', 'network_not_this_nas', *NAS_FIELDS[1:],
    'share_autoconnect',
)


@dataclass(frozen=True)
class Account:
    dsm_url: str
    username: str
    name: str
    color: str
    two_factor: bool
    keep_connection: bool
    logout_on_exit: bool
    local_mappings: tuple[PathMapping, ...]
    smb_mappings: tuple[PathMapping, ...]
    download_directory: str
    download_destination: str
    download_keep_days: int | None
    download_cache_mb: int
    storage_pin_strategy: str
    history_enabled: bool
    history_limit: int
    history_days: int
    drive_web_url: str
    photos_personal: bool = True
    photos_shared: bool = True
    account_storage_id: str = ''
    account_disabled: bool = False
    photos_web_url: str = ''
    file_station_web_url: str = ''
    ca_bundle: str = ''
    timeout_seconds: int = 8
    drive_web_access: str = 'dsm'
    photos_web_access: str = 'dsm'
    file_station_web_access: str = 'dsm'
    network_servers: tuple[str, ...] = ()
    network_not_this_nas: tuple[str, ...] = ()
    # Runde nach 0460g (5c): Windows-Verbindungen (Freigabe, Laufwerk), die beim Programmstart verbunden werden.
    share_autoconnect: tuple[tuple[str, str], ...] = ()

    @property
    def id(self):
        return self.account_storage_id or account_id(self.dsm_url, self.username)

    def settings(self):
        return {key: getattr(self, key) for key in ACCOUNT_FIELDS}

    @classmethod
    def from_config(cls, config, *, name='', color='', used=()):
        from ..ui.kit.tokens import ACCOUNT_COLOR_KEYS, next_account_color

        config.require_connection()
        if not isinstance(name, str) or len(name) > 512:
            raise ConfigurationError(lambda: AccountsErrorTexts.tr("The display name of the NAS account is invalid."))
        if not isinstance(color, str) or color and color not in ACCOUNT_COLOR_KEYS:
            raise ConfigurationError(lambda: AccountsErrorTexts.tr("The color of the NAS account is invalid."))
        values = {key: getattr(config, key) for key in ACCOUNT_FIELDS}
        values['account_storage_id'] = config.account_id
        return cls(name=name.strip() or config.username, color=color or next_account_color(used), **values)

    def to_settings(self):
        data = dict(self.settings(), name=self.name, color=self.color, download_cache_unit='MB')
        for key in ('local_mappings', 'smb_mappings'):
            data[key] = [dict(share_prefix=m.share_prefix, windows_root=m.windows_root) for m in data[key]]
        data['network_shares'] = {
            'servers': list(data.pop('network_servers')),
            'not_this_nas': list(data.pop('network_not_this_nas')),
        }
        data['share_autoconnect'] = [dict(remote=remote, local=local) for remote, local in data['share_autoconnect']]
        return data
