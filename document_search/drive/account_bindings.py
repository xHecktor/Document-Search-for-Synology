"""Read-only account evidence for the local Drive client and Windows SMB."""

from PySide6.QtCore import QObject
from contextlib import closing
from dataclasses import dataclass, field
from ipaddress import ip_address
import os
from pathlib import Path
import sqlite3

from ..errors import SearchError, UserCancelled
from .windows_shares import known_servers, nas_server, server_of


@dataclass(frozen=True)
class DriveTask:
    share_name: str
    remote_path: str
    sync_folder: str
    shared_with_me: bool
    session_type: int


class AccountBindingTexts(QObject):
    pass


@dataclass(frozen=True)
class Bindings:
    drive_user: str = ''
    smb_users: dict[str, str] = field(default_factory=dict)
    drive_tasks: tuple[DriveTask, ...] = ()
    known_servers: frozenset[str] = frozenset()

    def description(self):
        smb = ', '.join(f'{server}: {user}' for server, user in sorted(self.smb_users.items()))
        missing = AccountBindingTexts.tr("not detected")
        #: %1 and %2 are user names or "not detected".
        return (AccountBindingTexts.tr("Synology Drive: %1 · Network shares (SMB): %2")
                .replace('%2', smb or missing).replace('%1', self.drive_user or missing))


def _server(address):
    try:
        return str(ip_address(address))
    except ValueError:
        try:
            return nas_server(address).rstrip('.')
        except ValueError:
            return ''


def drive_database(path, aliases):
    if path is None:
        return '', (), set()
    try:
        with closing(sqlite3.connect(Path(path).absolute().as_uri() + '?mode=ro',
                                     uri=True, timeout=.2)) as database:
            connections = {}
            users = set()
            recognized = set()
            for identifier, name, ip, host, user, linked in database.execute(
                    'SELECT id, server_name, server_ip, host_name, username, linked FROM connection_table'):
                names = {_server(address) for address in (name, ip, host) if isinstance(address, str)} - {''}
                if not names.intersection(aliases) or linked not in (1, '1') or not isinstance(user, str) or not user.strip():
                    continue
                recognized.update(names)
                users.add(user.strip().casefold())
                connections[identifier] = user.strip()
            if len(users) != 1:
                return '', (), recognized
            tasks = tuple(DriveTask(share, remote, local, bool(shared), kind)
                          for identifier, share, remote, local, shared, kind in database.execute(
                              'SELECT conn_id, share_name, remote_path, sync_folder, is_shared_with_me, session_type '
                              'FROM session_table')
                          if identifier in connections and isinstance(local, str) and local)
            return next(iter(connections.values())), tasks, recognized
    except (OSError, ValueError, sqlite3.Error):
        return '', (), set()


def smb_evidence(remote_names, credentials, aliases, *, active_users=()):
    """Name an active SMB user, preferring Windows session data over saved credentials."""
    servers = {server_of(path).rstrip('.') for path in remote_names if isinstance(path, str)} & aliases

    def recognized(rows):
        users = {}
        for target, user in rows:
            if not isinstance(target, str) or not isinstance(user, str):
                continue
            key = target.casefold().removeprefix('domain:target=').rstrip('.')
            if key not in servers:
                continue
            qualifier, separator, short = user.rpartition('\\')
            if separator and qualifier.casefold() in aliases:
                user = short
            if user.strip():
                users.setdefault(key, {})[user.strip().casefold()] = user.strip()
        return users

    sessions = recognized(active_users)
    users = recognized(credentials) | sessions
    return {server: next(iter(accounts.values())) for server, accounts in users.items()
            if len(accounts) == 1}


def windows_smb_connections(cancelled):
    from ..powershell import json_result, run_powershell

    code, output, _ = run_powershell(
        '$ErrorActionPreference="Stop";'
        '$rows=@(Get-CimInstance Win32_NetworkConnection -Property '
        'RemoteName,UserName,ConnectionState | Where-Object {$_.ConnectionState -eq "Connected"} | '
        'Select-Object RemoteName,UserName); ConvertTo-Json -Compress -InputObject $rows',
        cancelled, timeout=6)
    if code or not output.strip():
        return ()
    data = json_result(output)
    return tuple(row for row in data if isinstance(row, dict)) if isinstance(data, list) else ()


def detect_bindings(config, cancelled):
    if cancelled.is_set():
        raise UserCancelled()
    if os.name != 'nt' or not config.dsm_url:
        return Bindings()
    from ..auth.credential_metadata import WindowsMetadataStore

    aliases = {value.rstrip('.') for value in known_servers(config.dsm_url, config.network_servers)}
    local = os.environ.get('LOCALAPPDATA')
    path = Path(local) / 'SynologyDrive' / 'data' / 'db' / 'sys.sqlite' if local else None
    drive, tasks, _ = drive_database(path, aliases)
    try:
        rows = windows_smb_connections(cancelled)
    except UserCancelled:
        raise
    except (SearchError, OSError, ValueError):
        rows = ()
    try:
        credentials = WindowsMetadataStore().domain_users()
    except UserCancelled:
        raise
    except (SearchError, OSError, ValueError):
        credentials = ()
    remotes = tuple(row.get('RemoteName') for row in rows)
    users = ((server_of(row['RemoteName']), row.get('UserName'))
             for row in rows if isinstance(row.get('RemoteName'), str))
    return Bindings(drive, smb_evidence(remotes, credentials, aliases, active_users=users),
                    tasks, frozenset(aliases))
