""""Connect when the app starts".

After a restart Windows shows saved connections with a red X ("not connected").
When the app starts, it connects in the background all connections that are not
connected and are either checked for an account or used as a storage location –
only with the credentials saved in Windows, without a prompt. If the password is missing
(``MissingPassword``), the connection is skipped silently. The module remembers failed
attempts (start or the button "Connect") with time and reason; only then do the windows
show "not reachable", the yellow message and "Change address …".
"""
import threading
import time
from datetime import datetime

from PySide6.QtCore import QObject

from ..errors import SearchError, UserCancelled
from ..formatting import time_text
from .windows_shares import MissingPassword, share_root, text_of


class ShareAutoconnectTexts(QObject):
    pass


_lock = threading.Lock()
_failures = {}
_last_run = None

# Short reasons for the status line ("… failed: network path not found"),
# translated when the window shows them.
REASONS = {
    5: lambda: ShareAutoconnectTexts.tr("access denied"),
    53: lambda: ShareAutoconnectTexts.tr("network path not found"),
    64: lambda: ShareAutoconnectTexts.tr("network name no longer available"),
    67: lambda: ShareAutoconnectTexts.tr("share not found"),
    86: lambda: ShareAutoconnectTexts.tr("wrong password"),
    1203: lambda: ShareAutoconnectTexts.tr("network path not found"),
    1219: lambda: ShareAutoconnectTexts.tr("another account signed in"),
    1222: lambda: ShareAutoconnectTexts.tr("no network"),
    1326: lambda: ShareAutoconnectTexts.tr("sign-in rejected"),
    1311: lambda: ShareAutoconnectTexts.tr("no logon server"),
}
# Key of the reason "no password saved" in a remembered failure.
MISSING_LOGIN = 'kein_kennwort'
# Value of ``verbindung`` in the share_autoconnect events for a connection without a drive letter;
# versions up to 0.46.5 wrote the German display text.
NO_DRIVE = 'no_drive'
_OLD_NO_DRIVE = 'ohne Laufwerk'


def connection_label(value):
    """Display text of an event's ``verbindung``: the drive letter, or "without drive letter"."""
    if value in (NO_DRIVE, _OLD_NO_DRIVE):
        return ShareAutoconnectTexts.tr("without drive letter")
    return str(value or '')


def key_of(remote, local=''):
    """Key of a Windows connection: share (UNC) and drive, ignoring case."""
    return (str(remote or '').rstrip('\\').casefold(), str(local or '').upper())


def reason_of(error):
    """Key of the reason: ``MISSING_LOGIN``, the Windows error code, or the error's message (translated when shown)."""
    code = getattr(error, 'code', None)
    if isinstance(error, MissingPassword):
        return MISSING_LOGIN
    if isinstance(code, int):
        return code
    return error.args[0] if len(error.args) == 1 else str(error)


def reason_text(reason):
    """Displayed reason of a remembered failure; call it in the GUI thread."""
    if reason == MISSING_LOGIN:
        return ShareAutoconnectTexts.tr("no password saved")
    if isinstance(reason, int):
        if reason in REASONS:
            return REASONS[reason]()
        #: %1 Windows error code.
        return ShareAutoconnectTexts.tr("error %1").replace('%1', str(reason))
    return text_of(reason) or ShareAutoconnectTexts.tr("unknown error")


# Only these errors are shown as "not reachable"; sign-in errors
# (CREDENTIAL_CODES, MissingPassword) are shown as "not connected · sign-in needed".
REACHABILITY_CODES = frozenset({53, 64, 67, 1203, 1222, 1311})


def kind_of(error):
    """Kind of a connection error: ``erreichbarkeit``, ``anmeldung`` or ``anderer``."""
    from .windows_shares import CREDENTIAL_CODES
    code = getattr(error, 'code', None)
    if isinstance(error, MissingPassword) or code in CREDENTIAL_CODES:
        return 'anmeldung'
    return 'erreichbarkeit' if code in REACHABILITY_CODES else 'anderer'


def record_failure(remote, local, error, *, source, now=None):
    """Remember a failed connection (source ``start`` or ``knopf``) with the kind of the error."""
    moment = now or datetime.now()
    value = dict(zeit=moment, grund=reason_of(error), code=getattr(error, 'code', None),
                 quelle=source, art=kind_of(error))
    with _lock:
        _failures[key_of(remote, local)] = value
    return value


def clear_failure(remote, local=''):
    with _lock:
        _failures.pop(key_of(remote, local), None)


