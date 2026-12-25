"""Guided, explicit mapping. NAS and Windows names are never combined."""
from .deferred_dialog import DeferredContents
from .kit import Button, CheckBox, Choice, TextField
from .kit import Form, Banner, ScrollPane
from .dialog_kit import dialog_layout,StandardButtons

from .theme import set_enabled
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QDialog, QLayout, QVBoxLayout, QFileDialog, QDialogButtonBox
from document_search.ui.message_dialog import MessageBox

from ..drive.paths import PathMapping
from ..drive.inventory import path_available
from ..errors import SearchError

class MappingDialogTexts(QObject):
    pass


def incomplete_root():
    """Check messages from ``PathMapping`` are internal; the window shows this text."""
    #: The example is a drive letter with a folder.
    return MappingDialogTexts.tr("The Windows path is still incomplete. Choose a drive or network path, e.g. “W:\\Folder”.")


def drive_root(text):
    """Drive targets always with a backslash ("W:" → "W:\\")."""
    import re

    value = (text or '').strip()
    return value + '\\' if re.fullmatch(r'[A-Za-z]:', value) else value


class MappingDialog(DeferredContents,QDialog):
    from .latency import measured_open

    @measured_open('storage_location')
    def __init__(self,settings,prefix="",root="",kind="local"):
        super().__init__(settings)
        self.settings = settings
        window = settings.parent()
        base = getattr(settings,"storage_controller",None) or getattr(window, "storage", None)
        # Fixed to the account chosen on the Storage locations page, not the account the storage
        # controller currently reads from the registered settings window.
        from .account_scope import scoped
        self.controller = scoped(base, settings, window)
        self.identifier = None
        self.checked = False
        self._network_rows=getattr(settings,"windows_connections",());self._start=(prefix,root,kind);self._chosen_kind=None;self._manual_roots={}
        self.existing_row=None  # row of the settings page being edited; the test tool reads it
        self.setWindowTitle(MappingDialogTexts.tr("Edit storage location") if root else MappingDialogTexts.tr("Add storage location"))
        self.resize(1000,460)
        from .window_state import track_window
        track_window(self)
        self.connection_identifier=None
        self.connections_checked=0  # finished queries of the Windows connections (test plan 0460)
        # The contents arrive in steps below a loading hint; the window must not follow each of them.
        dialog_layout(self).setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._size_settled=False
        self.start_contents(self._build_contents(settings,prefix,root,kind))
        if self.controller is not None:
            self.controller.bindings_ready.connect(self.refresh_binding)

    _content_fields=frozenset(['account_tag', 'derived_note', 'browse_button', 'buttons', 'check_timer', 'connect_button', 'connection_identifier', 'connection_row', 'connection_state', 'derived_path', 'drive_row', 'kind', 'manual', 'network_row', 'note', 'notice', 'prefix', 'root', 'tree', 'windows_loading', 'windows_progress'])

    def _build_contents(self,settings,prefix="",root="",kind="local"):
        from .kit import Splitter,StatusLine,PathLabel
        from .nas_folder_tree import NasFolderTree
        from PySide6.QtWidgets import QWidget,QHBoxLayout
        from PySide6.QtCore import Qt,QTimer
        layout = self.layout()
        # The account is fixed and clearly shown, without a choice;
        # switching it here would change the page underneath.
        from .kit import AccountTag, Hint
        from .account_line import current_account
        from .settings_storage_accounts import nas_name
        account = current_account(settings)
        from ..config.settings import Config
        config = getattr(self.controller, 'config', None) or getattr(settings, 'config', None) or Config()
        self.account_tag = AccountTag(account.name if account else config.username,
                                      color=account.color if account else 'gray',
                                      nas=nas_name(account.dsm_url if account else config.dsm_url))
        account_row = QWidget()
        account_layout = QHBoxLayout(account_row)
        account_layout.setContentsMargins(0, 0, 0, 0)
        account_layout.addWidget(Hint(MappingDialogTexts.tr("For account")))
        account_layout.addSpacing(24)
        account_layout.addWidget(self.account_tag)
        account_layout.addWidget(Hint(MappingDialogTexts.tr("Change it on the Storage locations page")))
        account_layout.addStretch(1)
        layout.addWidget(account_row)
        split = Splitter(Qt.Orientation.Horizontal, key='mapping-dialog')
        layout.addWidget(split, 1)
        yield
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        yield
        split.addWidget(left)
        self.tree = NasFolderTree(settings, self.controller, prefix)
        self.tree.setMinimumHeight(8 * 32 + 32)
        yield
        left_layout.addWidget(self.tree, 1)
        from .kit import ProgressBar
        self.windows_loading = StatusLine(state='checking', word=MappingDialogTexts.tr("Reading Windows connections …"))
        yield
        self.windows_progress = ProgressBar()
        self.windows_progress.setRange(0, 0)
        left_layout.addWidget(self.windows_loading)
        yield
        left_layout.addWidget(self.windows_progress)
        for widget in (self.windows_loading, self.windows_progress):
            policy = widget.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            widget.setSizePolicy(policy)
        self.windows_loading.hide()
        yield
        self.windows_progress.hide()
        right = QWidget()
        right_layout = QVBoxLayout(right)
        yield
        right_layout.setContentsMargins(0, 0, 0, 0)
        split.addWidget(ScrollPane(right, surface='window', horizontal=True))
        split.setSizes([400, 650])
        yield
        form = Form(label_width=160)
        right_layout.addWidget(form)
        self.prefix = TextField(prefix)
        yield
        self.prefix.setReadOnly(True)
        form.add_row(MappingDialogTexts.tr("NAS folder"), self.prefix)
        # The data values 'local' and 'SMB' are stored keys, not display texts.
        kinds = [(MappingDialogTexts.tr("Synology Drive"), 'local'), (MappingDialogTexts.tr("Network share"), 'SMB')]
        self.kind = Choice(kinds)
        yield
        self.kind.setCurrentIndex(1 if kind == 'SMB' else 0)
        form.add_row(MappingDialogTexts.tr("Access type"), self.kind)
        self.connection_state = StatusLine(state='neutral', word=MappingDialogTexts.tr("Not checked"))
        yield
        self.connect_button = Button(MappingDialogTexts.tr("Connect …"))
        self.connect_button.clicked.connect(lambda: self.connect_direct() if self.kind.currentData() == 'SMB'
                                            and not self._candidates['SMB'][0] else self.browse_windows())
        self.connection_row = form.add_row(MappingDialogTexts.tr("Windows connection"), self.connection_state, self.connect_button)
        yield
        self.root = TextField(root)
        self.derived_path = PathLabel(root, wrap=True)
        browse = Button(MappingDialogTexts.tr("Choose folder …"))
        yield
        browse.clicked.connect(self.browse_windows)
        self.drive_row = form.add_row(MappingDialogTexts.tr("Windows path"), self.root, browse)
        from .kit import Hint as _Hint
        self.derived_note = _Hint('')
        # Longer translations wrap beside the path instead of being cut off.
        self.derived_note.setWordWrap(True)
        self.network_row = form.add_row(MappingDialogTexts.tr("Windows path"), self.derived_path, self.derived_note)
        yield
        self.notice = Banner(kind='info', text='')
        self.note = self.notice.text
        self.notice.hide()
        yield
        right_layout.addWidget(self.notice)
        self.manual = CheckBox(MappingDialogTexts.tr("Apply without a successful check"))
        self.manual.toggled.connect(self.update_apply)
        yield
        right_layout.addWidget(self.manual)
        right_layout.addStretch()
        self.tree.path_changed.connect(self.prefix.setText)
        yield
        self.connection_identifier = None
        self.buttons = StandardButtons(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Apply)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setText(MappingDialogTexts.tr("Apply"))
        yield
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(MappingDialogTexts.tr("Cancel"))
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.apply)
        self.buttons.rejected.connect(self.reject)
        yield
        layout.addWidget(self.buttons)
        self.check_timer = QTimer(self)
        yield
        self.check_timer.setSingleShot(True)
        self.check_timer.setInterval(400)
        self.check_timer.timeout.connect(self.check)
        yield
        self.prefix.textChanged.connect(self.invalidate)
        self.root.textChanged.connect(self.invalidate)
        self.kind.currentIndexChanged.connect(self.change_kind)
        yield
        self.browse_button = browse
        self.prefix.textChanged.connect(self.prefix_changed)
        self.root.textEdited.connect(lambda text: self._manual_roots.update({self.kind.currentData(): text}))
        yield
        self.prefill()
        self.refresh_connection()
        self.update_apply()
        yield
        if root and prefix:
            self.check_timer.start()
        self.fit_content()
        yield

    def advance_contents(self):
        complete=super().advance_contents()
        if complete and not self._size_settled:
            # Once, after the hint is gone: the only change of size after showing.
            self._size_settled=True
            self.layout().activate()
            self.setMinimumSize(self.layout().totalMinimumSize())
        return complete

    def account_server(self):
        """Name of the NAS for this account (Windows block of the Storage locations page): its own, else a free one."""
        from .account_line import storage_accounts
        from .settings_storage_accounts import nas_name
        from ..drive.windows_shares import server_of
        from ..config.settings import Config
        config = getattr(self.controller, 'config', None) or getattr(self.settings, 'config', None) or Config()
        accounts = storage_accounts(self.settings)
        owners = getattr(self, 'owners', None) or (next((value for key, value in accounts.smb_owners.items()
                                                          if key.rstrip('/') == config.dsm_url.rstrip('/')), {})
                                                    if accounts is not None else {})
        own = sorted(server for server, owner in owners.items() if owner == config.account_id)
        if own:
            return own[0]
        used = {server_of(row.remote) for row in self._network_rows} | set(owners)
        names = [nas_name(config.dsm_url).casefold(), *map(str.casefold, config.network_servers)]
        return next((name for name in names if name not in used), names[0])

    def show_derived(self):
        """Windows path; without a connection the path through this account's name."""
        root=self.root.text()
        self.derived_path.set_path(root or (self.account_remote() if self.kind.currentData()=='SMB' else ''))

    def account_remote(self):
        prefix = self.prefix.text().strip().strip('/')
        return '\\\\' + self.account_server() + ('\\' + prefix.replace('/', '\\') if prefix else '')

    def connect_direct(self):
        """Connect (drive Y:) directly in the dialog through ``connect_as_account``."""
        if not self.controller or not self.prefix.text().strip():
            return
        from ..drive.windows_shares import WindowsShares, connect_as_account, share_root
        from .account_line import foreign_users
        backend = getattr(self.settings, 'share_backend', None) or WindowsShares()
        remote = self.account_remote()
        letter = getattr(self, '_free_letter', '') or ''
        config = self.controller.config
        service = self.controller.service
        bound = foreign_users(self.settings, config)
        alternatives = tuple(config.network_servers)
        owner = int(self.winId())

        def operation(event):
            try:
                password = service.vault().password()
            except (SearchError, OSError, AttributeError):
                password = None
            target, note = connect_as_account(backend, share_root(remote), letter, owner=owner, username=config.username,
                                              password=password, alternatives=alternatives, bound=bound)
            return target + remote[len(share_root(remote)):], letter, note

        self.connect_button.setEnabled(False)
        self.connection_state.set_state('checking', MappingDialogTexts.tr("Connecting …"))
        self.connection_identifier = self.controller.run('mapping_connect', operation, self)

    def foreign(self):
        from .account_line import foreign_users
        config = getattr(self.controller, "config", None) or getattr(self.settings, "config", None)
        if config is None:return {}
        owners = getattr(self, 'owners', None)
        if owners:
            # The window's own home comparison (server name → account).
            names = self.account_names()
            return {server: names.get(owner, owner) for server, owner in owners.items()
                    if owner and owner != config.account_id}
        return foreign_users(self.settings, config)

    def account_names(self):
        from .account_line import storage_accounts
        accounts = storage_accounts(self.settings)
        source = accounts.config.accounts if accounts is not None else ()
        if not source:
            window = getattr(self.controller, 'window', None)
            config = getattr(window, 'config', None)
            source = config.with_account_settings().accounts if config is not None else ()
        return {item.id: item.name for item in source}

    def own_rows(self, rows):
        from ..drive.windows_shares import server_of
        foreign = self.foreign()
        return tuple(row for row in rows if server_of(row.remote) not in foreign)

    def fit_content(self):
        # Contents scroll after showing. Folder selections never resize the window.
        if self.__dict__.get('_shown'):return
        self.layout().activate()
        self.resize(self.width(),min(460,self.screen().availableGeometry().height()-24))

    def showEvent(self,event):
        self._shown=True
        super().showEvent(event)

    def set_note(self,text):
        self.notice.set_text(kind='info', text=text);self.notice.setVisible(bool(text));self.fit_content()

    def sync_kind(self):
        network=self.kind.currentData()=='SMB'
        empty=not any(target for target,display in getattr(self,'_candidates',{}).values())
        self.root.setReadOnly(network)
        self.drive_row.set_visible(not network);self.network_row.set_visible(network);self.connection_row.set_visible(network or empty)
        self.show_derived();self.fit_content()

    def prefix_changed(self,*_):
        self._chosen_kind=None;self._manual_roots.clear();self.manual.setChecked(False);self.prefill();self.refresh_connection()

    def refresh_binding(self, scope):
        config = self.controller.config
        if scope == (config.dsm_url, config.username) and self.isVisible():
            self.prefill()

    def prefill(self):
        from ..drive.mapping_candidates import candidates
        from ..config.settings import Config
        config = self.controller.config if self.controller is not None else getattr(self.settings, 'config', Config())
        local=list(config.local_mappings);exact=self.existing_row=None
        for row,(nas,root,kind) in enumerate(self.listed_mappings()):
            if nas==self.prefix.text() and root:exact=(root,kind);self.existing_row=row
            if kind=='local' and root:
                try:local.append(PathMapping(nas,root))
                except SearchError:pass
        self._candidates=candidates(self.prefix.text(),local,self.settings.__dict__.get('local_locations',()),self.own_rows(self._network_rows))
        editing=exact or (self._start[0]==self.prefix.text() and self._start[1])
        self.setWindowTitle(MappingDialogTexts.tr("Edit storage location") if editing else MappingDialogTexts.tr("Add storage location"))
        other_drive_user=self.other_drive_user(config)
        selected='SMB' if other_drive_user else self.preferred_kind(exact,editing)
        self.show_kinds(selected,other_drive_user)
        target=self._manual_roots.get(selected,self._candidates[selected][0])
        if exact and selected==exact[1]:target=exact[0]
        elif editing and not exact and selected==self._start[2]:target=self._start[1]
        self.root.setText(drive_root(target));self.sync_kind()
        self.show_connection()
        self.fit_content()

    def listed_mappings(self):
        """(NAS path, Windows path, kind) of the rows on the settings page."""
        table=self.settings.__dict__.get('mappings')
        if table is None:return
        for row in range(table.rowCount()):
            yield table.item(row,0).text(),self.settings.mapping_root(row),self.settings.mapping_kind(row)

    def other_drive_user(self,config):
        """User the Drive Client is signed in with if this is not the account of the app."""
        accounts = self.settings.__dict__.get('storage_accounts')
        binding = accounts.windows_bindings.get(config.dsm_url) if accounts is not None else None
        drive_user = binding.drive_user if binding else ''
        return drive_user if drive_user and drive_user.casefold() != config.username.casefold() else ''

    def preferred_kind(self,exact,editing):
        if self._chosen_kind:return self._chosen_kind
        if exact:return exact[1]
        if editing:return self._start[2]
        return 'SMB' if self._candidates['SMB'][0] and not self._candidates['local'][0] else 'local'

    def show_kinds(self,selected,other_drive_user):
        from PySide6.QtCore import QSignalBlocker
        with QSignalBlocker(self.kind):
            self.kind.clear()
            for label,key in ((MappingDialogTexts.tr("Synology Drive"),'local'),(MappingDialogTexts.tr("Network share"),'SMB')):
                display=self._candidates[key][1];self.kind.addItem(label+(' · '+display if display else ''),key)
            if other_drive_user:
                #: %1 Windows user the Drive Client is signed in with.
                self.kind.set_option_enabled('local', False, MappingDialogTexts.tr("The Drive Client is bound to “%1”.").replace('%1', other_drive_user))
            self.kind.setCurrentIndex(max(0,self.kind.findData(selected)))

    def show_connection(self):
        """Button, state and account of the network connection."""
        connected=bool(self._candidates['SMB'][0]);share=self.kind.currentData()=='SMB'
        letter=getattr(self,'_free_letter','')
        #: %1 free drive letter.
        self.connect_button.setText(MappingDialogTexts.tr("Choose folder …") if self.kind.currentData()=='local' else
                                    MappingDialogTexts.tr("Network shares …") if connected else MappingDialogTexts.tr("Connect (drive %1) …").replace('%1',letter) if letter else MappingDialogTexts.tr("Connect …"))
        # With Synology Drive, "Choose folder …" is already next to the Windows path; only one button.
        self.connect_button.setVisible(not connected and share)
        #: %1 drive letter or network path.
        self.connection_state.set_state('ready' if connected else 'neutral',MappingDialogTexts.tr("Connected through %1").replace('%1',self._candidates['SMB'][1]) if connected else MappingDialogTexts.tr("Not connected"))
        from .account_line import current_account
        account=current_account(self.settings)
        self.show_derived()
        #: %1 account name.
        self.derived_note.setText(MappingDialogTexts.tr("signed in as %1").replace('%1',account.name) if account and share else '')

    def refresh_connection(self):
        # Query even without a chosen path, so "In Windows" in the tree shows the connections.
        if not self.controller:return
        from ..drive.windows_shares import WindowsShares,known_servers,server_of
        backend=getattr(self.settings,'share_backend',None) or WindowsShares();prefix=self.prefix.text();config=self.controller.config
        if self.connection_identifier is not None:self.controller.cancel_task(self.connection_identifier)
        self.windows_loading.show();self.windows_progress.show();self.tree.present_connections(self._network_rows,loading=True);self.fit_content()
        def operation(event):
            allowed=known_servers(config.dsm_url, config.network_servers)
            rows=backend.native_connections('',event)
            try:letters=backend.free_letters()
            except (SearchError,OSError):letters=()
            self._free_letter=next(iter(letters),'')
            return prefix,tuple(row for row in rows if server_of(row.remote) in allowed)
        self.connection_identifier=self.controller.run('mapping_connections',operation,self)

    def change_kind(self,*args):
        self._chosen_kind=self.kind.currentData();self.manual.setChecked(False);self.prefill();self.invalidate()

    def invalidate(self, *args, _schedule=True):
        if self.identifier is not None and self.controller:
            self.controller.cancel_task(self.identifier)
        self.identifier = None
        self.checked = False
        self.show_derived()
        self.update_apply()
        if _schedule and self.prefix.text().strip() and self.root.text().strip():self.check_timer.start()

    def update_apply(self, *args):
        set_enabled(self.buttons.button(QDialogButtonBox.StandardButton.Apply), self.checked or self.manual.isChecked(), MappingDialogTexts.tr("Check the mapping first or confirm it explicitly by hand."))


    def browse_windows(self):
        if self.kind.currentData()=='SMB':
            # The connection is made right here; there is no "Connect and return" jump any more.
            self.connect_direct()
            return
        root = QFileDialog.getExistingDirectory(self, MappingDialogTexts.tr("Choose the matching Windows path"), self.root.text())
        if root:
            self._manual_roots[self.kind.currentData()]=root
            self.root.setText(root)
            duplicates=[self.settings.mappings.item(i,0).text() for i in range(self.settings.mappings.rowCount()) if self.settings.mapping_root(i).casefold()==root.casefold() and self.settings.mappings.item(i,0).text()!=self.prefix.text()]
            #: %1 NAS folders that use the same Windows target.
            if duplicates:self.set_note(MappingDialogTexts.tr("This target is already used for: %1").replace('%1',', '.join(duplicates)))
            elif not any(root.casefold().startswith(item.path.casefold()) for item in self.settings.local_locations if getattr(item,'kind','')=='local'):
                self.set_note(MappingDialogTexts.tr("This target is outside a detected Synology Drive Client folder."))

    def not_connected_note(self):
        """Network share without an existing connection: no path to check."""
        import re

        if self.kind.currentData() != 'SMB' or getattr(self, '_candidates', {}).get('SMB', ('', ''))[0]:
            return ''
        if not re.fullmatch(r'([A-Za-z]:\\?)?', self.root.text().strip()):
            return ''  # path entered by the user: check as before
        letter = getattr(self, '_free_letter', '') or ''
        #: %1 free drive letter.
        return (MappingDialogTexts.tr("Not connected yet; first choose “Connect (drive %1) …”.").replace('%1', letter) if letter
                else MappingDialogTexts.tr("Not connected yet; first choose “Connect …”."))

    def check(self):
        note = self.not_connected_note()
        if note and not self.manual.isChecked():
            self.set_note(note)
            return
        try:
            mapping = PathMapping(self.prefix.text().strip(), drive_root(self.root.text()))
        except SearchError:
            self.set_note(incomplete_root())
            return
        if not self.controller:
            self.set_note(MappingDialogTexts.tr("Check not available. A manual mapping is still possible."))
            return
        self.invalidate(_schedule=False)
        self.set_note(MappingDialogTexts.tr("Checking the Windows path in the background …"))
        self.identifier = self.controller.run("mapping_wizard", lambda cancelled: path_available(mapping.windows_root, cancelled), self)

    def completed(self, identifier, kind, value):
        if kind in ('mapping_connect','mapping_connections','mapping_sessions'):
            if identifier!=self.connection_identifier:return
            self.connection_identifier=None
            if kind=='mapping_connect':self.share_connected(*value)
            else:self.connections_read(value,read_sessions=kind=='mapping_connections')
            return
        if identifier != self.identifier:
            return
        self.identifier = None
        self.checked = bool(value)
        self.set_note(MappingDialogTexts.tr("Windows path reachable. Please confirm the NAS path mapping yourself.") if value else MappingDialogTexts.tr("Windows path not reachable. Check the path, share and access rights."))
        self.update_apply()

    def share_connected(self,remote,letter,note):
        self._chosen_kind='SMB';self._manual_roots['SMB']=remote
        from ..drive.windows_shares import text_of
        #: %1 drive letter, %2 note on the server name used (may be empty).
        self.set_note((MappingDialogTexts.tr("Connected through %1. %2").replace('%1',letter) if letter else
                       MappingDialogTexts.tr("Connected. %2")).replace('%2',text_of(note)))
        owner=self.settings.parentWidget()
        if owner is not None and hasattr(owner,'storage'):owner.storage.read_windows()
        self.refresh_connection();self.prefill();self.check()

    def connections_read(self,value,*,read_sessions):
        """The connections in Windows come first, their owners only from the second reading."""
        prefix,rows,*rest=value
        if prefix!=self.prefix.text():return
        if rest and rest[0]:self.owners=dict(rest[0])
        self._network_rows=tuple(rows);self.tree.present_connections(rows,foreign=self.foreign());self.windows_loading.hide();self.windows_progress.hide()
        self.connections_checked+=1
        self.prefill()
        if self.root.text():self.check()
        if read_sessions and self.controller:self.read_sessions(prefix)

    def read_sessions(self,prefix):
        from ..drive.windows_shares import WindowsShares,known_servers,server_of
        config = self.controller.config
        backend=getattr(self.settings,'share_backend',None) or WindowsShares()
        services=self.controller.nas_services(config) if hasattr(self.controller,'nas_services') else {}
        services=services if isinstance(services,dict) else {}
        def sessions(event):
            allowed=known_servers(config.dsm_url, config.network_servers)
            rows=tuple(r for r in backend.connections('',event) if server_of(r.remote) in allowed)
            # Compare the owners of the sign-ins here (like NetworkSharesDialog) instead of relying on the
            # state of the settings page (empty there as long as the page has not read them).
            owners={}
            if services:
                from ..drive.smb_owner import resolve_owners
                owners=resolve_owners({server_of(r.remote) for r in rows if r.connected},services,event)
            return prefix,rows,owners
        self.connection_identifier=self.controller.run('mapping_sessions',sessions,self)

    def failed(self, identifier, kind, text, expired):
        if kind=='mapping_connect' and identifier==self.connection_identifier:
            self.connection_identifier=None;self.connection_state.set_state('error',MappingDialogTexts.tr("Not connected"),text);self.connect_button.setEnabled(True);self.set_note(text);return
        if kind=='mapping_connections' and identifier==self.connection_identifier:
            self.connection_identifier=None;self.windows_loading.hide();self.windows_progress.hide();self.connection_state.set_state('error',MappingDialogTexts.tr("Check failed"),text);self.tree.present_connections(self._network_rows);self.fit_content()
            self.connections_checked+=1
        if identifier == self.identifier:
            self.identifier = None
            self.set_note(MappingDialogTexts.tr("Target check failed or canceled. Check the path and access rights."))

    def apply(self):
        if self.root.text().strip() != drive_root(self.root.text()):
            self.root.setText(drive_root(self.root.text()))
        try:
            PathMapping(self.prefix.text().strip(), self.root.text().strip())
        except SearchError:
            MessageBox.warning(self, MappingDialogTexts.tr("Check mapping"), self.not_connected_note() or incomplete_root())
            return
        if self.checked or self.manual.isChecked():
            self.accepted_checked = self.checked
            self.accept()

    def done(self, value):
        tree=self.__dict__.get('tree')
        if tree:tree.stop()
        if self.connection_identifier is not None and self.controller:self.controller.cancel_task(self.connection_identifier)
        self.connection_identifier=None
        timer=self.__dict__.get('check_timer')
        if timer:timer.stop()
        if self._build_complete:self.invalidate(_schedule=False)
        elif not self._building_contents:
            self._content_steps.close();self._build_complete=True
            if self.identifier is not None and self.controller:self.controller.cancel_task(self.identifier)
            self.identifier=None
        super().done(value)
