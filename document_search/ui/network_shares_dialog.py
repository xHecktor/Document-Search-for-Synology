"""Windows connections and explicit app mappings, following templates 0402/0403."""
from .deferred_dialog import DeferredContents
import ipaddress,threading,ntpath,time
from PySide6.QtCore import QObject,Qt,QTimer,QSignalBlocker
from PySide6.QtWidgets import QDialog,QVBoxLayout,QWidget
from .kit import Heading,Hint,Section,Form,Choice,CheckBox,Button,ButtonRow,Banner,StatusLine,PathLabel,Splitter
from .nas_folder_tree import NasFolderTree
from .message_dialog import MessageDialog,StandardButton
from .window_state import track_window
from ..drive.windows_shares import WindowsShares,Connection,nas_server,server_of,share_root,known_servers,private_candidate,matching_connection,occupied_text,text_of
from ..drive.share_probe import probe_share
from ..drive import share_autoconnect as autoconnect
from ..errors import SearchError,UserCancelled,ConfigurationError

from .account_scope import AccountScope  # Teil R1: gemeinsam mit „Speicherort hinzufügen“


class NetworkSharesTexts(QObject):
    pass


def main_window_of(widget):
    return widget if hasattr(widget,'settings_store') else widget.parentWidget() if widget is not None else None


def open_network_shares(window,*,account_id=None,server=None):
    """Werkzeuge › Netzwerkfreigaben … mit dem Konto der Statuszeile (Teil M5)."""
    dialog=NetworkSharesDialog(window,account_id=account_id or window.config.account_id,server=server)
    dialog.exec();dialog.deleteLater()


