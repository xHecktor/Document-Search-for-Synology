"""Account menus and switches that keep existing transfers and OCR jobs alive."""

from dataclasses import replace
import shutil

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QDialog, QMenu, QWidgetAction

from ...config.accounts import NAS_FIELDS, Account, account_id, account_abbreviation
from ...errors import ConfigurationError, SearchError
from ..kit import AccountButton, CheckBox, Hint, DecisionDialog, StatusLine, icons, menu_row, tokens
from ..message_dialog import MessageBox
from .connection import connection_presentation, session_code



class AccountsTexts(QObject):
    pass


class AccountControls(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.runtime = window._runtime
        self._result_accounts = None
        self.button = AccountButton(parent=window)
        self.button.setMaximumWidth(160)
        window.statusBar().addPermanentWidget(self.button)
        self.menu = QMenu(self.button)
        self.button.setMenu(self.menu)
        self.menu.aboutToShow.connect(lambda: self.populate(self.menu))
        window.connection.state_changed.connect(self.refresh)
        self.refresh()

    def refresh(self, *_):
        config = self.runtime.config.with_account_settings()
        account = next((item for item in config.accounts if item.id == config.account_id), None)
        if account is None:
            self.button.set_account(AccountsTexts.tr("No NAS account"), 'gray')
            self.button.setToolTip(self.window.connection.presentation.text if self.runtime.demo else AccountsTexts.tr("No NAS account"))
        else:
            self.button.set_account(account.name, account.color)
            self.button.setToolTip(AccountsTexts.tr("%1 · %2").replace("%2", self.account_connection(account).text).replace("%1", account.name))
        state = self.window.connection.controls.button.state
        self.button.set_status('warning' if account is not None and account.account_disabled else state)
        if self._result_accounts != config.accounts:
            tiles = getattr(self.window, 'tiles', None)
            if tiles is not None:
                for item in config.accounts:
                    tiles.cache.allow_account(item.id)
            self._result_accounts = config.accounts
            self.window.filters.set_accounts(config.accounts)
            self.window.model.accounts = tuple((item.id, item.name, item.color) for item in config.accounts)
            column = self.window.model.ACCOUNT_COLUMN
            self.window.result_columns.set_visible(column, len(config.accounts) > 1)

    def account_connection(self, account):
        if account.account_disabled:
            return connection_presentation("disabled")
        if account.id == self.runtime.config.account_id:
            return self.window.connection.presentation
        service = self.runtime.account_services.get(account.id)
        if service is not None and hasattr(service, "sessions"):
            return connection_presentation(session_code(service.sessions()))
        return connection_presentation("on_demand")

    def populate(self, menu):
        menu.clear()
        config = self.runtime.config.with_account_settings()
        for account in config.accounts:
            presentation = self.account_connection(account)
            active = account.id == config.account_id and not account.account_disabled
            connected = presentation.connected
            failed = presentation.code == "password_rejected"
            status = (AccountsTexts.tr("signed in") if connected else
                      AccountsTexts.tr("disabled") if account.account_disabled else
                      presentation.text if failed else connection_presentation("signed_out").text)
            tone = 'ready' if connected else 'error' if failed else 'neutral'
            title = StatusLine(tone, account.name, detail='· ' + status, parent=menu)
            title.dot.hide()
            icon = Hint(parent=title)
            size = tokens.DOT_SIZE + 4
            icon.setPixmap(icons.account_dot(account.color, self.button).pixmap(size, size))
            title.layout().insertWidget(0, icon)
            title.set_detail_tone(tone)
            menu_row(menu, title)
            switch = menu.addAction(AccountsTexts.tr("Active") if active else AccountsTexts.tr("Activate"),
                                    lambda checked=False, identifier=account.id: self.activate(identifier))
            switch.setCheckable(active)
            switch.setChecked(active)
            switch.setEnabled(not active)
            if not account.account_disabled:
                menu.addAction(AccountsTexts.tr("Sign in again …") if connected or failed else AccountsTexts.tr("Sign in …"),
                               lambda checked=False, identifier=account.id: self.login(identifier))
                if connected:
                    menu.addAction(AccountsTexts.tr("Sign out"), lambda checked=False, identifier=account.id: self.logout(identifier))
                    menu.addAction(AccountsTexts.tr("Check session"),
                                   lambda checked=False, identifier=account.id: self.check_session(identifier))
            menu.addSeparator()
        search_all = CheckBox(AccountsTexts.tr("Search all accounts"), menu)
        search_all.setEnabled(sum(not account.account_disabled for account in config.accounts) > 1)
        search_all.setChecked(self.runtime.search_all_accounts)
        search_all.toggled.connect(self.set_search_all)
        checkbox = QWidgetAction(menu)
        checkbox.setDefaultWidget(search_all)
        menu.addAction(checkbox)
        menu.addAction(AccountsTexts.tr("Manage accounts …"), lambda: self.window.edit_settings('accounts'))

    def startup(self):
        from ..workers import Task
        from ...errors import SessionExpired, UserCancelled

        window = self.window
        if window.closing:
            return
        config = self.runtime.config.with_account_settings()
        main = self.runtime.service
        if not config.account_disabled:
            def primary(cancelled):
                check = getattr(main, 'startup_session', None)
                if check is None:
                    return main.check_session(cancelled)
                if not check(cancelled):
                    if session_code(main.sessions()) == 'password_rejected':
                        raise SearchError(lambda: AccountsTexts.tr("Password rejected"))
                    raise SessionExpired()
                return True
            window.start('session_check', primary)

        peers = tuple(self.runtime.service_for_account(account.id) for account in config.accounts
                      if account.id != config.account_id and not account.account_disabled)
        if peers:
            def background(cancelled):
                for service in peers:
                    if cancelled.is_set():
                        return
                    try:
                        service.startup_session(cancelled)
                    except UserCancelled:
                        return
                    except SearchError:
                        continue
            tasks = window._tasks
            tasks.request_id += 1
            task = Task(tasks.request_id, 'account_startup', background)
            task.signals.finished.connect(tasks.finished.emit)
            task.signals.finished.connect(lambda _: self.refresh() if not window.closing else None)
            tasks.jobs[task.identifier] = task
            tasks.pool.start(task, -1)

    def set_search_all(self, checked):
        self.runtime.search_all_accounts = checked
        self.window.search_bar.set_dirty(True)

    def block_pending_action(self):
        if self.window._tasks.action_id is not None:
            self.window.status.setText(AccountsTexts.tr("Finish the current connection action first."))
            self.window.status.show()
            return True
        return False

    def activate(self, identifier):
        current = self.runtime.config.with_account_settings()
        account = next(item for item in current.accounts if item.id == identifier)
        if account.account_disabled:
            self.set_disabled(identifier, False)
        return self.switch(identifier)

    def set_disabled(self, identifier, disabled=True):
        from ...diagnostics import event

        config = self.runtime.config.with_account_settings()
        changed = tuple(replace(item, account_disabled=disabled) if item.id == identifier else item
                        for item in config.accounts)
        config = replace(config, accounts=changed,
                         account_disabled=disabled if config.account_id == identifier else config.account_disabled)
        self.save(config)
        self.runtime.account_search = None
        self.runtime.search_account_ids = ()
        self.window.filters.set_search_accounts(())
        if self.window.search_flow_part.search_running():
            self.window.search_flow_part.cancel_search()
        if disabled and identifier == config.account_id:
            other = next((item for item in changed if not item.account_disabled), None)
            if other is not None:
                self.switch(other.id)
            else:
                self.window.set_connection_status('signed_out')
        event('account_disabled' if disabled else 'account_enabled', name=account_abbreviation(identifier))
        return identifier

    def check_session(self, identifier, callback=None):
        from ..deferred import submit

        service = self.runtime.service_for_account(identifier)

        def finish(ok):
            if ok and service is self.runtime.service:
                self.window.connection.confirm_success()
            self.refresh()
            if callback is not None:
                callback(ok)

        submit(self.window, 'account_session_check', service.check_session, lambda _: finish(True), lambda _: finish(False))

    def set_browser_profile(self, identifier, standard):
        current = self.runtime.config.with_account_settings()
        target = identifier if standard else 'none' if current.browser_default_account_id == identifier else current.browser_default_account_id
        self.save(replace(current, browser_default_account_id=target))

    def switch(self, identifier):
        if identifier == self.runtime.config.account_id:
            return True
        if self.block_pending_action():
            return False
        try:
            config = self.runtime.config.for_account(identifier)
            if config.account_disabled:
                raise ConfigurationError(AccountsTexts.tr("The NAS account is disabled."))
            service = self.runtime.service_for_account(identifier)
            self.use(config, service)
        except (OSError, SearchError) as error:
            self.window.status.setText(str(error))
            self.window.status.show()
            return False
        return True

    def use(self, config, service):
        window = self.window
        previous = self.runtime.config
        same_nas = config.dsm_url == previous.dsm_url
        if previous.account_id:
            self.runtime.account_services[previous.account_id] = self.runtime.service
        flow = window.search_flow_part
        if flow.search_running():
            flow.cancel_search()
        else:
            flow.stop_loading(cancel_batches=False)
        self.runtime.config, self.runtime.service = config, service
        self.runtime.account_search = None
        self.runtime.search_account_ids = ()
        self.window.filters.set_search_accounts(())
        service.config = config
        window.transfers.bind_service(service)
        directory = self.runtime.settings_store.account_data(config)
        window.search_history.path = directory / 'search-history.json'
        window.saved_store.path = directory / 'saved-searches.json'
        window.search_history.enabled = config.history_enabled
        window.search_history.limit = config.history_limit
        window.search_history.days = config.history_days
        window.completer.update([])
        window.completer.popup().hide()
        window._query_state.history_drive_shared = None
        window._search_progress.last_results = None
        window._search_progress.stalled_offset = None
        window._search_progress.server_warning = False
        window.model.clear()
        window.clear_preview()
        window.total.setText(AccountsTexts.tr("0 results"))
        if not same_nas:
            window.network_location.invalidate()
            window.load_operator_status()
        window.connection.keepalive_last = 0
        window.connection.last_connection_check = None
        window.connection.reauth_pending = False
        window.set_connection_status('signed_out')
        self.refresh()
        if hasattr(service, 'vault') and service.vault().session() is not None:
            window.connection.confirm_success()
        window.refresh_connection_information()

    def login(self, identifier):
        if self.activate(identifier):
            self.window.login()

    def logout(self, identifier):
        window = self.window
        service = self.runtime.service_for_account(identifier)

        def ready(_):
            if service is self.runtime.service:
                window.set_connection_status('signed_out')
            self.refresh()

        window.drive.action('account_logout', lambda _event: service.logout(), ready)

    def save(self, config):
        self.runtime.settings_store.save(config)
        self.runtime.config = config
        self.runtime.service.config = config
        self.refresh()

    def edit(self, identifier, config, name, color):
        from ...diagnostics import event

        current = self.runtime.config.with_account_settings()
        previous = next((item for item in current.accounts if item.id == identifier), None)
        config = replace(config, account_storage_id=identifier)
        peer = next((item for item in current.accounts if item.dsm_url == config.dsm_url and item.id != identifier), None)
        if peer:
            config = replace(config, **{key: getattr(peer, key) for key in NAS_FIELDS},
                             network_servers=peer.network_servers, network_not_this_nas=peer.network_not_this_nas)
        account = Account.from_config(config, name=name, color=color)
        identity = account_id(account.dsm_url, account.username)
        if any(item.id != identifier and account_id(item.dsm_url, item.username) == identity for item in current.accounts):
            raise ConfigurationError(AccountsTexts.tr("This NAS account is already configured."))
        records = tuple(account if item.id == identifier else item for item in current.accounts)
        if not identifier:
            records += (account,)
        if current.account_id:
            updated = replace(current, accounts=records)
            if identifier == current.account_id:
                updated = replace(updated, **account.settings())
                if previous and (previous.dsm_url, previous.username) != (account.dsm_url, account.username):
                    service = self.runtime.service_factory(updated)
                    self.runtime.settings_store.save(updated)
                    self.use(updated, service)
                else:
                    self.save(updated)
            else:
                self.save(updated)
        else:
            configured = replace(config, accounts=records, main_account_id=account.id,
                                 active_account_id=account.id, browser_default_account_id=account.id,
                                 account_storage_id=account.id)
            service = self.runtime.service_factory(configured)
            self.runtime.settings_store.save(configured)
            self.use(configured, service)
        event('account_changed' if identifier else 'account_created', name=account_abbreviation(account.id))
        return account.id

    def make_main(self, identifier):
        self.save(replace(self.runtime.config.with_account_settings(), main_account_id=identifier))

    def use_standard_profile(self, identifier):
        if MessageBox.question(self.window, AccountsTexts.tr("Assign default profile"),
                               AccountsTexts.tr("Assign the default profile to this account? Then sign in to DSM again in the browser."),
                               MessageBox.StandardButton.Yes | MessageBox.StandardButton.No,
                               MessageBox.StandardButton.No) == MessageBox.StandardButton.Yes:
            self.save(replace(self.runtime.config.with_account_settings(),
                              browser_default_account_id=identifier))

    def remove(self, identifier):
        window = self.window
        current = self.runtime.config.with_account_settings()
        remaining = tuple(account for account in current.accounts if account.id != identifier)
        if not remaining:
            raise ConfigurationError(AccountsTexts.tr("The last NAS account cannot be removed."))
        self.check_removal()
        if MessageBox.question(window, AccountsTexts.tr("Remove account"),
                               AccountsTexts.tr("Delete this account’s saved sign-in, history, cache and in-app browser profiles?"),
                               MessageBox.StandardButton.Yes | MessageBox.StandardButton.No,
                               MessageBox.StandardButton.No) != MessageBox.StandardButton.Yes:
            return False
        return self.remove_accounts(current, {identifier}, remaining)

    def check_removal(self):
        window = self.window
        audit = window._dialogs.pdf_audit_dialog
        if window.transfers.busy or (audit is not None and audit.worker) or self.block_pending_action():
            raise ConfigurationError(AccountsTexts.tr("Finish transfers, OCR and connection actions before removing the account."))

    def remove_nas(self, address, parent=None):
        current = self.runtime.config.with_account_settings()
        accounts = tuple(account for account in current.accounts if account.dsm_url == address)
        if not accounts:
            return False
        remaining = tuple(account for account in current.accounts if account.dsm_url != address)
        if not remaining:
            raise ConfigurationError(AccountsTexts.tr("The last NAS cannot be removed."))
        self.check_removal()
        removed = {account.id for account in accounts}
        dialog = DecisionDialog(AccountsTexts.tr("Remove NAS"),
            AccountsTexts.tr("The NAS and the saved data for these accounts will be removed:\n%1").replace("%1", "\n".join(account.name for account in accounts)), parent or self.window, accept=AccountsTexts.tr("Remove NAS"))
        main = current.main_account_id
        if main in removed:
            replacement = dialog.section(AccountsTexts.tr("New primary account"))
            replacement.choice('main', [(account.id, account.name, (), ()) for account in remaining])
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if accepted and main in removed:
            main = dialog.values()['main']
        dialog.deleteLater()
        if not accepted:
            return False
        # Account actions can finish while the modal confirmation is open.
        if self.runtime.config.with_account_settings() != current:
            raise ConfigurationError(AccountsTexts.tr("The accounts have changed. Check the selection again."))
        self.check_removal()
        return self.remove_accounts(current, removed, remaining, main=main)

    def remove_accounts(self, current, identifiers, remaining, *, main=None):
        window = self.window
        if window.search_flow_part.search_running():
            window.search_flow_part.cancel_search()
        if identifiers.intersection(self.runtime.search_account_ids):
            self.runtime.account_search = None
            self.runtime.search_account_ids = ()
            self.window.filters.set_search_accounts(())
            window.model.clear()
            window.clear_preview()
            window.total.setText(AccountsTexts.tr("0 results"))
        for account in current.accounts:
            if account.id in identifiers:
                self.clear_account_data(current, account.id)

        main = main or (remaining[0].id if current.main_account_id in identifiers else current.main_account_id)
        changed = replace(current, accounts=remaining, main_account_id=main,
                          browser_default_account_id=main if current.browser_default_account_id in identifiers
                          else current.browser_default_account_id)
        if current.account_id in identifiers:
            target = self.runtime.service_for_account(main)
            account = next(item for item in remaining if item.id == main)
            changed = replace(changed, active_account_id=main, **account.settings()).with_account_settings()
            self.runtime.settings_store.save(changed)
            self.use(changed, target)
        else:
            self.save(changed)
        locations = getattr(window, 'network_location', None)
        if locations is not None:
            retained = {account.dsm_url for account in remaining}
            for address in {account.dsm_url for account in current.accounts} - retained:
                locations.measurements.pop(address, None)
            locations.refresh_button()
        return True

    def clear_account_data(self, current, identifier):
        from ...data_migration import local_path
        from ...drive.browser_profiles import delete_profiles

        window = self.window
        window.tiles.cancel_account(identifier)
        service = self.runtime.service_for_account(identifier)
        account_dir = local_path(self.runtime.settings_store.account_data(current.for_account(identifier)))
        if hasattr(service, 'storage'):
            from ...downloads import entry_version
            store = service.storage()
            for entry in store.entries(verify=False):
                if not store.remove(entry['key'], expected_generation=entry_version(entry), verify_legacy=False):
                    raise ConfigurationError(AccountsTexts.tr("A cache entry is in use. Remove the account later."))
        delete_profiles(self.runtime.settings_store.path.parent / 'browser-profiles', identifier)
        vault = service.vault()
        vault.invalidate_session()
        vault.forget_device()
        if account_dir.is_dir():
            shutil.rmtree(account_dir)
        window.tiles.cache.remove_account(identifier)

        self.runtime.account_services.pop(identifier, None)
        with window.transfers.source_lock:
            history = {key for key, (_, source) in window.transfers.source_hits.items() if source is service}
        window.transfers.manager.forget(row.identifier for row in window.transfers.manager.snapshots()
                                        if row.key in history)
        from ...diagnostics import event
        event('account_removed', name=account_abbreviation(identifier))
