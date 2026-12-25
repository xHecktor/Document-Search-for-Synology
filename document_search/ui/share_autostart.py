""" "Connect when the app starts" in the main window.

Starts in the background after the first paint of the main window (the splash screen is
not extended) and connects all Windows connections that are not connected and that are
checked or assigned as a storage location for an account (``drive.share_autoconnect``).
"""
import os

from PySide6.QtCore import QTimer

DELAY_MS = 1500


def schedule(window, *, demo=False):
    """Once per program start; nothing without Windows (or in the demo)."""
    if demo or getattr(window, '_share_autostart_planned', False):
        return False
    if os.name != 'nt' and getattr(window, 'share_backend', None) is None:
        return False
    window._share_autostart_planned = True
    QTimer.singleShot(DELAY_MS, window, lambda: start(window))
    return True


def account_passwords(window, config=None):
    """``passwords(account)`` for ``share_autoconnect``: password from the account's keyring entry.

    As in "Network shares" (``account_password``). The services per account are determined here in
    the GUI thread; the password is read only in the background.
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
        except Exception:  # account without a service: no password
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
        if summary.get('connected'):
            connected(window)
        # Open windows show the new state (storage locations, network shares).
        storage = getattr(window, 'storage', None)
        if storage is not None and not getattr(window, 'closing', False):
            storage.read_windows()

    return submit(window, 'share_autoconnect',
                  lambda event: share_autoconnect.run(config, backend, event, passwords=passwords), done)


def forget_unreachable(window, runtime):
    services = [getattr(window, 'service', None), *getattr(runtime, 'account_services', {}).values()]
    for service in services:
        forget = getattr(getattr(service, 'resolver', None), 'forget_unreachable', None)
        if callable(forget):
            forget()


def connected(window):
    """After a successful "Connect", forget unreachable shares and determine the routes of the loaded
    results again in the background. Returns the task (or ``None``)."""
    if window is None or getattr(window, 'closing', False):
        return None
    runtime = getattr(window, '_runtime', None)
    forget_unreachable(window, runtime)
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
        diagnostics.event('storage_reroute', hits=len(result), count=changed)  # count: changed routes

    return drive.action('storage_reroute', run, ready)


def persist_choice(dialog, entries):
    """Store "Connect when the app starts" of the Network shares window per account."""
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
    diagnostics.event('share_autoconnect_choice', count=len(entries))