class NetworkSharesDialog(DeferredContents,QDialog):
    from .latency import measured_open

    @measured_open('netzwerkfreigaben')
    def __init__(self,settings,*,prefix="",backend=None,return_to_mapping=False,account_id=None,server=None):
        super().__init__(settings);self.settings=settings;self.config=settings.config;self.backend=backend or WindowsShares()
        self.account_id=account_id;self.initial_server=server
        self.injected=backend is not None;self.return_to_mapping=return_to_mapping
        self.window_owner=main_window_of(settings)
        base=getattr(settings,'storage_controller',None) or getattr(self.window_owner,'storage',None)
        self.controller=base
        storage_accounts=settings.__dict__.get('storage_accounts')
        if self.account_id is None and storage_accounts is not None and storage_accounts.identifier:
            self.account_id=storage_accounts.identifier
        # Teil P1: immer über das gewählte Konto (Baum, Zugriffsprüfung, Verbinden),
        # auch wenn der Dialog ohne Konto geöffnet wurde und „Anmelden als“ später wechselt.
        if base is not None and self.window_owner is not None and hasattr(self.window_owner,'_runtime'):
            self.controller=AccountScope(base,self.window_owner,self.account_id or getattr(self.window_owner.config,'account_id',''))
        self.owners={}
        self.rows=[];self.pending=None;self.action_pending=None;self.closed=False;self.checked=False;self._app_pending=False
        self.result_remote='';self._address_chosen=False;self._disconnect_remove=[];self.access_pending=None;self._force_connection=None
        self._removed=None;self._connect_old=None
        self.load_account()
        self.setWindowTitle(NetworkSharesTexts.tr("Network shares"));self.resize(1100,680);track_window(self)
        QVBoxLayout(self)
        self.start_contents(self._build_contents(settings,prefix=prefix,backend=backend,return_to_mapping=return_to_mapping))

    _content_fields=frozenset(['_private_address', 'account_choice', 'autostart', 'autostart_box', 'autostart_note', 'zuordnen', 'address', 'address_note', 'app_row', 'app_state', 'change_button', 'connect_button', 'disconnect_button', 'folder_title', 'letter', 'membership', 'nas_state', 'notice', 'private_action', 'probe_timer', 'retry', 'route', 'split', 'status', 'tree', 'use_app', 'windows_loading', 'windows_progress'])

    def _build_contents(self,settings,*,prefix="",backend=None,return_to_mapping=False):
        outer = self.layout()
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(12)
        yield
        outer.addWidget(Heading(NetworkSharesTexts.tr("Network shares")))
        # Teil M5 (0451d, Fenster 3, Marke 9): Konto wählbar; das Werkzeug ändert
        # keine Einstellungen der App.
        from .kit import icons
        from .settings_storage_accounts import nas_name
        accounts=self.all_accounts()
        self.account_choice=Choice()
        for account in accounts:
            #: %1 account name, %2 NAS name.
            self.account_choice.addItem(icons.account_dot(account.color,self.account_choice),NetworkSharesTexts.tr("%1 · %2").replace('%2',nas_name(account.dsm_url)).replace('%1',account.name),account.id)
        current=self.account_choice.findData(self.account_id or self.config.account_id)
        if current>=0:self.account_choice.setCurrentIndex(current)
        account_form=Form(label_width=160)
        account_form.add_row(NetworkSharesTexts.tr("Sign in as"),self.account_choice)
        outer.addWidget(account_form)
        account_form.setVisible(bool(accounts))
        self.account_choice.currentIndexChanged.connect(self.choose_account)
        intro = Hint(NetworkSharesTexts.tr("Connects NAS folders in Windows, e.g. as a drive. Takes effect at once and belongs to Windows; storage locations of the app are not affected."))
        intro.setWordWrap(True)
        yield
        outer.addWidget(intro)
        self.split = Splitter(Qt.Orientation.Horizontal, key='network-shares')
        outer.addWidget(self.split, 1)
        yield
        left = Section(NetworkSharesTexts.tr("Folders on the NAS"), fill=True)
        self.split.addWidget(left)
        self.tree = NasFolderTree(settings, self.controller, prefix)
        yield
        left.add(self.tree, 1)
        from .kit import ProgressBar
        self.windows_loading = StatusLine(state='checking', word=NetworkSharesTexts.tr("Reading Windows connections …"))
        yield
        self.windows_progress = ProgressBar()
        self.windows_progress.setRange(0, 0)
        left.add(self.windows_loading)
        yield
        left.add(self.windows_progress)
        self.set_windows_loading(True)
        self.membership = Hint('')
        yield
        self.membership.setWordWrap(True)
        left.add(self.membership)
        right = QWidget()
        yield
        column = QVBoxLayout(right)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        yield
        from .kit import ScrollPane
        # Teil M5: rechte Seite mit Bildlauf; bei 640 × 560 überdeckt nichts (0400 Schritt 218).
        self.right_scroll=ScrollPane(right, surface='window')
        self.right_scroll.setWidgetResizable(True)
        self.split.addWidget(self.right_scroll)
        self.split.setSizes([350, 720])
        self.folder_title = Heading(prefix.strip('/') or NetworkSharesTexts.tr("Choose a folder"), level=2)
        yield
        column.addWidget(self.folder_title)
        form = Form(label_width=160)
        column.addWidget(form)
        yield
        self.route = PathLabel('', wrap=True)
        form.add_row(NetworkSharesTexts.tr("Windows path"), self.route)
        self.address = Choice([self.server], editable=True)
        yield
        form.add_row(NetworkSharesTexts.tr("NAS address"), self.address)
        self.letter = Choice([(NetworkSharesTexts.tr("No drive"), '')] + [(chr(i) + ':', chr(i) + ':') for i in range(ord('Z'), ord('D') - 1, -1)])
        self.letter.setEnabled(False)
        yield
        self.letter.setToolTip(NetworkSharesTexts.tr("A and B are left out on purpose; C is the system drive. D to Z are offered."))
        for i in range(1, self.letter.count()):
            self.letter.set_option_enabled(self.letter.itemData(i), False, NetworkSharesTexts.tr("checking …"))
        form.add_row(NetworkSharesTexts.tr("Drive letter"), self.letter, help_text=NetworkSharesTexts.tr("Optional; without a drive the share does not appear under “This PC”."))
        yield
        # hidden-adapter: Teil M5 – das Kästchen entfällt; „In der App“ zeigt nur den Stand.
        self.use_app = CheckBox(NetworkSharesTexts.tr("Open search results through this connection"), self)
        self.use_app.hide()
        yield
        self.address_note = Banner(kind='info', text=NetworkSharesTexts.tr("Use SMB only in the home network or through a VPN."))
        column.addWidget(self.address_note)
        state = Section(NetworkSharesTexts.tr("State"))
        yield
        column.addWidget(state)
        self.nas_state = StatusLine(state='neutral', word=NetworkSharesTexts.tr("Access on the NAS: not checked"))
        state.add(self.nas_state)
        yield
        self.status = StatusLine(state='neutral', word=NetworkSharesTexts.tr("In Windows: not checked"))
        state.add(self.status)
        # Runde nach 0460g (5c, Entwurf 0451e A/B): Kästchen unter „In Windows“, je Konto gespeichert.
        from .kit import tokens
        self.autostart_box = QWidget()
        box = QVBoxLayout(self.autostart_box)
        box.setContentsMargins(tokens.SPACE_XL, 0, 0, 0)
        box.setSpacing(tokens.SPACE_XS)
        self.autostart = CheckBox(NetworkSharesTexts.tr("Connect when the app starts"))
        self.autostart.setToolTip(NetworkSharesTexts.tr("Connects this Windows connection in the background when the app starts, without asking: with the account's password, otherwise with the credentials saved in Windows."))
        self.autostart.clicked.connect(self.autostart_clicked)
        box.addWidget(self.autostart)
        self.autostart_note = Hint('')
        self.autostart_note.setWordWrap(True)
        self.autostart_note.hide()
        box.addWidget(self.autostart_note)
        self.autostart_box.hide()
        state.add(self.autostart_box)
        self.app_state = StatusLine(state='neutral', word=NetworkSharesTexts.tr("In the app: not mapped"))
        yield
        state.add(self.app_state)
        from .kit import Link
        self.zuordnen = Link(NetworkSharesTexts.tr("Map as storage location …"))
        self.zuordnen.clicked.connect(self.assign_mapping)
        self.zuordnen.hide()
        state.add(self.zuordnen)
        column.addStretch()
        self.private_action = Button()
        yield
        self.private_action.hide()
        self._private_address = ''
        self.private_action.clicked.connect(self.notice_action)
        yield
        self.notice = Banner(kind='info', text='', action=self.private_action)
        self.notice.hide()
        outer.addWidget(self.notice)
        yield
        self.disconnect_button = Button(NetworkSharesTexts.tr("Remove …"), danger=True)
        self.disconnect_button.clicked.connect(self.disconnect_selected)
        self.change_button = Button(NetworkSharesTexts.tr("Change address …"))
        yield
        self.change_button.clicked.connect(self.change_address)
        self.retry = Button(NetworkSharesTexts.tr("Check again …"))
        self.retry.clicked.connect(self.refresh)
        yield
        self.retry.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.retry.customContextMenuRequested.connect(self.address_menu)
        self.connect_button = Button(NetworkSharesTexts.tr("Connect"), primary=True)
        yield
        self.connect_button.clicked.connect(self.connect_share)
        close = Button(NetworkSharesTexts.tr("Close"))
        close.clicked.connect(self.reject)
        yield
        footer = ButtonRow([self.disconnect_button, self.change_button, close, self.connect_button])
        footer.row.insertWidget(0, self.retry)
        outer.addWidget(footer)
        yield
        self.probe_timer = QTimer(self)
        self.probe_timer.setSingleShot(True)
        self.probe_timer.setInterval(400)
        yield
        self.probe_timer.timeout.connect(self.refresh)
        self.tree.path_changed.connect(self.update_route)
        self.tree.error.connect(lambda text: self.show_error(ConfigurationError(text)))
        yield
        self.address.currentTextChanged.connect(self.address_changed)
        self.letter.currentIndexChanged.connect(self.update_actions)
        yield
        if self.initial_server:
            with QSignalBlocker(self.address):self.set_address(self.initial_server)
            self._address_chosen=True
        self.update_route()
        QTimer.singleShot(0, self, self.refresh)
        yield

    def all_accounts(self):
        base=getattr(self.window_owner,'config',None) or self.settings.config
        try:return tuple(base.with_account_settings().accounts)
        except AttributeError:return ()
    def load_account(self):
        """Konfiguration des im Dialog gewählten Kontos (Teil M5: „Anmelden als“)."""
        settings=self.settings;base=getattr(self.window_owner,'config',None) or settings.config;self.config=base
        identifier=self.account_id or ''
        if identifier and identifier != getattr(base,'account_id',None):
            try:self.config = base.with_account_settings().for_account(identifier)
            except (SearchError,AttributeError):self.config=base
        same_nas = self.config.dsm_url == settings.config.dsm_url
        self.server=nas_server(self.config.dsm_url)
        self.servers=set(getattr(settings,'network_servers',self.config.network_servers) if same_nas else self.config.network_servers);self.allowed={self.server,*self.servers}
        self.rejected_servers=set(getattr(settings,'network_not_this_nas',self.config.network_not_this_nas) if same_nas else self.config.network_not_this_nas);self.asked_servers=set()
    def choose_account(self,*_):
        identifier=self.account_choice.currentData()
        if not identifier or identifier==self.account_id:return
        self.account_id=identifier
        if isinstance(self.controller,AccountScope):self.controller.account_id=identifier
        self.tree.controller=self.controller
        self.switch_account()
    def switch_account(self):
        if self.closed:return
        previous=self.config.dsm_url
        self.load_account();self.rows=[];self._address_chosen=False
        if self.config.dsm_url!=previous:self.owners={}
        with QSignalBlocker(self.address):
            self.address.clear();self.address.addItems([self.server,*sorted(self.servers)]);self.set_address(self.server)
        # Teil P1: der Ordner des vorigen Kontos gehört nicht in den Baum des neuen.
        self.tree.reload('')
        self.update_route();self.refresh()
    def address_name(self,index):
        """Server name of an address entry; the shown text adds „· angemeldet als …“/„· frei“ in the interface language."""
        data=self.address.itemData(index)
        return str(data).strip() if data else self.address.itemText(index).split(' · ')[0].strip()
    def address_value(self):
        """Name der NAS ohne Zusatz „· angemeldet als …“/„· frei“."""
        text=self.address.currentText();index=self.address.currentIndex()
        if index>=0 and self.address.itemText(index)==text:return self.address_name(index)
        return text.split(' · ')[0].strip()
    def set_address(self,value):
        index=next((i for i in range(self.address.count()) if self.address_name(i).casefold()==str(value).casefold()),-1)
        if index>=0:self.address.setCurrentIndex(index)
        else:self.address.setEditText(value)
    def preferred_address(self,connected=()):
        """Index der Vorauswahl (Teil P2): eigener Name, sonst erster freier, sonst erster erlaubter."""
        own=self.config.account_id;model=self.address.model()
        names=[(i,self.address.itemData(i)) for i in range(self.address.count()) if model.item(i).isEnabled()]
        for i,name in names:
            if own and self.owners.get(name)==own:return i
        for i,name in names:
            if not self.owners.get(name) and name not in connected:return i
        return names[0][0] if names else -1
    def account_label(self):
        names=self.account_names()
        return names.get(self.config.account_id) or self.config.username or NetworkSharesTexts.tr("this account")
    def windows_text(self,row):
        """Zeile „In Windows“: (Zustand, Wort, Detail); nie ein Pfad (Runde nach 0460g, 5a/5e).

        „nicht verbunden“: Windows hat die Verbindung gespeichert, seit dem Start aber nicht
        hergestellt (rotes X). „nicht erreichbar“ erst nach einem gescheiterten Verbinden.
        """
        local=row.local if row else ''
        if row and not row.connected:
            failure=autoconnect.failure_for(row.remote,row.local)
            art=failure.get('art','erreichbarkeit') if failure else ''
            #: %1 drive letter.
            unreachable=NetworkSharesTexts.tr("not reachable (%1)").replace('%1',local) if local else NetworkSharesTexts.tr("not reachable")
            #: %1 drive letter.
            disconnected=NetworkSharesTexts.tr("not connected (%1)").replace('%1',local) if local else NetworkSharesTexts.tr("not connected")
            # Runde nach 0461b (6b): nur Erreichbarkeitsfehler heißen „nicht erreichbar“.
            if art=='erreichbarkeit':return 'error',unreachable,autoconnect.failure_text(failure)
            #: %1 drive letter.
            if art=='anmeldung':return 'error',(NetworkSharesTexts.tr("not connected (%1) · sign-in needed").replace('%1',local) if local else NetworkSharesTexts.tr("not connected · sign-in needed")),autoconnect.failure_text(failure)
            if failure:return 'error',disconnected,autoconnect.failure_text(failure)
            return 'error',disconnected,NetworkSharesTexts.tr("saved, not connected since Windows started")
        if row:
            #: %1 drive letter.
            route=NetworkSharesTexts.tr("connected through %1").replace('%1',row.local) if row.local else NetworkSharesTexts.tr("connected without drive")
            #: %1 server name, %2 account name.
            return 'ready',route,NetworkSharesTexts.tr("to %1 as %2").replace('%2',self.account_label()).replace('%1',server_of(row.remote))
        address=self.address_value()
        #: %1 server name of the NAS.
        return 'neutral',NetworkSharesTexts.tr("not connected"),(NetworkSharesTexts.tr("“Connect” uses %1").replace('%1',address) if address and self.prefix() else '')
    def connection_mapping(self,row):
        """NAS-Ordner, der über diese Verbindung als Speicherort genutzt wird, oder ``''``."""
        if not row:return ''
        remote=row.remote.rstrip('\\').casefold();local=(row.local or '').upper()
        for i,prefix,path in self.mapping_rows():
            folded=path.rstrip('\\').casefold()
            if folded==remote or folded.startswith(remote+'\\'):return prefix
            if local and (path.upper()==local or path.upper().startswith(local+'\\')):return prefix
        return ''
    def autostart_entries(self):
        return tuple(getattr(self.config,'share_autoconnect',()) or ())
    def update_autostart(self,row):
        """Kästchen „Beim Programmstart verbinden“ (Entwurf 0451e A/B, Marke 2/4)."""
        own=row if row and not self.foreign_connection(row) else None
        self.autostart_box.setVisible(bool(own))
        if not own:return
        mapped=self.connection_mapping(own)
        key=autoconnect.key_of(own.remote,own.local)
        chosen=any(autoconnect.key_of(remote,local)==key for remote,local in self.autostart_entries())
        with QSignalBlocker(self.autostart):self.autostart.setChecked(bool(mapped or chosen))
        self.autostart.setEnabled(not mapped and self.action_pending is None)
        #: %1 NAS folder of the storage location.
        self.autostart_note.setText(NetworkSharesTexts.tr("Used as a storage location (%1) and therefore always connected.").replace('%1',mapped) if mapped else '')
        self.autostart_note.setVisible(bool(mapped))
    def autostart_clicked(self,checked):
        row=self.selected_connection()
        if row is None or self.connection_mapping(row):return
        key=autoconnect.key_of(row.remote,row.local)
        entries=[(remote,local) for remote,local in self.autostart_entries() if autoconnect.key_of(remote,local)!=key]
        if checked:entries.append((row.remote.rstrip('\\'),(row.local or '').upper()))
        self.persist_autostart(tuple(entries))
    def persist_autostart(self,entries):
        """Je Konto in den Einstellungen der App speichern (wie die bestätigten Adressen)."""
        from .share_autostart import persist_choice
        persist_choice(self,entries)
    def account_names(self):
        return {account.id:account.name for account in self.all_accounts()}
    def bound_users(self):
        """Servername → anderes Konto, dem die Anmeldung gehört (Teil M1, Home-Abgleich)."""
        if self.owners:
            names=self.account_names()
            return {server:names.get(owner,owner) for server,owner in self.owners.items() if owner and owner!=self.config.account_id}
        from .account_line import foreign_users
        return foreign_users(self.settings,self.config)
    def foreign_users(self):
        return self.bound_users()
    def foreign_connection(self,row):
        return bool(row) and server_of(row.remote) in {key.casefold() for key in self.foreign_users()}
    def account_password(self):
        """Kennwort aus dem Schlüsselbund des Kontos; ``None``, wenn keines gespeichert ist."""
        service=getattr(self.controller,'service',None) if self.controller else None
        vault=getattr(service,'vault',None)
        try:return vault().password() if vault is not None else None
        except (SearchError,OSError):return None
    def prefix(self):return self.tree.path()
    def remote(self):return '\\\\'+self.address_value()+'\\'+self.prefix().strip('/').replace('/','\\') if self.prefix() else ''
    def exact_connection(self):
        return max((row for row in self.rows if ('/'+'/'.join(row.remote.strip('\\').split('\\')[1:])).casefold()==self.prefix().casefold()),key=lambda row:(row.connected,bool(row.local)),default=None)
    def selected_connection(self):return self.exact_connection() if self.checked else None
    def address_changed(self,*_):
        self._address_chosen=True;self.update_route()
    def confirm(self,title,text,checkbox=''):
        # Removal questions confirm with “Remove”; the titles come from this module in the same language.
        remove=title in (NetworkSharesTexts.tr("Remove Windows connection"),NetworkSharesTexts.tr("Remove storage location"))
        caption=NetworkSharesTexts.tr("Remove") if remove else NetworkSharesTexts.tr("Yes")
        dialog=MessageDialog(self,title,text,StandardButton.Yes|StandardButton.Cancel,StandardButton.Cancel,checkbox_text=checkbox,captions={StandardButton.Yes:caption,StandardButton.Cancel:NetworkSharesTexts.tr("Cancel")})
        return dialog.exec()==QDialog.DialogCode.Accepted and dialog.chosen==StandardButton.Yes,dialog.checkbox_checked()
    def set_windows_loading(self,loading):
        self.windows_loading.setVisible(loading);self.windows_progress.setVisible(loading)
        self.tree.present_connections(self.rows,loading=loading)
    def ask_address(self,server):
        #: %1 server name.
        dialog=MessageDialog(self,NetworkSharesTexts.tr("NAS address"),NetworkSharesTexts.tr("Does %1 belong to this NAS?").replace('%1',server),StandardButton.Yes|StandardButton.No|StandardButton.Cancel,StandardButton.Cancel,captions={StandardButton.Yes:NetworkSharesTexts.tr("Yes"),StandardButton.No:NetworkSharesTexts.tr("No"),StandardButton.Cancel:NetworkSharesTexts.tr("Later")})
        # Name for the Testlauf dialog guard, independent of the interface language.
        dialog.setProperty('question', 'nas_address')
        dialog.exec()
        return 'yes' if dialog.chosen==StandardButton.Yes else 'no' if dialog.chosen==StandardButton.No else 'later'
    def persist_addresses(self):
        address = self.config.dsm_url
        servers = tuple(sorted(self.servers))
        rejected = tuple(sorted(self.rejected_servers))
        settings = self.settings
        if address == settings.config.dsm_url:
            settings.network_servers = servers
            settings.network_not_this_nas = rejected
        owner = self.window_owner
        store = getattr(owner, 'settings_store', None)
        try:
            if store is not None:
                saved = store.load().with_nas_network_shares(address, servers, rejected)
                store.save(saved)
                owner.config = owner.config.with_nas_network_shares(address, servers, rejected)
                if hasattr(owner.service, 'config'):
                    owner.service.config = owner.config
            if settings is not owner:
                settings.config = settings.config.with_nas_network_shares(address, servers, rejected)
            self.config = self.config.with_nas_network_shares(address, servers, rejected)
            accounts = settings.__dict__.get('storage_accounts')
            if accounts is not None:
                accounts.config = accounts.config.with_nas_network_shares(address, servers, rejected)
        except (SearchError, OSError) as error:
            self.show_error(error)
        if hasattr(settings, 'update_dirty'):
            settings.update_dirty()

    def forget_addresses(self):
        self.servers.clear();self.rejected_servers.clear();self.asked_servers.clear();self.persist_addresses();self.refresh()
    def address_menu(self,point):
        from PySide6.QtWidgets import QMenu
        menu=QMenu(self);menu.addAction(NetworkSharesTexts.tr("Forget address assignments"),self.forget_addresses);menu.exec(self.retry.mapToGlobal(point));menu.deleteLater()
    def notice_action(self):
        if self._force_connection is None:self.set_address(self._private_address);return
        row=self._force_connection
        #: %1 drive letter and network path of the connection.
        accepted,_=self.confirm(NetworkSharesTexts.tr("Remove Windows connection"),NetworkSharesTexts.tr("Remove %1 from Windows although files or windows are open? Files on the NAS stay unchanged.").replace('%1',self.removal_subject(row)))
        if accepted:self._removed=row;self.action_pending=self.run('share_disconnect',lambda event:self.backend.disconnect(row,force=True));self.update_actions()

    def mapping_rows(self):
        table=self.settings.__dict__.get('mappings')
        if table is not None and (self.account_id in (None,'') or self.account_id==getattr(self.settings.__dict__.get('storage_accounts'),'identifier',None)):
            return [(i,table.item(i,0).text(),self.settings.mapping_root(i)) for i in range(table.rowCount())]
        # Werkzeug ohne Einstellungen (Teil M5): gespeicherte Zuordnungen des Kontos.
        rows=(*self.config.local_mappings,*self.config.smb_mappings)
        return [(-1-i,row.share_prefix,row.windows_root) for i,row in enumerate(rows)]
    def assign_mapping(self):
        """„Als Speicherort zuordnen …“: Einstellungen › Speicherorte mit diesem Konto,
        „Speicherort hinzufügen“ mit Ordner und Pfad vorausgefüllt (Teil M5)."""
        prefix,remote=self.prefix(),self.remote()
        window=self.window_owner
        if not prefix or window is None or not hasattr(window,'edit_storage_mapping'):return
        account=self.account_id or self.config.account_id
        self.accept()
        QTimer.singleShot(0,window,lambda:window.edit_storage_mapping(account,prefix,remote,'SMB'))
    def current_mapping(self):return next(((i,path) for i,prefix,path in self.mapping_rows() if prefix==self.prefix() and path),None)
    def effective_mapping(self):
        from ..drive.paths import PathMapping
        candidates=[]
        for i,prefix,path in self.mapping_rows():
            if not path:continue
            try:target=PathMapping(prefix,path).candidate(self.prefix())
            except SearchError:continue
            if target:candidates.append((len(prefix),i,target))
        return max(candidates,key=lambda row:row[0])[1:] if candidates else None
    def display_route(self,path):
        if server_of(path) in self.allowed:
            nas='/'+'/'.join(path.strip('\\').split('\\')[1:])
            row,target=matching_connection(nas,self.rows)
            if row:return target
        return path

    def update_address_note(self):
        value=self.address_value()
        public=bool(value and not self.is_private(value) and '.' in value and not value.endswith(('.local','.lan')))
        self.address_note.set_text(kind='warning',text=NetworkSharesTexts.tr("Public address: use SMB only in the home network or through a VPN.") if public else '');self.address_note.setVisible(public)

    def update_route(self,*_):
        if self.closed:return
        self.update_address_note()
        if self.access_pending is not None and self.controller:self.controller.cancel_task(self.access_pending);self.access_pending=None
        self.show_access(None)
        self.checked=False;self.route.set_path(self.remote());self.folder_title.setText(self.prefix().strip('/') or NetworkSharesTexts.tr("Choose a folder"))
        self.status.set_state('neutral',NetworkSharesTexts.tr("In Windows: not checked"))
        mapping=self.current_mapping()
        with QSignalBlocker(self.use_app):self.use_app.setChecked(bool(mapping and mapping[1].casefold()==self.remote().casefold()))
        effective=self.effective_mapping()
        self.app_state.set_state('neutral',self.app_text(effective))
        self.update_actions();self.probe_timer.start()
    def mapping_prefix(self,index):
        return next((prefix for i,prefix,path in self.mapping_rows() if i==index),'')
    def app_text(self,effective):
        """„In der App: zugeordnet (/music)“ (Entwurf 0451e B); kein Windows-Pfad im Zustand."""
        #: %1 NAS folder of the storage location.
        return NetworkSharesTexts.tr("In the app: mapped (%1)").replace('%1',self.mapping_prefix(effective[0])) if effective else NetworkSharesTexts.tr("In the app: not mapped")
    def update_actions(self,*_):
        busy=self.action_pending is not None
        self.tree.setEnabled(not busy);self.address.setEnabled(not busy)
        row=self.selected_connection();ready=bool(self.prefix() and self.checked and not busy)
        foreign=self.foreign_connection(row)
        # Runde nach 0460g (5a/5e): „W: entfernen …“, ohne Laufwerk „Entfernen …“; nie ein Pfad im Knopf.
        #: %1 drive letter.
        self.disconnect_button.setText(NetworkSharesTexts.tr("Remove %1 …").replace('%1',row.local) if row and row.local else NetworkSharesTexts.tr("Remove …"));self.disconnect_button.setEnabled(bool(row) and ready)
        # Teil M5: Trennen auch für ein anderes Konto (mit Rückfrage); verbinden nur über einen eigenen Namen.
        if foreign:row=None
        self.zuordnen.setVisible(bool(self.prefix()) and self.effective_mapping() is None and not self.return_to_mapping)
        # 5b: „Adresse ändern …“ nur nach einem gescheiterten Verbinden dieser Verbindung.
        failed=bool(row and not row.connected and autoconnect.unreachable(row.remote,row.local))
        self.change_button.setVisible(failed);self.change_button.setEnabled(failed and ready)
        self.connect_button.setText(NetworkSharesTexts.tr("Connect and return") if self.return_to_mapping else NetworkSharesTexts.tr("Apply changes") if row and row.connected else NetworkSharesTexts.tr("Connect"))
        if self.autostart_box.isVisible():self.autostart.setEnabled(not busy and not self.connection_mapping(row))
        changed=not row or not row.connected or self.letter.currentData()!=row.local or self.remote().casefold()!=row.remote.casefold()
        self.connect_button.setEnabled(ready and (changed or self.return_to_mapping))
    def show_error(self,error):
        if isinstance(error,UserCancelled):return
        self.private_action.hide();self._force_connection=None
        row=self.exact_connection();_,word,_=self.windows_text(row) if row else ('', NetworkSharesTexts.tr("not connected"), '')
        #: %1 Windows error code.
        detail=NetworkSharesTexts.tr("Error %1").replace('%1',str(error.code)) if hasattr(error,'code') else str(error)
        #: %1 state of the connection in Windows.
        self.status.set_state('ready' if row and row.connected else 'error',NetworkSharesTexts.tr("In Windows: %1").replace('%1',word),detail);self.notice.set_text(kind='error',text=str(error));self.notice.show()
        if getattr(error,'code',None)==2401 and row:
            self._force_connection=row;self.private_action.setText(NetworkSharesTexts.tr("Remove anyway …"));self.private_action.show()
        if getattr(error,'code',None)==53:
            private=next((value for value in self.allowed if self.is_private(value)),None)
            if private:
                #: %1 error message, %2 private address of the NAS.
                self.notice.set_text(kind='error',text=NetworkSharesTexts.tr("%1 Next step: use %2.").replace('%2',private).replace('%1',str(error)))
                #: %1 private address of the NAS.
                self.private_action.setText(NetworkSharesTexts.tr("Use %1").replace('%1',private));self.private_action.show()
                self._private_address=private
    @staticmethod
    def is_private(value):
        try:return ipaddress.ip_address(value).is_private
        except ValueError:return False
    def run(self,kind,operation):
        if self.controller:
            def guarded(event):
                try:return (True,operation(event))
                except UserCancelled:raise
                except SearchError as error:return (False,error)
            return self.controller.run(kind,guarded,self)
        if not self.injected:return None
        # Only injected fake adapters may execute synchronously without an app controller.
        try:self.completed(-1,kind,operation(threading.Event()))
        except SearchError as error:self.operation_failed(kind,error)
        return None
    def operation_failed(self,kind,error):
        self.show_error(error)
        row=self.exact_connection()
        if kind=='share_connect' and row and not row.connected and not self.private_action.isVisible():
            # Entwurf 0451e C: nach dem gescheiterten Verbinden Zustand „nicht erreichbar“ und gelbe Meldung.
            tone,word,detail=self.windows_text(row);self.status.set_state(tone,NetworkSharesTexts.tr("In Windows: %1").replace('%1',word),detail)
            if autoconnect.unreachable(row.remote,row.local):self.show_unreachable(row)
        self.update_actions()
    def refresh(self):
        if self.closed:return
        self.probe_timer.stop();self.checked=False;self.update_actions();self.set_windows_loading(True)
        if self.pending is not None and self.controller:self.controller.cancel_task(self.pending)
        prefix=self.prefix();address=self.address_value()
        def fast(event):
            started=time.perf_counter()
            rows=self.backend.native_connections('',event) if hasattr(self.backend,'native_connections') else self.backend.connections('',event)
            # Reasons are data (see ``occupied_text``); the window makes the text.
            occupied=self.backend.occupied_letters(rows) if hasattr(self.backend,'occupied_letters') else {chr(i)+':':('local',) for i in range(68,91) if chr(i)+':' not in self.backend.free_letters()}
            from ..diagnostics import event as record
            record('share_inventory',phase='letters',elapsed_ms=round((time.perf_counter()-started)*1000,2),count=len(rows))
            return prefix,address,{self.server,*self.servers},rows,occupied,None,None
        self.pending=self.run('windows_shares_fast',fast)
    def refresh_details(self,prefix,address):
        if not self.controller:return
        def details(event):
            started=time.perf_counter();allowed=known_servers(self.config.dsm_url,self.servers);rows=self.backend.connections('',event)
            from ..diagnostics import event as record
            record('share_inventory',phase='sessions',elapsed_ms=round((time.perf_counter()-started)*1000,2),count=len(rows))
            if services:
                from ..drive.smb_owner import resolve_owners
                self.owners=resolve_owners({server_of(row.remote) for row in rows if row.connected and server_of(row.remote) in allowed},services,event)
            return prefix,address,allowed,rows,None,None,None
        services=self.controller.nas_services(self.config) if hasattr(self.controller,'nas_services') else {}
        self.pending=self.run('windows_shares',details)
        if prefix:
            if self.access_pending is not None:self.controller.cancel_task(self.access_pending)
            self.access_pending=self.run('share_access',lambda event:(prefix,self.controller.service.folder_access(prefix,event)))
    def show_access(self,access):
        readable=bool(access and access.get('readable'));writable=access.get('writable') if access else None
        state='neutral' if access is None else 'error' if not readable else 'ready' if writable is True else 'warning'
        text=(NetworkSharesTexts.tr("Access on the NAS: not checked") if access is None else NetworkSharesTexts.tr("Access on the NAS: not readable") if not readable
              else NetworkSharesTexts.tr("Access on the NAS: read and write") if writable is True else NetworkSharesTexts.tr("Access on the NAS: read only") if writable is False
              else NetworkSharesTexts.tr("Access on the NAS: read, write permission unknown"))
        self.nas_state.set_state(state,text,NetworkSharesTexts.tr("checked through File Station") if readable else '')
        detail=access.get('error','') if access else '';self.nas_state.setToolTip(detail);self.nas_state.detail.setToolTip(detail)
        self.nas_state.word.setWordWrap(True);self.nas_state.word.setMinimumWidth(min(360,self.nas_state.word.fontMetrics().horizontalAdvance(self.nas_state.word.text())));self.nas_state.detail.setWordWrap(True)
        from PySide6.QtWidgets import QSizePolicy
        self.nas_state.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Preferred)
    def present(self,rows,probe=None,occupied=None,access=None,allowed=None,*,confirm_addresses=True):
        self.allowed=set(allowed or self.allowed)
        for row in rows:
            server=server_of(row.remote)
            if confirm_addresses and server not in self.allowed and server not in self.rejected_servers and server not in self.asked_servers and private_candidate(row,[item.data(0,Qt.ItemDataRole.UserRole) for item in self.tree.items()]):
                self.asked_servers.add(server);answer=self.ask_address(server)
                if answer=='yes':self.servers.add(server);self.allowed.add(server);self.persist_addresses()
                elif answer=='no':self.rejected_servers.add(server);self.persist_addresses()
        self.rows=[row for row in rows if server_of(row.remote) in self.allowed and server_of(row.remote) not in self.rejected_servers]
        foreign_servers={key.casefold() for key in self.foreign_users()}
        for row in self.rows:
            # Teil P1: Ordner einer Verbindung eines anderen Kontos gehören nicht in den Baum.
            if server_of(row.remote) not in foreign_servers:self.tree.add_path('/'+'/'.join(row.remote.strip('\\').split('\\')[1:]),connection=True)
        #: %1 server names of the NAS.
        self.membership.setText(NetworkSharesTexts.tr("Connections through %1 count for the NAS. The arrow expands subfolders; read from the NAS.").replace('%1',', '.join(sorted(self.allowed))))
        selected=self.address_value()
        with QSignalBlocker(self.address):
            self.address.clear()
            # Teil M5 (0451d, Marke 7): je Name „· angemeldet als <Konto>“ bzw. „· frei“;
            # Namen eines anderen Kontos gesperrt.
            names=self.account_names();foreign=self.foreign_users();connected={server_of(row.remote) for row in self.rows}
            for name in dict.fromkeys([server_of(row.remote) for row in self.rows]+[self.server,*sorted(self.servers)]):
                owner=self.owners.get(name)
                # The text before " · " is the server name (``address_value``).
                #: %1 server name, %2 account; keep “%1 · ” at the start.
                label=(NetworkSharesTexts.tr("%1 · signed in as %2").replace('%2',str(names.get(owner,owner))).replace('%1',name) if owner else
                       #: Keep “%1 · ” at the start.
                       NetworkSharesTexts.tr("%1 · signed in").replace('%1',name) if name in connected else NetworkSharesTexts.tr("%1 · free").replace('%1',name))
                self.address.addItem(label,name)
                if name in foreign:self.address.set_option_enabled(name,False)
            self.set_address(selected)
            index=self.address.currentIndex()
            if not self._address_chosen or index<0 or not self.address.model().item(index).isEnabled():
                # Teil P2: eigener Name des Kontos, sonst der erste freie; Namen eines
                # anderen Kontos sind gesperrt und nie vorausgewählt.
                choice=self.preferred_address(connected)
                if choice>=0:self.address.setCurrentIndex(choice)
        self.tree.present_connections(self.rows,foreign=self.foreign_users())
        row=self.exact_connection()
        if row and not self._address_chosen and not self.foreign_connection(row):
            with QSignalBlocker(self.address):self.set_address(server_of(row.remote))
            self.route.set_path(self.remote());self.update_address_note()
            mapping=self.current_mapping()
            if mapping:
                with QSignalBlocker(self.use_app):self.use_app.setChecked(mapping[1].casefold()==self.remote().casefold())
        occupied=occupied if occupied is not None else getattr(self,'_occupied',{});self._occupied=occupied;self.letter.setEnabled(True)
        own=None if self.foreign_connection(row) else row
        with QSignalBlocker(self.letter):
            for i in range(1,self.letter.count()):
                value=self.letter.itemData(i);self.letter.set_option_enabled(value,value not in occupied or bool(own and value==own.local),occupied_text(occupied.get(value,'')))
            chosen=own.local if own else next((self.letter.itemData(i) for i in range(1,self.letter.count()) if self.letter.itemData(i) not in occupied),'')
            self.letter.setCurrentIndex(self.letter.findData(chosen))
        self.checked=True
        mapping=self.effective_mapping()
        if mapping:
            self.app_state.set_state('warning' if self._app_pending else 'ready',NetworkSharesTexts.tr("In the app: effective after saving") if self._app_pending else self.app_text(mapping))
        else:self.app_state.set_state('warning' if self._app_pending else 'neutral',NetworkSharesTexts.tr("In the app: effective after saving") if self._app_pending else NetworkSharesTexts.tr("In the app: not mapped"),NetworkSharesTexts.tr("No storage location") if self._app_pending else '')
        if access is not None:self.show_access(access)
        tone,word,detail=self.windows_text(row)
        self.status.set_state(tone,NetworkSharesTexts.tr("In Windows: %1").replace('%1',word),probe.reason if probe and not probe.readable else detail)
        if self.foreign_connection(row):
            other=self.foreign_users().get(server_of(row.remote),next(iter(self.foreign_users().values()),''))
            #: %1 name of the other account.
            self.status.set_state('warning',NetworkSharesTexts.tr("In Windows: connected as %1").replace('%1',other),NetworkSharesTexts.tr("belongs to another account; “Connect” uses another name of the same NAS"))
        self.update_autostart(row)
        # 5b: die gelbe Meldung nur nach einem gescheiterten Verbinden dieser Verbindung (Knopf oder Start).
        failed=bool(row and not row.connected and autoconnect.unreachable(row.remote,row.local))
        if failed and not (self.notice.isVisible() and self.notice.kind=='error'):self.show_unreachable(row)
        elif not failed and self.notice.kind=='warning':self.notice.hide()
        self.update_actions()
    def show_unreachable(self,row):
        #: %1 server name, %2 drive letter.
        text=NetworkSharesTexts.tr("Windows cannot reach %1. If the NAS now has another address, “Change address …” reconnects %2; the storage location follows.") if row.local else NetworkSharesTexts.tr("Windows cannot reach %1. If the NAS now has another address, “Change address …” reconnects the share; the storage location follows.")
        self.notice.set_text(kind='warning',text=text.replace('%2',row.local).replace('%1',server_of(row.remote)));self.notice.show()
    def completed(self,identifier,kind,value):
        if self.closed:return
        if self.controller:
            success,value=value
            if not success:
                if identifier not in (self.pending,self.action_pending,self.access_pending):return
                if identifier==self.access_pending:self.access_pending=None;self.show_access(dict(readable=False,error=str(value)));return
                if identifier==self.pending:self.pending=None;self.set_windows_loading(False)
                if identifier==self.action_pending:self.action_pending=None
                self.operation_failed(kind,value);return
        if kind=='share_access':
            if identifier not in (-1,self.access_pending):return
            self.access_pending=None
            if value[0]==self.prefix():self.show_access(value[1])
            return
        if kind in ('windows_shares','windows_shares_fast'):
            if identifier not in (-1,self.pending):return
            self.pending=None
            prefix,address,allowed,rows,occupied,access,probe=value
            if prefix!=self.prefix() or address!=self.address_value():return
            self.set_windows_loading(False);self.present(rows,probe,occupied,access,allowed,confirm_addresses=kind!='windows_shares_fast')
            if kind=='windows_shares_fast':self.refresh_details(prefix,self.address_value())
        else:
            if identifier not in (-1,self.action_pending):return
            self.action_pending=None
            if kind=='share_disconnect':
                for i,p,path in reversed(self._disconnect_remove):
                    if i>=0 and hasattr(self.settings,'mappings') and i<self.settings.mappings.rowCount() and self.settings.mappings.item(i,0).text()==p:self.settings.remove_mapping_row(i)
                self._app_pending=self._app_pending or bool(self._disconnect_remove);self._disconnect_remove=[]
                removed=self._removed;self._removed=None
                if removed is not None:
                    # Entfernt heißt: beim nächsten Start nicht wieder verbinden.
                    autoconnect.clear_failure(removed.remote,removed.local)
                    key=autoconnect.key_of(removed.remote,removed.local)
                    entries=tuple(entry for entry in self.autostart_entries() if autoconnect.key_of(*entry)!=key)
                    if entries!=self.autostart_entries():self.persist_autostart(entries)
                self.status.set_state('neutral',NetworkSharesTexts.tr("In Windows: not set up"))
                #: %1 drive letter.
                self.notice.set_text(kind='ready',text=NetworkSharesTexts.tr("No connection with this name; remembered connection removed.") if value==2250 else
                                     (NetworkSharesTexts.tr("%1 removed from Windows.").replace('%1',removed.local) if removed is not None and removed.local else NetworkSharesTexts.tr("Connection removed from Windows.")));self.notice.show()
            else:
                remote,letter,*rest=value;self.result_remote=remote;note=rest[0] if rest else ''
                if kind=='share_address':
                    affected,oldroot,newroot=self._address_updates
                    for i,p,path in affected:
                        if i>=0 and hasattr(self.settings,'mappings'):self.settings.mappings.item(i,1).setText(newroot+path[len(oldroot):])
                    self._app_pending=self._app_pending or bool(affected)
                    if hasattr(self.settings,'update_dirty'):self.settings.update_dirty()
                    self.servers.add(server_of(remote));self.persist_addresses()
                    with QSignalBlocker(self.address):self.set_address(server_of(remote))
                    self.app_state.set_state('warning',NetworkSharesTexts.tr("In the app: effective after saving"))
                self.apply_mapping(remote)
                autoconnect.clear_failure(remote,letter)
                if self._connect_old is not None:autoconnect.clear_failure(self._connect_old.remote,self._connect_old.local)
                # Runde nach 0461b (5): Freigabe wieder erreichbar → Wege der geladenen Treffer neu bestimmen.
                from .share_autostart import connected
                connected(self.window_owner if hasattr(self.window_owner,'model') else None)
                #: %1 drive letter.
                message=NetworkSharesTexts.tr("Connected through %1").replace('%1',letter) if letter else NetworkSharesTexts.tr("Connected without drive: in Explorer under “Network”, not under “This PC”.")
                # The note of the connect task is translated here, in the GUI thread.
                if note:message+=' '+text_of(note)
                self.status.set_state('ready',NetworkSharesTexts.tr("In Windows: %1").replace('%1',message));self.notice.set_text(kind='ready',text=message);self.notice.show()
                if self.return_to_mapping:self.accept();return
            if hasattr(self.settings,'probe_mappings'):self.settings.probe_mappings()
            self.refresh()
            if self.controller and hasattr(self.controller,'read_windows'):self.controller.read_windows()
    def failed(self,identifier,kind,text,expired):
        if self.closed:return
        if identifier==self.pending:self.pending=None;self.checked=False;self.show_error(ConfigurationError(text))
        elif identifier==self.action_pending:self.action_pending=None;self.show_error(ConfigurationError(text))
        self.update_actions()
    def app_toggled(self,checked):
        mapping=self.current_mapping()
        if not mapping:
            if checked and self.selected_connection() and self.selected_connection().connected:self.apply_mapping(self.remote())
            return
        same=mapping[1].casefold()==self.remote().casefold()
        if not checked and same:
            #: %1 NAS folder.
            accepted,_=self.confirm(NetworkSharesTexts.tr("Remove storage location"),NetworkSharesTexts.tr("Stop opening %1 through this connection? The Windows connection stays.").replace('%1',self.prefix()))
            if accepted:self._app_pending=True;self.settings.remove_mapping_row(mapping[0]);self.settings.update_dirty();self.app_state.set_state('warning',NetworkSharesTexts.tr("In the app: removal effective after saving"))
            else:
                with QSignalBlocker(self.use_app):self.use_app.setChecked(True)
        elif checked and not same:
            #: %1 current Windows path, %2 new Windows path.
            accepted,_=self.confirm(NetworkSharesTexts.tr("Replace storage location"),NetworkSharesTexts.tr("Opens through %1 today. Replace with %2?").replace('%2',self.remote()).replace('%1',mapping[1]))
            if not accepted:
                with QSignalBlocker(self.use_app):self.use_app.setChecked(False)
            else:self.apply_mapping(self.remote())
    def apply_mapping(self,remote):
        if self.return_to_mapping or not self.use_app.isChecked():return
        mapping=self.current_mapping()
        if mapping:self.settings.mappings.item(mapping[0],1).setText(remote);self.settings.set_mapping_kind(mapping[0],'SMB')
        else:
            row=next((i for i,p,path in self.mapping_rows() if p==self.prefix()),None)
            if row is None:self.settings.add_mapping(self.prefix(),remote,'SMB')
            else:self.settings.mappings.item(row,1).setText(remote);self.settings.set_mapping_kind(row,'SMB')
        self._app_pending=True;self.settings.update_dirty();self.app_state.set_state('warning',NetworkSharesTexts.tr("In the app: effective after saving"),self.prefix()+' → '+remote)
    def connect_share(self):
        if not self.checked or not self.prefix():return
        address=self.address_value()
        if not address or any(char in address for char in '/\\:@ '):self.show_error(ConfigurationError(NetworkSharesTexts.tr("Enter only the name or the IP address of the NAS.")));return
        remote=self.remote();letter=self.letter.currentData() or '';old=self.selected_connection();owner=int(self.winId())
        if self.foreign_connection(old):old=None
        if old and server_of(old.remote)!=server_of(remote):
            self.replace_address(address);return
        if old and old.connected and old.remote.casefold()==remote.casefold() and old.local==letter:
            if self.return_to_mapping:self.result_remote=remote;self.accept()
            return
        username=self.config.username;bound=self.bound_users()
        alternatives=tuple(sorted(self.allowed-{server_of(remote)},key=lambda name:(not self.is_private(name),name)))
        def operation(event):
            from ..drive.windows_shares import connect_as_account
            if old and old.connected:self.backend.disconnect(old)
            try:
                target,note=connect_as_account(self.backend,remote if letter else share_root(remote),letter,owner=owner,
                                               username=username,password=self.account_password(),alternatives=alternatives,bound=bound)
            except SearchError as error:
                # Runde nach 0460g (5b): gescheitertes Verbinden mit Uhrzeit und Grund merken.
                autoconnect.record_failure(old.remote if old else remote,old.local if old else letter,error,source='knopf')
                if old and old.connected:
                    try:self.backend.connect(old.remote,old.local,owner=owner)
                    except SearchError:pass
                raise
            used=target if letter else target+remote[len(share_root(remote)):]
            return used,letter,note
        self._connect_old=old
        self.action_pending=self.run('share_connect',operation);self.update_actions()
    def disconnect_selected(self):
        row=self.selected_connection()
        if row is None or server_of(row.remote) not in self.allowed:return
        affected=[(i,p,path) for i,p,path in self.mapping_rows() if path.casefold().startswith(row.remote.casefold())]
        other=self.foreign_users().get(server_of(row.remote))
        #: %1 name of the other account, %2 drive letter.
        loses=((' '+(NetworkSharesTexts.tr("%1 loses %2.") if row.local else NetworkSharesTexts.tr("%1 loses the connection.")).replace('%2',row.local).replace('%1',other)) if other else '')
        #: %1 NAS folders of the storage locations.
        uses=NetworkSharesTexts.tr("Affected storage locations: %1").replace('%1',', '.join(p for i,p,path in affected)) if affected else NetworkSharesTexts.tr("No storage location uses this connection.")
        # Runde nach 0460g (5a): „entfernen“, weil ``disconnect`` die gespeicherte Verbindung löscht (Flag 1).
        #: %1 drive letter and network path of the connection.
        text=NetworkSharesTexts.tr("%1 is removed from Windows and not connected again at the next start. Files on the NAS stay unchanged.").replace('%1',self.removal_subject(row))
        accepted,remove=self.confirm(NetworkSharesTexts.tr("Remove Windows connection"),text+loses+' '+uses, NetworkSharesTexts.tr("Remove these storage locations as well") if affected and hasattr(self.settings,'mappings') else '')
        if not accepted:return
        self._disconnect_remove=affected if remove else [];self._removed=row
        self.action_pending=self.run('share_disconnect',lambda event:self.backend.disconnect(row));self.update_actions()
    @staticmethod
    def removal_subject(row):
        """Die Rückfrage nennt den vollen Pfad (5e): „W: (\\\\nas.example\\docker)“ bzw. der Pfad allein."""
        return f'{row.local} ({row.remote})' if row.local else row.remote
    def change_address(self):
        row=self.selected_connection()
        if row is None:return
        from .field_dialog import FieldDialog
        from .kit import TextField
        dialog=FieldDialog(self,NetworkSharesTexts.tr("Change address"),NetworkSharesTexts.tr("NAS address"),TextField(self.address_value()))
        if dialog.exec()!=QDialog.DialogCode.Accepted:return
        self.replace_address(dialog.value())
    def replace_address(self,address):
        row=self.selected_connection()
        if row is None or not address or any(c in address for c in '/\\:@ '):return
        oldroot=share_root(row.remote);newroot='\\\\'+address+'\\'+oldroot.strip('\\').split('\\')[1]
        affected=[(i,p,path) for i,p,path in self.mapping_rows() if path.casefold()==oldroot.casefold() or path.casefold().startswith(oldroot.casefold()+'\\')]
        #: %1 drive letter, %2 NAS folders of the storage locations or “none”.
        accepted,_=self.confirm(NetworkSharesTexts.tr("Change address"),NetworkSharesTexts.tr("Reconnect connection %1. These storage locations follow after saving: %2").replace('%2',', '.join(p for i,p,path in affected) or NetworkSharesTexts.tr("none")).replace('%1',row.local))
        if not accepted:return
        owner=int(self.winId());remote=newroot+row.remote[len(oldroot):];username=self.config.username
        def operation(event):
            self.backend.disconnect(row)
            try:self.backend.connect(remote,row.local,owner=owner,username=username,password=self.account_password())
            except SearchError:
                try:self.backend.connect(row.remote,row.local,owner=owner)
                except SearchError:pass
                raise
            return remote,row.local
        self._address_updates=(affected,oldroot,newroot)
        self.action_pending=self.run('share_address',operation);self.update_actions()
    def done(self,result):
        self.closed=True
        timer=self.__dict__.get('probe_timer');tree=self.__dict__.get('tree')
        if timer:timer.stop()
        if tree:tree.stop()
        if not self._build_complete and not self._building_contents:
            self._content_steps.close();self._build_complete=True
        if self.controller:
            for identifier in (self.pending,self.action_pending,self.access_pending):
                if identifier is not None:self.controller.cancel_task(identifier)
        super().done(result)
