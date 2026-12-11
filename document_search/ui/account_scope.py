"""Aufgaben über Dienst und Konfiguration eines festen Kontos (Teil M5, P1, R1).

Fenster, die Ordner der NAS lesen oder Windows-Verbindungen herstellen
(„Netzwerkfreigaben“, „Speicherort hinzufügen“), arbeiten für genau ein Konto:
das in „Anmelden als“ bzw. auf der Seite Speicherorte gewählte. Der
Speicher-Controller liest sein Konto aus dem jeweils registrierten
Einstellungsfenster; ``AccountScope`` legt es fest und reicht alles andere an
den Controller weiter.
"""


class AccountScope:
    """Aufgaben über den Speicher-Controller, Konfiguration und Dienst des gewählten Kontos."""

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
        # Signale und weitere Aufgaben (``bindings_ready``, ``test`` …) bleiben die des Controllers.
        if name == 'controller':
            raise AttributeError(name)
        return getattr(self.controller, name)


def page_account(settings):
    """Konto, das die Seite Speicherorte zeigt (sonst das der Einstellungen)."""
    accounts = getattr(settings, '__dict__', {}).get('storage_accounts')
    identifier = getattr(accounts, 'identifier', '') if accounts is not None else ''
    return identifier or getattr(getattr(settings, 'config', None), 'account_id', '') or ''


def scoped(controller, settings, window, account_id=None):
    """``AccountScope`` für das gewählte Konto, sobald Hauptfenster und Controller vorhanden sind."""
    if controller is None or window is None or not hasattr(window, '_runtime') or isinstance(controller, AccountScope):
        return controller
    return AccountScope(controller, window, account_id if account_id is not None else page_account(settings))
