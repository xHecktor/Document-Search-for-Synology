"""Draft storage mappings for the selected NAS account."""
from ipaddress import ip_address
from urllib.parse import urlsplit

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt
from PySide6.QtWidgets import QAbstractItemView, QSizePolicy, QTableWidgetItem
from shiboken6 import isValid

from .kit import STATE_ROLE, Button, Choice, Form, Hint, KitDelegate, Section, TableWidget, icons
from .settings_structure import fit_table_rows


class StorageAccountsTexts(QObject):
    pass


def nas_name(address):
    return urlsplit(address).hostname or address


def short_path(path):
    """``C:\\Users\\<user>\\SynologyDrive`` with the user shortened to "…" as in draft 0451d; full path in the tooltip."""
    parts = [part for part in path.replace('/', '\\').split('\\') if part]
    return path if len(parts) <= 3 else '\\'.join((parts[0], parts[1], '…', parts[-1]))


def private_name(name):
    try:
        return ip_address(name).is_private
    except ValueError:
        return name.endswith(('.local', '.lan')) or '.' not in name


class AccessTableFit(QObject):
    """Spaltenbreiten und Tabellenhöhe der Windows-Tabelle beim Größenwechsel, vor dem Zeichnen."""

    def __init__(self, table):
        super().__init__(table)
        self.table = table
        table.installEventFilter(self)
        table.horizontalScrollBar().rangeChanged.connect(lambda *_: fit_table_rows(table, 6))

    def eventFilter(self, watched, event):
        if watched is self.table and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            layout = getattr(watched, 'column_layout', None)
            columns = layout() if callable(layout) else None
            if columns is not None and columns.pending and not columns.user_sized:
                columns.fit()
            fit_table_rows(watched, 6)
        return False


class HeightForWidthFloor(QObject):
    """Mindesthöhe eines Abschnitts = Höhe bei seiner Breite.

    Teil M2: ``Section`` begrenzt senkrecht auf die Vorschlagshöhe. In schmalen
    Fenstern bricht die Knopfzeile der Zuordnungen um (Höhe bei Breite über der
    Vorschlagshöhe); die zweite Zeile wurde abgeschnitten und darunter blieb
    leerer Bildlauf (0421: 41 px mit Abnahmeschriften).
    """

    def __init__(self, section):
        super().__init__(section)
        self.section = section
        section.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched is self.section and event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            width = watched.width()
            height = watched.heightForWidth(width) if width > 0 and watched.hasHeightForWidth() else -1
            if height > 0 and height != watched.minimumHeight():
                watched.setMinimumHeight(height)
        return False


