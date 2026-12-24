"""Which account does a Windows SMB sign-in belong to?

For an SMB connection Windows reports the Windows user (for example
"MicrosoftAccount\\…"), not the NAS user. So for each signed-in server name the
folder ``\\\\nas.example\\home`` (top level, names only) is compared with the
File Station content of ``/home`` of every account of this NAS.

Windows shows other folders there than File Station (``#recycle``,
``@eaDir``, shares without read permission). Names starting with ``#`` or ``@``
do not count; the owner is the account with the highest overlap
(common names divided by all names of both lists) from 0.8 if the
next best account is at least 0.2 lower. Otherwise the owner stays unknown
(``None``): show it, block nothing, discard nothing.
"""
import os
import threading

from ..errors import SearchError, UserCancelled


def windows_home_names(server, cancelled=None):
    """Folder names in ``\\\\nas.example\\home`` or ``None`` if not readable."""
    try:
        with os.scandir(f'\\\\{server}\\home') as entries:
            return frozenset(entry.name.casefold() for entry in entries if entry.is_dir())
    except OSError:
        return None


def nas_home_names(service, cancelled):
    """Folder names below ``/home`` of the account according to File Station, or ``None``."""
    names, offset = set(), 0
    try:
        while True:
            page = service.folders('/home', cancelled, offset=offset)
            names.update(row['path'].rsplit('/', 1)[-1].casefold() for row in page.get('folders', ()))
            offset = page.get('next_offset')
            if offset is None:
                return frozenset(names)
    except UserCancelled:
        raise
    except (SearchError, OSError, KeyError, TypeError, AttributeError):
        return None


MATCH_THRESHOLD = 0.8
MATCH_LEAD = 0.2


def comparable(names):
    """Names without system folders (``#recycle``, ``@eaDir`` …)."""
    return None if names is None else frozenset(name for name in names if not name.startswith(('#', '@')))


def overlap(left, right):
    """Common names divided by all names of both lists (0 to 1)."""
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def owner_match(windows, by_account):
    """``(account or None, best overlap, best account)`` by the rule in the module docstring."""
    windows = comparable(windows)
    if windows is None:
        return None, 0.0, None
    scores = sorted(((overlap(windows, comparable(names)), account) for account, names in by_account.items()
                     if names is not None), key=lambda item: item[0], reverse=True)
    if not scores:
        return None, 0.0, None
    best, account = scores[0]
    runner_up = scores[1][0] if len(scores) > 1 else 0.0
    if best >= MATCH_THRESHOLD and best - runner_up >= MATCH_LEAD - 1e-9:
        return account, best, account
    return None, best, account


def match_owner(windows, by_account):
    """Account whose home list has the clearly highest overlap, or ``None``."""
    return owner_match(windows, by_account)[0]


def resolve_owners(servers, services, cancelled=None, *, list_windows=windows_home_names, list_nas=nas_home_names):
    """``{server: account_id | None}`` for the signed-in names of one NAS.

    ``services`` maps each account of this NAS to its service. One event
    ``smb_owner`` per name with ``match: account|unknown``, ``accounts``,
    ``overlap``, ``windows_count``, ``nas_count`` and ``outcome`` (without names).
    """
    from ..diagnostics import event

    cancelled = cancelled or threading.Event()
    by_account = {}
    for account, service in services.items():
        if cancelled.is_set():
            raise UserCancelled()
        by_account[account] = list_nas(service, cancelled)
    owners = {}
    for server in sorted({server.casefold() for server in servers}):
        if cancelled.is_set():
            raise UserCancelled()
        windows = list_windows(server, cancelled)
        owner, score, closest = owner_match(windows, by_account)
        owners[server] = owner
        event('smb_owner', match='account' if owner else 'unknown', accounts=len(by_account),
              overlap=round(score, 2), windows_count=len(comparable(windows) or ()),
              nas_count=len(comparable(by_account.get(closest)) or ()),
              outcome='owner' if owner else 'unreadable' if windows is None else 'ambiguous')
    return owners
