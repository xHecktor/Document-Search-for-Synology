"""Welchem Konto gehört eine Windows-SMB-Anmeldung? (Auftrag 42, Teil M1)

Windows meldet für eine SMB-Verbindung den Windows-Benutzer (etwa
„MicrosoftAccount\\…“), nicht den NAS-Benutzer. Deshalb wird je angemeldetem
Servernamen der Ordner ``\\\\nas.example\\home`` (oberste Ebene, nur Namen) mit dem
File-Station-Inhalt von ``/home`` jedes Kontos dieser NAS verglichen.

Teil N5: Windows zeigt dort andere Ordner als File Station (``#recycle``,
``@eaDir``, Freigaben ohne Leserecht). Namen mit ``#`` oder ``@`` am Anfang
zählen nicht; Besitzer ist das Konto mit der höchsten Übereinstimmung
(gemeinsame Namen geteilt durch alle Namen beider Listen) ab 0,8, wenn das
nächstbeste Konto mindestens 0,2 darunter liegt. Sonst bleibt er unbekannt
(``None``): anzeigen, nichts sperren, nichts verwerfen.
"""
import os
import threading

from ..errors import SearchError, UserCancelled


def windows_home_names(server, cancelled=None):
    """Ordnernamen in ``\\\\nas.example\\home`` oder ``None``, wenn nicht lesbar."""
    try:
        with os.scandir(f'\\\\{server}\\home') as entries:
            return frozenset(entry.name.casefold() for entry in entries if entry.is_dir())
    except OSError:
        return None


def nas_home_names(service, cancelled):
    """Ordnernamen unter ``/home`` des Kontos laut File Station oder ``None``."""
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
    """Namen ohne Systemordner (``#recycle``, ``@eaDir`` …)."""
    return None if names is None else frozenset(name for name in names if not name.startswith(('#', '@')))


def overlap(left, right):
    """Gemeinsame Namen geteilt durch alle Namen beider Listen (0 bis 1)."""
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def owner_match(windows, by_account):
    """``(Konto oder None, beste Übereinstimmung, bestes Konto)`` nach Teil N5."""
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
    """Konto mit eindeutig höchster Übereinstimmung der Home-Liste oder ``None``."""
    return owner_match(windows, by_account)[0]


def resolve_owners(servers, services, cancelled=None, *, list_windows=windows_home_names, list_nas=nas_home_names):
    """``{server: account_id | None}`` für die angemeldeten Namen einer NAS.

    ``services`` ordnet jedem Konto dieser NAS seinen Dienst zu. Ereignis
    ``smb_owner`` je Name mit ``match: account|unknown``, ``accounts``,
    ``overlap``, ``windows_count``, ``nas_count`` und ``outcome`` (ohne Namen).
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
