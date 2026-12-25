"""Account list, credentials and links to the associated NAS and storage views."""
from dataclasses import replace

from PySide6.QtCore import QObject, QSignalBlocker
from PySide6.QtWidgets import QAbstractItemView, QTableWidgetItem

from ..formatting import datetime_text
from ..errors import SearchError
from .deferred import submit
from .kit import (Button, ButtonRow, Chip, ChipDelegate, Choice, ColorChoice, Form, Heading, Hint, Section,
                  StatusLine, TableWidget, TextField, icons, tokens)
from .kit.table import CHIPS_ROLE
from .theme import set_enabled
from .settings_structure import fit_table_rows


class AccountSettingsTexts(QObject):
    pass


def select_first():
    return AccountSettingsTexts.tr("Select a matching entry first or finish the running task.")


class AccountSettings:
    def __init__(self, dialog, layout):
        self.dialog = dialog
        self.controller = getattr(dialog.parentWidget(), 'account_controls', None)
        self.identifier = ''
        self.refreshing = False
        self.drafts = {}
        self.standard_profile = None
        section = Section(AccountSettingsTexts.tr("NAS accounts"))
        layout.addWidget(section)
        self.table = TableWidget(0, 5, fill=1, key='settings-accounts')
        self.table.setHorizontalHeaderLabels((AccountSettingsTexts.tr("Name"), AccountSettingsTexts.tr("NAS"), AccountSettingsTexts.tr("User"), AccountSettingsTexts.tr("Status"), AccountSettingsTexts.tr("Role")))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setItemDelegateForColumn(3, ChipDelegate(self.table))
        self.table.setItemDelegateForColumn(4, ChipDelegate(self.table))
        self.table.horizontalScrollBar().rangeChanged.connect(lambda *_: self.fit_table())
        section.add(self.table)
        self.add_button = Button(AccountSettingsTexts.tr("+ Add account"))
        self.add_button.clicked.connect(self.add)
        self.activate_button = Button(AccountSettingsTexts.tr("Activate"))
        self.activate_button.clicked.connect(lambda: self.apply(lambda: self.controller.activate(self.identifier)))
        self.disable_button = Button(AccountSettingsTexts.tr("Deactivate"))
        self.disable_button.clicked.connect(lambda: self.apply(lambda: self.controller.set_disabled(self.identifier)))
        self.remove_button = Button(AccountSettingsTexts.tr("Remove …"), danger=True)
        self.remove_button.clicked.connect(lambda: self.apply(lambda: self.controller.remove(self.identifier)))
        section.add(ButtonRow([self.add_button, self.activate_button, self.disable_button, self.remove_button]))

        profile = Section(AccountSettingsTexts.tr("Account"))
        self.profile = profile
        layout.addWidget(profile)
        self.main_badge = Chip(AccountSettingsTexts.tr("Main account"), removable=False)
        profile.add_action(self.main_badge)
        form = profile.add(Form())
        self.address = Choice(editable=True)
        self.username = TextField()
        self.name = TextField()
        self.color = ColorChoice()
        self.edit_nas = Button(AccountSettingsTexts.tr("Edit NAS …"))
        self.edit_nas.clicked.connect(self.open_nas)
        form.add_row(AccountSettingsTexts.tr("NAS"), self.address, self.edit_nas,
                     help_text=AccountSettingsTexts.tr("The address and web addresses are under “Connection”."))
        form.add_row(AccountSettingsTexts.tr("User account"), self.username)
        form.add_row(AccountSettingsTexts.tr("Display name"), self.name)
        form.add_row(AccountSettingsTexts.tr("Account color"), self.color)

        profile.add(Heading(AccountSettingsTexts.tr("Sign-in"), level=2))
        credentials = profile.add(Form())
        self.session_status = StatusLine(state='neutral', word=AccountSettingsTexts.tr("Not signed in"))
        self.login = Button(AccountSettingsTexts.tr("Sign in again …"))
        self.login.clicked.connect(lambda: self.controller.login(self.identifier))
        self.logout = Button(AccountSettingsTexts.tr("Sign out"))
        self.logout.clicked.connect(lambda: self.controller.logout(self.identifier))
        self.check = Button(AccountSettingsTexts.tr("Check session"))
        self.check.clicked.connect(lambda: self.controller.check_session(self.identifier, lambda _: self.select()))
        credentials.add_row(AccountSettingsTexts.tr("Status"), self.session_status, [self.login, self.logout, self.check],
                            help_text=AccountSettingsTexts.tr("After a password change you can sign in again here."))
        self.password = Hint()
        self.device = Hint()
        self.password_remove = Button(AccountSettingsTexts.tr("Remove"))
        self.device_remove = Button(AccountSettingsTexts.tr("Remove"))
        self.password_remove.clicked.connect(lambda: self.forget('password'))
        self.device_remove.clicked.connect(lambda: self.forget('device'))
        credentials.add_row(AccountSettingsTexts.tr("Password saved"), self.password, self.password_remove)
        credentials.add_row(AccountSettingsTexts.tr("This device trusted"), self.device, self.device_remove)
        self.notice = profile.add(Hint())
        self.notice.setVisible(False)

        profile.add(Heading(AccountSettingsTexts.tr("Browser"), level=2))
        browser = profile.add(Form())
        self.browser = Choice(((AccountSettingsTexts.tr("Default browser profile"), True), (AccountSettingsTexts.tr("Own profile"), False)))
        self.browser.activated.connect(self.draft_profile)
        browser.add_row(AccountSettingsTexts.tr("Browser profile"), self.browser,
                        help_text=AccountSettingsTexts.tr("Only one account can use the default profile. Own profiles keep the browser sign-ins apart."))

        profile.add(Heading(AccountSettingsTexts.tr("Storage locations"), level=2))
        storage = profile.add(Form())
        self.storage_summary = Hint()
        self.storage_button = Button(AccountSettingsTexts.tr("Edit storage locations …"))
        self.storage_button.clicked.connect(self.open_storage)
        storage.add_row(AccountSettingsTexts.tr("Access to files"), self.storage_summary, self.storage_button)
        self.main_button = Button(AccountSettingsTexts.tr("Use as main account"))
        self.main_button.clicked.connect(lambda: self.apply(lambda: self.controller.make_main(self.identifier)))
        profile.add(ButtonRow([self.main_button]))
        layout.addStretch()
        self.table.currentCellChanged.connect(self.select)
        self.reload()
        for signal in (self.address.currentTextChanged, self.username.textChanged,
                       self.name.textChanged, self.color.changed):
            signal.connect(self.draft_account)

    def config(self):
        return (self.controller.runtime.config if self.controller else self.dialog.config).with_account_settings()

    def reload(self, identifier=None):
        self.drafts.clear()
        self.standard_profile = None
        config = self.config()
        chosen = identifier or self.identifier or config.account_id
        self.accounts = config.accounts
        self.refreshing = True
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self.accounts))
            for index, account in enumerate(self.accounts):
                state = self.controller.account_connection(account).text if self.controller else AccountSettingsTexts.tr("Saved")
                role = [AccountSettingsTexts.tr("Main account")] if account.id == config.main_account_id else []
                if account.id == config.account_id and not account.account_disabled:
                    role.append(AccountSettingsTexts.tr("Active"))
                for column, value in enumerate((account.name, account.dsm_url, account.username, '', '')):
                    self.table.setItem(index, column, QTableWidgetItem(value))
                self.table.item(index, 0).setIcon(icons.account_dot(account.color, self.table))
                self.table.item(index, 3).setData(CHIPS_ROLE, [(state, 'warning' if account.account_disabled else 'default')])
                self.table.item(index, 4).setData(CHIPS_ROLE, role)
            index = next((row for row, account in enumerate(self.accounts) if account.id == chosen), 0)
            if self.accounts:
                self.table.setCurrentCell(index, 0)
        self.fit_table()
        self.refreshing = False
        self.select()

    def fit_table(self):
        fit_table_rows(self.table, self.table.rowCount())

    def show_form(self, account, config):
        """Unsaved input comes first, then the stored values."""
        draft = self.drafts.get(self.identifier)
        address, username, name, color = draft or (
            (account.dsm_url, account.username, account.name, account.color) if account
            else (config.dsm_url, '', '', tokens.next_account_color(item.color for item in self.accounts)))
        with (QSignalBlocker(self.address), QSignalBlocker(self.browser),
              QSignalBlocker(self.username), QSignalBlocker(self.name), QSignalBlocker(self.color)):
            self.address.clear()
            self.address.addItems(list(dict.fromkeys(item.dsm_url for item in self.accounts)))
            self.address.setEditable(account is None)
            if account:
                self.address.setCurrentIndex(self.address.findText(address))
            else:
                self.address.setEditText(address)
            default = self.standard_profile if self.standard_profile is not None else config.browser_default_account_id
            self.browser.setCurrentIndex(0 if account and account.id == default else 1)
            self.username.setText(username)
            self.name.setText(name)
            self.color.set_value(color)

    def enable_actions(self, account, config):
        managed = bool(self.controller)
        enabled = bool(managed and account and not account.account_disabled)
        for button, condition in (
            (self.add_button, managed), (self.activate_button, managed and account is not None and
                                        (account.account_disabled or account.id != config.account_id)),
            (self.disable_button, enabled), (self.remove_button, managed and len(self.accounts) > 1),
            (self.main_button, enabled and account.id != config.main_account_id),
            (self.login, enabled), (self.logout, enabled), (self.check, enabled),
            (self.edit_nas, bool(account)), (self.storage_button, bool(account)),
        ):
            set_enabled(button, bool(condition), select_first())

    def select(self, *_):
        if self.refreshing:
            return
        row = self.table.currentRow()
        account = self.accounts[row] if 0 <= row < len(self.accounts) else None
        self.identifier = account.id if account else ''
        config = self.config()
        self.show_form(account, config)
        #: %1 is the account's display name.
        self.profile.set_title(AccountSettingsTexts.tr("Account “%1”").replace('%1', self.name.text()) if account else AccountSettingsTexts.tr("Account"))
        self.main_badge.setVisible(bool(account and account.id == config.main_account_id))
        #: %1 counts the local mappings, %2 is a text such as "2 network shares".
        self.storage_summary.setText(AccountSettingsTexts.tr("%1 local · %2")
                                     .replace('%2', AccountSettingsTexts.tr("%n network share(s)", "", len(account.smb_mappings)))
                                     .replace('%1', str(len(account.local_mappings)))
                                     if account else AccountSettingsTexts.tr("No storage locations"))
        self.enable_actions(account, config)
        managed = bool(self.controller)
        self.session_status.set_state('warning' if account and account.account_disabled else 'neutral',
                                      self.controller.account_connection(account).text if managed and account
                                      else AccountSettingsTexts.tr("Not signed in"))
        self.password_remove.setEnabled(False)
        self.device_remove.setEnabled(False)
        self.password.setText('–')
        self.device.setText('–')
        if managed and account:
            self.read_credentials(account)

    def read_credentials(self, account):
        from datetime import datetime

        identifier = account.id
        service = self.controller.runtime.service_for_account(identifier)

        def work(cancelled):
            try:
                vault = service.vault()
                manager = service.sessions()
                return bool(vault.password()), bool(vault.device()), manager.last_verified_at
            except SearchError:
                return None

        def present(result):
            if self.identifier != identifier or result is None:
                return
            password, device, verified = result
            self.password.setText(AccountSettingsTexts.tr("Yes · Windows Credential Manager") if password else AccountSettingsTexts.tr("No"))
            self.device.setText(AccountSettingsTexts.tr("Yes · no two-factor prompt on this device") if device else AccountSettingsTexts.tr("No"))
            self.password_remove.setEnabled(password)
            self.device_remove.setEnabled(device)
            self.session_status.set_state('ready' if verified else 'neutral', self.controller.account_connection(account).text,
                                          #: %1 is a date and time.
                                          AccountSettingsTexts.tr("Last confirmed: %1").replace(
                                              '%1', datetime_text(datetime.fromtimestamp(verified)))
                                          if verified else '')

        submit(self.dialog, 'account_credentials_state', work, present, lambda _: None)

    def show_notice(self, message):
        self.notice.setText(message)
        self.notice.setVisible(bool(message))

    def forget(self, kind):
        identifier = self.identifier
        service = self.controller.runtime.service_for_account(identifier)

        def work(cancelled):
            vault = service.vault()
            if kind == 'password':
                vault.remember_password(None)
            else:
                vault.forget_trust()

        submit(self.dialog, 'account_credentials_remove', work, lambda _: self.select(), self.show_notice)

    def apply(self, operation):
        if self.dialog.save_button.isEnabled():
            self.show_notice(AccountSettingsTexts.tr("Save or discard other settings first."))
            return
        try:
            identifier = operation()
        except (SearchError, OSError) as error:
            self.show_notice(str(error))
            return
        from .settings_session import reload_values

        reload_values(self.dialog, self.controller.runtime.config)
        self.reload(identifier if isinstance(identifier, str) else None)

    def draft_account(self, *_):
        if self.identifier:
            self.drafts[self.identifier] = (self.address.currentText().strip(), self.username.text().strip(),
                                            self.name.text(), self.color.value())
            self.dialog.update_dirty()

    def draft_profile(self, *_):
        if self.identifier:
            current = self.standard_profile if self.standard_profile is not None else self.config().browser_default_account_id
            self.standard_profile = self.identifier if self.browser.currentData() else (
                'none' if current == self.identifier else current)
            self.dialog.update_dirty()

    def apply_drafts(self, config):
        from ..config.accounts import Account, NAS_FIELDS, account_id
        from ..errors import ConfigurationError

        if not self.drafts and self.standard_profile is None:
            return config
        records = []
        for account in config.accounts:
            changes = self.drafts.get(account.id)
            if changes is not None:
                address, username, name, color = changes
                current = config.for_account(account.id)
                peer = next((item for item in config.accounts if item.dsm_url == address), None)
                device = {key: getattr(peer, key) for key in NAS_FIELDS if key != 'dsm_url'} if peer and address != current.dsm_url else {}
                draft = replace(current, dsm_url=address, username=username, **device)
                account = Account.from_config(draft, name=name, color=color)
            records.append(account)
        if len({account_id(item.dsm_url, item.username) for item in records}) != len(records):
            raise ConfigurationError(lambda: AccountSettingsTexts.tr("This NAS account is already set up."))
        active = next(item for item in records if item.id == config.account_id)
        profile = self.standard_profile if self.standard_profile is not None else config.browser_default_account_id
        return replace(config, accounts=tuple(records), browser_default_account_id=profile, **active.settings())

    def add(self):
        from .add_account import AddAccountDialog

        if self.dialog.save_button.isEnabled():
            self.show_notice(AccountSettingsTexts.tr("Save or discard other settings first."))
            return
        wizard = AddAccountDialog(self.controller, self.dialog)
        wizard.exec()
        if wizard.identifier:
            from .settings_session import reload_values
            reload_values(self.dialog, self.controller.runtime.config)
            self.reload(wizard.identifier)
        wizard.deleteLater()

    def open_nas(self):
        self.dialog.tabs.set_page('connection')
        self.dialog.nas_devices.select_address(self.address.currentText())

    def open_storage(self):
        self.dialog.tabs.set_page('storage')
        self.dialog.storage_accounts.select_account(self.identifier)
