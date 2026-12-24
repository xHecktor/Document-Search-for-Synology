"""Tasks that use the service and configuration of one fixed account.

Windows that read NAS folders or make Windows connections ("Network shares",
"Add storage location") work for exactly one account: the one chosen in
"Sign in as" or on the Storage locations page. The storage controller reads its
account from the settings window that is currently registered; ``AccountScope``
fixes the account and passes everything else on to the controller.
"""


class AccountScope:
    """Tasks through the storage controller, with the configuration and service of the chosen account."""

    def __init__(self, controller, window, account_id):
        self.controller = controller
        self.window = window
        self.account_id = account_id

    def run(self, kind, operation, receiver=None):
        return self.controller.run(kind, operation, receiver)

    def cancel_task(self, identifier):
        self.controller.cancel_task(identifier)

    def nas_services(self, config=None):
        services = getattr(self.controller, 'nas_services', None)
        return services(config or self.config) if services else {}

    def read_windows(self):
        read = getattr(self.controller, 'read_windows', None)
        if read:
            read()

    @property
    def config(self):
        config = self.window.config
        return config if self.account_id in ('', None, config.account_id) else config.with_account_settings().for_account(self.account_id)

    @property
    def service(self):
        if self.account_id in ('', None, self.window.config.account_id):
            return self.window.service
        return self.window._runtime.service_for_account(self.account_id)

    def __getattr__(self, name):
        # Signals and other tasks (``bindings_ready``, ``test`` …) remain those of the controller.
        if name == 'controller':
            raise AttributeError(name)
        return getattr(self.controller, name)


def page_account(settings):
    """Account shown by the Storage locations page (otherwise the one of the settings)."""
    accounts = getattr(settings, '__dict__', {}).get('storage_accounts')
    identifier = getattr(accounts, 'identifier', '') if accounts is not None else ''
    return identifier or getattr(getattr(settings, 'config', None), 'account_id', '') or ''


def scoped(controller, settings, window, account_id=None):
    """``AccountScope`` for the chosen account, once the main window and the controller exist."""
    if controller is None or window is None or not hasattr(window, '_runtime') or isinstance(controller, AccountScope):
        return controller
    return AccountScope(controller, window, account_id if account_id is not None else page_account(settings))
