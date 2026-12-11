"""Shared per-device connection settings for existing NAS accounts."""
from dataclasses import replace

from .accounts import NAS_FIELDS
from ..api.transport import normalize_url
from ..errors import ConfigurationError


def groups(config):
    devices = {}
    for account in config.with_account_settings().accounts:
        address = normalize_url(account.dsm_url)
        devices.setdefault(address, []).append(account)
    return devices


def apply_device_settings(config, changes):
    accounts = config.with_account_settings().accounts
    active = config.account_id
    records = []
    for account in accounts:
        account = replace(account, keep_connection=config.keep_connection, logout_on_exit=config.logout_on_exit)
        values = changes.get(normalize_url(account.dsm_url))
        if values is None:
            records.append(account)
        else:
            records.append(replace(account, account_storage_id=account.id,
                                   **{key: values[key] for key in NAS_FIELDS}))
    addresses = {(account.dsm_url, account.username) for account in records}
    if len(addresses) != len(records):
        raise ConfigurationError('An derselben NAS existiert bereits ein Konto mit diesem Benutzernamen.')
    current = next((account for account in records if account.id == active), None)
    if current is None:
        return config
    return replace(config, accounts=tuple(records), **current.settings())