def failure_for(remote, local=''):
    """Last failed attempt for this connection or ``None``."""
    with _lock:
        value = _failures.get(key_of(remote, local))
        return dict(value) if value else None


def unreachable(remote, local=''):
    """Failed because the share was not reachable (only then the yellow message and "Change address …")."""
    failure = failure_for(remote, local)
    return failure if failure and failure.get('art', 'erreichbarkeit') == 'erreichbarkeit' else None


def failure_text(failure):
    stamp = failure["zeit"]
    shown_time = time_text(stamp) if isinstance(stamp, datetime) else stamp
    #: %1 time of the attempt, %2 reason.
    return ShareAutoconnectTexts.tr("Connecting at %1 failed: %2").replace('%2', reason_text(failure["grund"])).replace(
        '%1', shown_time)


def last_run():
    with _lock:
        return dict(_last_run) if _last_run else None


def reset():
    """Only for tests and the test run with invented connections."""
    global _last_run
    with _lock:
        _failures.clear()
        _last_run = None


def _accounts(config):
    try:
        accounts = tuple(config.with_account_settings().accounts)
    except (AttributeError, SearchError):
        accounts = ()
    return accounts or (config,)


def _aliases(account):
    """Names of the same NAS (address of the account and confirmed names), in lower case."""
    from .windows_shares import nas_server
    names = {nas_server(getattr(account, 'dsm_url', '') or '')}
    names.update(str(name).casefold() for name in getattr(account, 'network_servers', ()) or ())
    return {name for name in names if name}


def _on_connection(windows_root, connection, aliases):
    """Is ``windows_root`` on this connection? Drive or UNC of the same share.

    Slashes and case are normalized (``PureWindowsPath``); a UNC target through another name
    of the same NAS (address, IP, alias) counts too.
    """
    from pathlib import PureWindowsPath

    drive = PureWindowsPath(str(windows_root)).drive
    if not drive:
        return False
    if not drive.startswith('\\'):
        local = (connection.local or '').upper()
        return bool(local) and drive.upper() == local
    root = share_root(connection.remote)
    if not root:
        return False
    server, share = (part.casefold() for part in root.strip('\\').split('\\'))
    mapped_server, mapped_share = (part.casefold() for part in drive.strip('\\').split('\\')[:2])
    return mapped_share == share and (mapped_server == server or {mapped_server, server} <= aliases)


def mapping_owner(config, connection):
    """(Account, NAS folder) of the first mapping through this connection, otherwise ``(None, '')``.

    Considers the mappings of both kinds (network share and Synology Drive) of all accounts.
    """
    for account in _accounts(config):
        aliases = _aliases(account)
        for mapping in (*getattr(account, 'smb_mappings', ()), *getattr(account, 'local_mappings', ())):
            if _on_connection(mapping.windows_root, connection, aliases):
                return account, mapping.share_prefix
    return None, ''


def mapped_prefix(config, connection):
    """NAS folder of a mapping through this connection (drive or UNC) or ``''``."""
    return mapping_owner(config, connection)[1]


def chosen(config, connection):
    """Checked in the settings of any account (share and drive)."""
    return chooser(config, connection) is not None


def chooser(config, connection):
    wanted = key_of(connection.remote, connection.local)
    return next((account for account in _accounts(config)
                 if any(key_of(remote, local) == wanted for remote, local in getattr(account, 'share_autoconnect', ()))),
                None)


def account_for(config, connection):
    """Account the connection belongs to: the one with the check mark, else with a mapping, else the active one."""
    return chooser(config, connection) or mapping_owner(config, connection)[0] or config


def username_for(config, connection):
    """User for connecting: from Windows, else the account with check mark/mapping, else the active one.

    A user name is required: without one Windows would prompt (``WindowsShares.connect``).
    """
    if connection.username:
        return connection.username
    return getattr(account_for(config, connection), 'username', '') or getattr(config, 'username', '')


def targets(config, connections):
    """Connections that are not connected and are checked or mapped."""
    result = []
    for row in connections:
        if row.connected or not share_root(row.remote):
            continue
        reason = 'zugeordnet' if mapped_prefix(config, row) else 'angehakt' if chosen(config, row) else ''
        if reason:
            result.append((row, reason))
    return result


