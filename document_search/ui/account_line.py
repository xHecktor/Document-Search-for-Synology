"""The line "Account: <name> ▾" of the storage location and network share dialogs."""
from urllib.parse import urlsplit

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QHBoxLayout, QMenu, QWidget

from .kit import ChoiceLink, Hint, tokens


class AccountLineTexts(QObject):
    pass


def storage_accounts(settings):
    return settings.__dict__.get('storage_accounts') if settings is not None else None


def current_account(settings):
    accounts = storage_accounts(settings)
    if accounts is None:
        return None
    return next((item for item in accounts.config.accounts if item.id == accounts.identifier), None)


class AccountLine(QWidget):
    """Shows the account the dialog works for and allows switching it."""

    def __init__(self, settings, changed, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.changed = changed
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(tokens.SPACE_S)
        row.addWidget(Hint(AccountLineTexts.tr("Account:")))
        self.link = ChoiceLink('')
        self.menu = QMenu(self.link)
        self.link.set_menu(self.menu)
        self.link.menu_requested.connect(self.fill_menu)
        row.addWidget(self.link)
        row.addStretch(1)
        self.refresh()

    def accounts(self):
        accounts = storage_accounts(self.settings)
        return tuple(accounts.config.accounts) if accounts is not None else ()

    def refresh(self):
        account = current_account(self.settings)
        config = getattr(self.settings, 'config', None)
        name = account.name if account is not None else getattr(config, 'username', '') or AccountLineTexts.tr("Account")
        self.link.setText(name)
        self.link.setAccessibleName(AccountLineTexts.tr("Account: %1").replace('%1', name))
        self.setVisible(bool(self.accounts()) or account is not None)

    def fill_menu(self):
        self.menu.clear()
        current = current_account(self.settings)
        for account in self.accounts():
            nas = urlsplit(account.dsm_url).hostname or account.dsm_url
            #: %1 is the account name, %2 the NAS host name.
            action = self.menu.addAction(AccountLineTexts.tr("%1 · %2").replace('%2', nas).replace('%1', account.name))
            action.setCheckable(True)
            action.setChecked(current is not None and account.id == current.id)
            action.triggered.connect(lambda _checked=False, identifier=account.id: self.choose(identifier))

    def choose(self, identifier):
        accounts = storage_accounts(self.settings)
        if accounts is None or identifier == accounts.identifier:
            return
        accounts.select_account(identifier)
        self.refresh()
        self.changed()


def foreign_users(settings, config):
    """Server name → name of the other account the sign-in belongs to.

    The owner comes from comparing ``\\\\nas.example\\home`` with the home folders
    of the accounts; the Windows user name does not count. Unknown owners are not
    treated as another account.
    """
    accounts = storage_accounts(settings)
    if accounts is None:
        return {}
    # Compare the address without a trailing slash (the page stores it under the account's address).
    owners = next((value for key, value in accounts.smb_owners.items()
                   if key.rstrip('/') == config.dsm_url.rstrip('/')), {})
    names = {item.id: item.name for item in accounts.config.accounts}
    return {server: names.get(owner, owner) for server, owner in owners.items()
            if owner and owner != config.account_id}
