"""„Beim Programmstart verbinden“ im Hauptfenster (Auftrag 42, Runde nach 0460g, Punkt 5c).

Startet nach dem ersten Bild des Hauptfensters im Hintergrund (das Startbild aus Teil Q
wird nicht verlängert) und verbindet alle nicht verbundenen Windows-Verbindungen, die je
Konto angehakt oder als Speicherort zugeordnet sind (``drive.share_autoconnect``).
"""
import os

from PySide6.QtCore import QTimer

DELAY_MS = 1500


def schedule(window, *, demo=False):
    """Einmal je Programmstart; ohne Windows (und in der Demo) nichts."""
    if demo or getattr(window, '_share_autostart_planned', False):
        return False
    if os.name != 'nt' and getattr(window, 'share_backend', None) is None:
        return False
    window._share_autostart_planned = True
    QTimer.singleShot(DELAY_MS, window, lambda: start(window))
    return True


def account_passwords(window, config=None):
    """``passwords(konto)`` für ``share_autoconnect``: Kennwort aus dem Schlüsselbund des Kontos.

    Runde nach 0461b (6a): wie „Netzwerkfreigaben“ (``account_password``). Die Dienste je Konto werden
    hier im GUI-Thread bestimmt; gelesen wird das Kennwort erst im Hintergrund.
    """
    config = config or window.config
    runtime = getattr(window, '_runtime', None)
    services = {}
    try:
        accounts = tuple(config.with_account_settings().accounts)
    except AttributeError:
        accounts = ()
    for account in accounts:
        try:
            services[account.id] = runtime.service_for_account(account.id) if runtime is not None else window.service
        except Exception:  # Konto ohne Dienst: kein Kennwort
            continue

    def password(account):
        identifier = getattr(account, 'id', None) or getattr(account, 'account_id', '')
        service = services.get(identifier) or getattr(window, 'service', None)
        vault = getattr(service, 'vault', None)
        return vault().password() if callable(vault) else None

    return password


def start(window):
    if getattr(window, 'closing', False):
        return None
    from ..drive import share_autoconnect
    from ..drive.windows_shares import WindowsShares
    from .deferred import submit

    backend = getattr(window, 'share_backend', None) or WindowsShares()
    config = window.config
    passwords = account_passwords(window, config)

    def done(summary):
        window.share_autoconnect_summary = summary
        if summary.get('verbunden'):
            connected(window)
        # Offene Fenster zeigen den neuen Stand (Speicherorte, Netzwerkfreigaben).
        storage = getattr(window, 'storage', None)
        if storage is not None and not getattr(window, 'closing', False):
            storage.read_windows()

    return submit(window, 'share_autoconnect',
                  lambda event: share_autoconnect.run(config, backend, event, passwords=passwords), done)


def connected(window):
    """Runde nach 0461b (5): Nach erfolgreichem „Verbinden“ nicht erreichbare Freigaben vergessen und die
    Wege der geladenen Treffer im Hintergrund neu bestimmen. Gibt die Aufgabe zurück (oder ``None``)."""
    if window is None or getattr(window, 'closing', False):
        return None
    runtime = getattr(window, '_runtime', None)
    services = [getattr(window, 'service', None), *getattr(runtime, 'account_services', {}).values()]
    for service in services:
        forget = getattr(getattr(service, 'resolver', None), 'forget_unreachable', None)
        if callable(forget):
            forget()
    model, drive = getattr(window, 'model', None), getattr(window, 'drive', None)
    rows = list(getattr(model, 'rows', ()) or ())
    if not rows or drive is None or not hasattr(window, 'files'):
        return None
    targets = []
    for hit, path in rows:
        if not getattr(hit, 'readable', False):
            continue
        service = runtime.service_for_hit(hit) if runtime is not None and hasattr(runtime, 'service_for_hit') \
            else window.service
        targets.append((hit, path, service))
    generation = getattr(window, 'query_generation', None)

    def run(cancelled):
        from ..errors import ConfigurationError
        result = []
        for hit, previous, service in targets:
            if cancelled.is_set():
                break
            try:
                result.append((hit, previous, service.route(hit, cancelled)))
            except ConfigurationError:
                result.append((hit, previous, None))
        return result

    def ready(result):
        from .selection_keeper import hit_identity
        from .. import diagnostics
        if getattr(window, 'query_generation', None) != generation:
            return
        current = {hit_identity(hit): path for hit, path in window.model.rows}
        changed = 0
        for hit, previous, path in result:
            if hit_identity(hit) in current and current[hit_identity(hit)] == previous and previous != path:
                window.files.update_path(hit, path)
                changed += 1
        diagnostics.event('storage_reroute', hits=len(result), count=changed)  # count: geänderte Wege

    return drive.action('storage_reroute', run, ready)


def persist_choice(dialog, entries):
    """„Beim Programmstart verbinden“ des Fensters Netzwerkfreigaben je Konto speichern (Runde nach 0460g, 5c)."""
    from .. import diagnostics
    from ..errors import SearchError

    identifier = dialog.account_id or dialog.config.account_id
    dialog.config = dialog.config.with_share_autoconnect(identifier, entries)
    owner, settings = dialog.window_owner, dialog.settings
    try:
        store = getattr(owner, 'settings_store', None)
        if store is not None:
            saved = store.load()
            if saved.account_id or saved.accounts:
                store.save(saved.with_account_settings().with_share_autoconnect(identifier, entries))
            owner.config = owner.config.with_share_autoconnect(identifier, entries)
        if settings is not owner and getattr(settings, 'config', None) is not None:
            settings.config = settings.config.with_share_autoconnect(identifier, entries)
        accounts = settings.__dict__.get('storage_accounts')
        if accounts is not None:
            accounts.config = accounts.config.with_share_autoconnect(identifier, entries)
    except (SearchError, OSError) as error:
        dialog.show_error(error)
    diagnostics.event('share_autoconnect_choice', anzahl=len(entries))