def connect_quietly(backend, connection, username, *, source, record, password=None):
    """Connect one connection without a prompt; a failure is remembered. Order:

    1. Route ``app``: password of the account from the app's keyring, with the user of the account
       (like "Network shares", ``connect_as_account``).
    2. Route ``windows``: if the app has no password, without user and password, not interactive. Windows
       takes the credentials saved for the server or the existing session; without a user, a
       different user cannot cause error 1219.
    3. If Windows refuses (``CREDENTIAL_CODES``), the result is ``ohne_kennwort``: silent at the start; for
       the button the caller records "sign-in needed" and reports it.
    """
    started = time.perf_counter()
    code, result = 0, 'verbunden'
    route = 'app' if password is not None else 'windows'
    try:
        if route == 'app':
            backend.connect(connection.remote, connection.local, owner=0, username=username, password=password)
        else:
            backend.connect(connection.remote, connection.local, owner=0, username='', password=None,
                            interactive=False)
        clear_failure(connection.remote, connection.local)
    except MissingPassword as error:
        result = 'ohne_kennwort'
        if source != 'start':
            record_failure(connection.remote, connection.local, error, source=source)
    except UserCancelled:
        raise
    except SearchError as error:
        code = getattr(error, 'code', None)
        if route == 'windows' and kind_of(error) == 'anmeldung':
            result = 'ohne_kennwort'  # Windows has no matching credentials
            if source != 'start':
                record_failure(connection.remote, connection.local, MissingPassword(username), source=source)
        else:
            result = 'fehlgeschlagen'
            record_failure(connection.remote, connection.local, error, source=source)
    elapsed = round((time.perf_counter() - started) * 1000, 2)
    value = dict(verbindung=connection.local or NO_DRIVE, ergebnis=result, code=code, elapsed_ms=elapsed,
                 weg=route)
    if result == 'fehlgeschlagen':
        value['art'] = (failure_for(connection.remote, connection.local) or {}).get('art', '')
    record('share_autoconnect', quelle=source, **value)
    return value


def credentials_for(config, connection, passwords):
    """(User, password) of the account the connection belongs to; password ``None`` without a keyring."""
    account = account_for(config, connection)
    username = getattr(account, 'username', '') or username_for(config, connection)
    try:
        password = passwords(account) if passwords is not None else None
    except (SearchError, OSError):
        password = None
    return username, password


def run(config, backend, cancelled=None, *, record=None, passwords=None):
    """App start: connect all targets one after another; the summary is available as ``last_run()``.

    ``passwords(account)`` returns the password from the account's keyring or ``None``.
    """
    global _last_run
    from .. import diagnostics

    record = record or diagnostics.event
    started = time.perf_counter()
    try:
        connections = backend.native_connections('', cancelled) if hasattr(backend, 'native_connections') \
            else backend.connections('', cancelled)
    except UserCancelled:
        raise
    except (SearchError, OSError) as error:
        summary = dict(anzahl=0, ergebnis='nicht_verfuegbar', code=getattr(error, 'code', None), ergebnisse=[],
                       elapsed_ms=round((time.perf_counter() - started) * 1000, 2))
        record('share_autoconnect', quelle='start', phase='ende', anzahl=0, ergebnis='nicht_verfuegbar',
               code=summary['code'], elapsed_ms=summary['elapsed_ms'])
        with _lock:
            _last_run = summary
        return summary
    results = []
    for row, reason in targets(config, connections):
        if cancelled is not None and cancelled.is_set():
            break
        username, password = credentials_for(config, row, passwords)
        value = connect_quietly(backend, row, username, password=password, source='start', record=record)
        value['grund'] = reason
        results.append(value)
    # Connections checked and not connected, number of mappings on Windows targets.
    checked = [row for row in connections if share_root(row.remote)]
    seen = dict(geprueft=len(checked), nicht_verbunden=sum(not row.connected for row in checked),
                zuordnungen=sum(len(getattr(account, 'smb_mappings', ())) + len(getattr(account, 'local_mappings', ()))
                                for account in _accounts(config)))
    counts = {name: sum(item['ergebnis'] == name for item in results)
              for name in ('verbunden', 'fehlgeschlagen', 'ohne_kennwort')}
    summary = dict(anzahl=len(results), ergebnis='fehlgeschlagen' if counts['fehlgeschlagen'] else 'ok',
                   **counts, **seen, ergebnisse=results, elapsed_ms=round((time.perf_counter() - started) * 1000, 2))
    record('share_autoconnect', quelle='start', phase='ende', anzahl=len(results), ergebnis=summary['ergebnis'],
           verbunden=counts['verbunden'], fehlgeschlagen=counts['fehlgeschlagen'],
           ohne_kennwort=counts['ohne_kennwort'], elapsed_ms=summary['elapsed_ms'], **seen)
    with _lock:
        _last_run = summary
    return summary
