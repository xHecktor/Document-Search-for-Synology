"""Resolve NAS write destinations in the account that supplied each source."""

from pathlib import Path, PurePosixPath, PureWindowsPath

from ..errors import ConfigurationError, SearchError, UserCancelled
from ..pdf_audit.engine import network_path
from PySide6.QtCore import QObject


class AccountWritesTexts(QObject):
    pass



def relative_to(path, root):
    cls = PureWindowsPath if PureWindowsPath(str(root)).is_absolute() else Path
    path, root = cls(path), cls(root)
    if '..' in path.parts or not path.is_relative_to(root):
        return None
    return path.relative_to(root)


def target_folder(service, source, folder, share_path=''):
    """Convert a mapped folder to its File Station path; local folders need no NAS check."""
    mappings = [(mapping, local) for local, group in (
        (True, service.config.local_mappings), (False, service.config.smb_mappings)
    ) for mapping in group]
    matches = [(mapping, local, relative_to(folder, mapping.windows_root))
               for mapping, local in mappings]
    matches = [entry for entry in matches if entry[2] is not None]
    if matches:
        mapping, local, relative = max(matches, key=lambda row: len(PureWindowsPath(row[0].windows_root).parts))
        allowed = getattr(getattr(service, 'resolver', None), 'allow_mapping', None)
        if allowed is not None and not allowed(local, mapping):
            raise ConfigurationError(lambda: AccountWritesTexts.tr("The Windows access route is not confirmed for the result's account."))
        return str(PurePosixPath(mapping.share_prefix).joinpath(*relative.parts))
    parent = PureWindowsPath(source).parent if PureWindowsPath(source).is_absolute() else Path(source).parent
    if share_path and (relative := relative_to(folder, parent)) is not None:
        return str(PurePosixPath(share_path).parent.joinpath(*relative.parts))
    if network_path(folder):
        raise ConfigurationError(lambda: AccountWritesTexts.tr("The NAS destination folder is not clearly assigned to the result's account."))
    return None


def write_checker(runtime, default_account, *, accounts=()):
    """Capture account services before starting a worker; a removed account stays unavailable."""
    services = {}
    if runtime is not None:
        for account in {default_account, *accounts}:
            try:
                services[account] = runtime.service_for_account(account) if account else runtime.service
            except ConfigurationError:
                pass

    def check(source, folder, cancelled, origin=None):
        origin = origin or {}
        account = origin.get('account_id') or default_account
        service = services.get(account)
        if service is None:
            if account or network_path(folder):
                raise ConfigurationError(lambda: AccountWritesTexts.tr("The account for the OCR destination folder is not available."))
            return
        if nas_folder := target_folder(service, source, folder, origin.get('share_path', '')):
            try:
                service.require_write_folder(nas_folder, cancelled)
            except (ConfigurationError, UserCancelled):
                raise
            except SearchError as error:
                raise ConfigurationError(lambda: AccountWritesTexts.tr("Write permission in the NAS destination folder could not be checked with the result's account.")) from error
    return check