class StorageAccounts:
    def __init__(self, dialog, layout, mappings_card):
        self.dialog = dialog
        self.config = dialog.config
        self.identifier = ''
        self.drafts = {}
        self.mappings_card = mappings_card
        self.windows_bindings = {}
        # Teil M1: Servername → Konto-ID (oder None = unbekannt) je NAS-Adresse.
        self.smb_owners = {}
        section = Section(StorageAccountsTexts.tr("Storage locations"))
        form = section.add(Form())
        self.choice = Choice()
        self.choice.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        form.add_row(StorageAccountsTexts.tr("Account"), self.choice,
                     help_text=StorageAccountsTexts.tr("Assigns a Windows target to NAS folders of this account. Paths apply per account. “/home” is a different folder for every user."))
        layout.insertWidget(0, section)
        # Teil M2 (Entwurf 0451d, Fenster 1, Marke 2): Windows-Anmeldungen für alle
        # Konten dieser NAS; ersetzt Hinweiskasten und „Andere Konten auf …“.
        self.access = Section(StorageAccountsTexts.tr("Windows sign-ins"), summary=StorageAccountsTexts.tr("applies to all accounts of this NAS"), summary_always=True)
        # Runde nach 0460g (5d, Entwurf 0451e D): auswählbar wie die Zuordnungen, Knöpfe unter der Liste.
        self.access_table = TableWidget(0, 4, fill=0, key='settings-storage-access', caps={1: 140, 2: 140, 3: 400})  # 0461b (10): Zustand ganz lesbar
        self.access_table.setHorizontalHeaderLabels((StorageAccountsTexts.tr("Route"), StorageAccountsTexts.tr("Account"), StorageAccountsTexts.tr("Drives"), StorageAccountsTexts.tr("State")))
        self.access_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.access_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.access_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.access_table.setItemDelegateForColumn(3, KitDelegate(self.access_table))
        self.access_rows = []
        self.access.add(self.access_table)
        # Höhe mit Bildlaufleiste vor dem ersten Bild festlegen (sonst verschob sich
        # „Zuordnungen von …“ nach dem ersten Bild, wenn die Spalten erst danach standen).
        self.access_fit = AccessTableFit(self.access_table)
        self.mappings_floor = HeightForWidthFloor(mappings_card)
        from PySide6.QtWidgets import QWidget
        from .flow_layout import FlowLayout
        buttons = QWidget()
        row = FlowLayout(buttons, spacing=4)
        # Alle ohne Hervorhebung wie bei den Zuordnungen; Hauptknopf der Seite bleibt „Speichern“.
        self.access_connect = Button(StorageAccountsTexts.tr("Connect"))
        self.access_connect.clicked.connect(self.connect_selected)
        self.access_logout = Button(StorageAccountsTexts.tr("Sign out …"))
        self.access_logout.clicked.connect(self.logout_selected)
        manage = Button(StorageAccountsTexts.tr("Manage network shares …"))
        manage.clicked.connect(self.manage_selected)
        self.access_manage = manage
        for button in (self.access_connect, self.access_logout, manage):
            row.addWidget(button)
        self.access.add(buttons)
        self.access_note = Hint(StorageAccountsTexts.tr("Windows allows only one sign-in per name; every account needs its own name of the same NAS."))
        self.access_note.setWordWrap(True)
        self.access.add(self.access_note)
        self.access_table.itemSelectionChanged.connect(self.update_access_buttons)
        dialog.network_shares_button.hide()
        dialog.network_shares_button = manage
        layout.insertWidget(1, self.access)
        dialog.mappings.model().rowsInserted.connect(self.update_empty)
        dialog.mappings.model().rowsRemoved.connect(self.update_empty)
        dialog.mappings.model().modelReset.connect(self.update_empty)
        dialog.mappings.horizontalScrollBar().rangeChanged.connect(self.update_empty)
        self.choice.currentIndexChanged.connect(self.select)
        dialog.finished.connect(self.discard_drafts)
        self.reload(dialog.config)

    def reload(self, config):
        config = config.with_account_settings()
        if config.accounts != self.config.with_account_settings().accounts:
            self.windows_bindings.clear()
        # Teil M3: Entwürfe aller Konten bleiben bis Speichern oder Abbrechen
        # erhalten; ``reload_values`` (z. B. nach Netzwerkfreigaben) verwarf sie.
        if self.identifier:
            self.drafts[self.identifier] = self.dialog.storage_values()
        known = {account.id for account in config.accounts}
        self.drafts = {key: value for key, value in self.drafts.items() if key in known}
        keep = self.identifier if self.identifier in known and self.drafts else ''
        self.config = config
        self.identifier = ''
        with QSignalBlocker(self.choice):
            self.choice.clear()
            for account in self.config.accounts:
                nas = urlsplit(account.dsm_url).hostname or account.dsm_url
                #: %1 is the account's display name, %2 the NAS host name.
                label = StorageAccountsTexts.tr("%1 · %2").replace('%2', nas).replace('%1', account.name)
                self.choice.addItem(icons.account_dot(account.color, self.choice), label, account.id)
            self.choice.setCurrentIndex(self.choice.findData(keep or self.config.account_id))
        self.load(keep or self.config.account_id)

    def discard_drafts(self, *_):
        """Speichern oder Abbrechen beendet alle Entwürfe."""
        self.drafts.clear()

    def saved_values(self, identifier):
        account = next((item for item in self.config.accounts if item.id == identifier), None)
        return (self.config.for_account(identifier) if account else self.config).to_settings()

    def unsaved(self):
        """``[(Kontoname, Anzahl geänderter Zuordnungen)]`` für die Fußzeile."""
        records = dict(self.drafts)
        if self.identifier:
            records[self.identifier] = self.dialog.storage_values()
        result = []
        for account in self.config.accounts:
            draft = records.get(account.id)
            if draft is None:
                continue
            saved = self.saved_values(account.id)
            rows = lambda values: {(kind, row['share_prefix'], row['windows_root'])
                                   for kind in ('local_mappings', 'smb_mappings') for row in values.get(kind, ())}
            before, after = rows(saved), rows(draft)
            changed = len({prefix for _, prefix, _ in before ^ after})
            if changed:
                result.append((account.name, changed))
        return result

    def load(self, identifier):
        self.identifier = identifier
        account = next((item for item in self.config.accounts if item.id == identifier), None)
        selected = self.config.for_account(identifier) if account else self.config
        values = self.drafts.get(identifier, selected.to_settings())
        dialog = self.dialog
        with QSignalBlocker(dialog.mappings):
            dialog.mappings.setRowCount(0)
            dialog._probe_inputs.clear()
            dialog.inventory_snapshot = None
            for kind, field in (('Lokal', 'local_mappings'), ('SMB', 'smb_mappings')):
                for mapping in values[field]:
                    dialog.add_mapping(mapping['share_prefix'], mapping['windows_root'], kind)
        dialog.storage_error.hide()
        name = account.name if account else (selected.username or StorageAccountsTexts.tr("this account"))
        #: %1 is the account's display name.
        self.mappings_card.set_title(StorageAccountsTexts.tr("Assignments of %1").replace('%1', name))
        self.update_empty()
        self.present_access(account)
        dialog.update_dirty()

    def update_empty(self, *_):
        table = self.dialog.mappings
        if not isValid(table):
            return
        fit_table_rows(table, 8)

    def set_smb_owners(self, owners):
        account = next((item for item in self.config.accounts if item.id == self.identifier), None)
        address = account.dsm_url if account else self.config.dsm_url
        self.smb_owners[address] = dict(owners)

    def owner_of(self, address, server):
        """Konto (Account) der Anmeldung über ``server`` oder ``None`` (unbekannt)."""
        owner = self.smb_owners.get(address, {}).get(server.casefold())
        return next((item for item in self.config.accounts if item.id == owner), None) if owner else None

    def set_windows_bindings(self, bindings):
        account = next((item for item in self.config.accounts if item.id == self.identifier), None)
        if account is not None:
            self.windows_bindings[account.dsm_url] = bindings
            self.present_access(account)

    def nas_accounts(self, address):
        return [item for item in self.config.accounts if item.dsm_url == address]

    def present_access(self, account):
        """Tabelle des Windows-Blocks: Drive Client und je Servername eine Zeile."""
        from ..drive.account_bindings import Bindings
        from ..drive.windows_shares import known_servers, server_of

        address = account.dsm_url if account else self.config.dsm_url
        accounts = self.nas_accounts(address)
        bindings = self.windows_bindings.get(address, Bindings())
        by_user = {item.username.casefold(): item for item in accounts}
        #: %1 is the NAS host name.
        self.access.set_title(StorageAccountsTexts.tr("Windows sign-ins at %1").replace('%1', nas_name(address)))
        config = self.config.for_account(account.id) if account else self.config
        aliases = set(bindings.known_servers) | {nas_name(address).casefold(), *map(str.casefold, config.network_servers)}
        connections = [row for row in getattr(self.dialog, 'windows_connections', ()) or ()
                       if server_of(row.remote) in aliases]
        servers = sorted({server_of(row.remote) for row in connections} | aliases,
                         key=lambda name: (name != nas_name(address).casefold(), name))
        owners = self.smb_owners.get(address, {})
        named = {owner for owner in owners.values() if owner}
        from ..drive import share_autoconnect as autoconnect

        rows = []
        drive_account = by_user.get(bindings.drive_user.casefold()) if bindings.drive_user else None
        folder = next((task.sync_folder for task in bindings.drive_tasks), '')
        #: %1 is the local Synology Drive folder.
        folder_text = lambda path: StorageAccountsTexts.tr("Folder: %1").replace('%1', path)
        rows.append(dict(kind='drive', way='Synology Drive Client', owner=drive_account,
                         label=bindings.drive_user or '–', letters='–',
                         state=(folder_text(short_path(folder)) if folder else StorageAccountsTexts.tr("not detected"), 'neutral'),
                         tooltip=folder_text(folder) if folder else ''))
        for server in servers:
            own = [row for row in connections if server_of(row.remote) == server]
            letters = ', '.join(sorted({row.local for row in own if row.local})) or '–'
            connected = any(row.connected for row in own)
            owner = next((item for item in accounts if item.id == owners.get(server)), None)
            entry = dict(kind='share', way=f'\\\\{server}', server=server, owner=owner, letters=letters,
                         connections=own, connected=connected, tooltip='')
            if own:
                entry['label'] = owner.name if owner else StorageAccountsTexts.tr("unknown")
                entry['placeholder'] = owner is None
                if connected:
                    entry['state'] = (StorageAccountsTexts.tr("connected"), 'ready')
                else:
                    # Counts instead of listing (draft 0451e D): how many connections are connected at start.
                    starting = len(autoconnect.targets(self.config, own))
                    #: %1 counts the connections connected at start, %2 all connections of this name.
                    entry['state'] = (StorageAccountsTexts.tr("not connected · %1 of %2 at start").replace('%2', str(len(own)))
                                      .replace('%1', str(starting)) if starting
                                      else StorageAccountsTexts.tr("not connected · none at start"), 'error')
                    entry['tooltip'] = StorageAccountsTexts.tr("The account is unknown until the sign-in is connected.")
            else:
                entry.update(kind='free', label=StorageAccountsTexts.tr("free"), placeholder=True,
                             state=(StorageAccountsTexts.tr("home network only") if private_name(server) else StorageAccountsTexts.tr("free"), 'neutral'),
                             missing=next((item for item in accounts if item.id not in named), None))
            rows.append(entry)
        table = self.access_table
        selected = self.selected_access()
        chosen = selected['way'] if selected else ''
        with QSignalBlocker(table):
            table.setRowCount(len(rows))
            for index, entry in enumerate(rows):
                way_item = QTableWidgetItem(entry['way'])
                #: %1 is a server name such as \\\\nas.example.
                way_item.setToolTip(StorageAccountsTexts.tr("Network share %1").replace('%1', entry['way']) if entry['kind'] != 'drive'
                                    else entry['way'])
                table.setItem(index, 0, way_item)
                owner = entry['owner']
                item = QTableWidgetItem(owner.name if owner else entry['label'])
                if owner is not None:
                    item.setIcon(icons.account_dot(owner.color, table))
                elif entry.get('placeholder'):
                    item.setForeground(table.palette().placeholderText())
                if entry['tooltip'] and entry['kind'] == 'share':
                    item.setToolTip(entry['tooltip'])
                table.setItem(index, 1, item)
                letters = QTableWidgetItem(entry['letters'])
                letters.setToolTip(entry['letters'])
                table.setItem(index, 2, letters)
                state, tone = entry['state']
                state_item = QTableWidgetItem(state)
                state_item.setData(STATE_ROLE, tone)
                if entry['kind'] == 'drive' and entry['tooltip']:
                    state_item.setToolTip(entry['tooltip'])
                table.setItem(index, 3, state_item)
            self.access_rows = rows
            table.clearSelection()
            match = next((index for index, entry in enumerate(rows) if entry['way'] == chosen), -1)
            if match >= 0:
                table.selectRow(match)
        fit_table_rows(table, 6)
        # Round after 0461b (10): measure the columns again after filling. The kit measures non-fill columns
        # only on structure changes or through schedule(); until 5d the button column did this, afterwards
        # "Account" and "State" kept their width from before filling ("not conne…").
        layout = getattr(table, 'column_layout', None)
        if callable(layout) and layout() is not None:
            layout().schedule()
        self.update_access_buttons()

    def selected_access(self):
        rows = getattr(self, 'access_rows', [])
        selection = self.access_table.selectionModel()
        picked = selection.selectedRows() if selection is not None else []
        index = picked[0].row() if picked else -1
        return rows[index] if 0 <= index < len(rows) else None

    def update_access_buttons(self, *_):
        """Knöpfe unter den Anmeldungen wirken auf die gewählte Zeile (Entwurf 0451e D, Marke 6)."""
        from .theme import set_enabled

        entry = self.selected_access()
        kind = entry['kind'] if entry else ''
        missing = entry.get('missing') if entry else None
        #: %1 is the display name of the account without a sign-in.
        self.access_connect.setText(StorageAccountsTexts.tr("Connect for %1 …").replace('%1', missing.name) if kind == 'free' and missing
                                    else StorageAccountsTexts.tr("Connect"))
        if kind == 'free':
            set_enabled(self.access_connect, missing is not None, StorageAccountsTexts.tr("Every account of this NAS is already signed in."))
        else:
            set_enabled(self.access_connect, kind == 'share' and not entry['connected'],
                        StorageAccountsTexts.tr("Select a sign-in that is not connected first."))
        set_enabled(self.access_logout, kind == 'share',
                    StorageAccountsTexts.tr("The Drive Client signs out in its own program.") if kind == 'drive' else
                    StorageAccountsTexts.tr("Select a sign-in through a network share first."))

    def access_buttons_for(self, index):
        """Select row ``index`` and report the buttons below as ``{key: enabled}`` (Testlauf).

        Keys: ``connect``, ``connect_for`` (connect for the account without a sign-in), ``logout``, ``manage``.
        """
        self.access_table.selectRow(index)
        entry = self.selected_access()
        connect = 'connect_for' if entry and entry['kind'] == 'free' and entry.get('missing') else 'connect'
        return {connect: self.access_connect.isEnabled(), 'logout': self.access_logout.isEnabled(),
                'manage': self.access_manage.isEnabled()}

    def connect_selected(self):
        entry = self.selected_access()
        if entry is None:
            return False
        if entry['kind'] == 'free':
            if entry.get('missing') is not None:
                self.open_shares(entry['missing'].id, entry['server'])
            return True
        if entry['kind'] != 'share' or entry['connected']:
            return False
        return self.connect_quietly(entry['server'], [row for row in entry['connections'] if not row.connected])

    def connect_quietly(self, server, connections):
        """„Verbinden“: gespeicherte Verbindungen ohne Abfrage herstellen, mit dem Kennwort des Kontos.

        Runde nach 0461b (6a): wie Programmstart und „Netzwerkfreigaben“ Benutzer und Kennwort des
        Kontos, dem die Verbindung gehört (Haken bzw. Zuordnung), aus dem Schlüsselbund. Ohne Kennwort
        kein Aufruf, Meldung wie Teil P3.
        """
        from ..drive import share_autoconnect as autoconnect
        from .. import diagnostics
        from .deferred import submit

        backend = self.share_backend()
        config = self.config
        passwords = self.share_passwords()

        def work(event):
            results = []
            for row in connections:
                username, password = autoconnect.credentials_for(config, row, passwords)
                value = autoconnect.connect_quietly(backend, row, username, password=password, source='knopf',
                                                    record=diagnostics.event)
                value['konto'] = getattr(autoconnect.account_for(config, row), 'name', '') or username
                results.append(value)
            return results

        def done(results):
            failed = [item for item in results if item['ergebnis'] == 'fehlgeschlagen']
            missing = [item for item in results if item['ergebnis'] == 'ohne_kennwort']
            if missing:
                # Runde nach 0461b (12): beide Wege gescheitert, beide Abhilfen nennen.
                from ..drive.windows_shares import missing_credentials_text
                text = missing_credentials_text(server, missing[0]['konto'])
            elif failed:
                failure = next((autoconnect.failure_for(row.remote, row.local) for row in connections
                                if autoconnect.failure_for(row.remote, row.local)), None)
                #: %1 is the server name, %2 the reason.
                text = StorageAccountsTexts.tr("%1: %2").replace('%2', autoconnect.failure_text(failure) if failure
                                             else StorageAccountsTexts.tr("Connecting failed")).replace('%1', server)
            else:
                text = ''
            self.dialog.storage_error.set_text(kind='error', text=text)
            self.dialog.storage_error.setVisible(bool(text))
            if any(item['ergebnis'] == 'verbunden' for item in results):
                from .share_autostart import connected
                connected(self.dialog.parentWidget())
            self.read_windows()

        submit(self.dialog, 'share_autoconnect', work, done,
               lambda text: self.dialog.storage_error.set_text(kind='error', text=str(text)))
        return True

    def share_passwords(self):
        """Kennwörter je Konto aus dem Schlüsselbund (Hauptfenster); im Testlauf erzeugt."""
        injected = getattr(self.dialog, 'share_passwords', None)
        if injected is not None:
            return injected
        owner = self.dialog.parentWidget()
        if owner is None or not hasattr(owner, '_runtime'):
            return None
        from .share_autostart import account_passwords
        return account_passwords(owner, self.config)

    def share_backend(self):
        backend = getattr(self.dialog, 'share_backend', None)
        if backend is None:
            from ..drive.windows_shares import WindowsShares
            backend = WindowsShares()
        return backend

    def read_windows(self):
        owner_window = self.dialog.parentWidget()
        if owner_window is not None and hasattr(owner_window, 'storage'):
            owner_window.storage.read_windows()

    def logout_selected(self):
        entry = self.selected_access()
        if entry is None or entry['kind'] != 'share':
            return False
        return self.disconnect(entry['server'], entry['owner'], entry['letters'], entry['connections'])

    def manage_selected(self):
        entry = self.selected_access()
        server = entry.get('server', '') if entry else ''
        account = entry.get('missing') if entry and entry['kind'] == 'free' else None
        self.open_shares(account.id if account is not None else self.identifier, server)

    def disconnect(self, server, owner, letters, connections):
        """„Abmelden …“ (bisher „Trennen …“): entfernt alle Verbindungen dieses Namens aus Windows."""
        from .message_dialog import MessageDialog, StandardButton
        from PySide6.QtWidgets import QDialog

        current = next((item for item in self.config.accounts if item.id == self.identifier), None)
        target = owner.name if owner else StorageAccountsTexts.tr("An unknown account")
        #: %1 is an account name (or "An unknown account"), %2 its drive letters.
        loses = (StorageAccountsTexts.tr(" %1 loses %2.").replace('%2', letters) if letters != '–'
                 else StorageAccountsTexts.tr(" %1 loses the sign-in.")).replace('%1', target)
        #: %1 is a server name.
        text = (StorageAccountsTexts.tr("All connections through \\\\%1 are removed from Windows and not connected again at the next start. Files on the NAS stay unchanged.").replace('%1', server)
                + (loses if owner is None or current is None or owner.id != current.id else
                   #: %1 lists the affected drive letters.
                   StorageAccountsTexts.tr(" Affected: %1.").replace('%1', letters) if letters != '–' else ''))
        dialog = MessageDialog(self.dialog, StorageAccountsTexts.tr("Sign out of Windows sign-in"), text,
                               StandardButton.Yes | StandardButton.Cancel, StandardButton.Cancel,
                               captions={StandardButton.Yes: StorageAccountsTexts.tr("Sign out")})
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.chosen != StandardButton.Yes:
            return False
        backend = self.share_backend()
        from .deferred import submit

        def work(event):
            for connection in connections:
                backend.disconnect(connection)
            return server

        def done(_):
            self.read_windows()

        submit(self.dialog, 'share_disconnect', work, done, lambda text: self.dialog.storage_error.set_text(kind='error', text=str(text)))
        return True

    def open_shares(self, identifier, server=''):
        """Netzwerkfreigaben für ein Konto öffnen, optional mit vorgewähltem Namen."""
        from .network_shares_dialog import NetworkSharesDialog

        dialog = NetworkSharesDialog(self.dialog, account_id=identifier or None, server=server or None)
        dialog.exec()
        dialog.deleteLater()

    def select(self, *_):
        target = self.choice.currentData()
        if not target or target == self.identifier:
            return
        if self.identifier:
            self.drafts[self.identifier] = self.dialog.storage_values()
        from .. import diagnostics
        diagnostics.event('storage_account_switch', drafts=len(self.drafts))
        self.load(target)
        account = next((item for item in self.config.accounts if item.id == target), None)
        self.dialog.set_account_loading(account.name if account else '')
        owner = self.dialog.parentWidget()
        if owner is not None and hasattr(owner, 'storage'):
            owner.storage.opened(self.dialog)
            if owner.storage.pending is None:
                self.dialog.set_account_loading('')
        else:
            self.dialog.set_account_loading('')

    def select_account(self, identifier):
        index = self.choice.findData(identifier)
        if index >= 0:
            self.choice.setCurrentIndex(index)

    def write_values(self, values):
        if not self.identifier:
            values.update(self.dialog.storage_values())
            return
        records = self.drafts.copy()
        records[self.identifier] = self.dialog.storage_values()
        values['network_shares'] = records[self.identifier]['network_shares']
        for row in values.get('accounts', ()):
            if (draft := records.get(row.get('account_storage_id'))) is not None:
                for field in ('local_mappings', 'smb_mappings'):
                    row[field] = draft[field]
        current = records.get(self.config.account_id)
        if current is not None:
            values.update({field: current[field] for field in ('local_mappings', 'smb_mappings')})
