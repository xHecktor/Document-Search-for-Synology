"""Shared storage table and actions for settings and the setup assistant."""
from PySide6.QtCore import QObject, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QHeaderView, QTableWidget, QTableWidgetItem, QDialog
from .kit import TableWidget, Button, STATE_ROLE, TextField
from .theme import set_enabled
from .message_dialog import MessageBox
from ..errors import SearchError


class StorageMappingsTexts(QObject):
    pass


#: Role of the status key in the "Check status" column (keys below, ``probe`` for a check result).
STATUS_KEY_ROLE = Qt.ItemDataRole.UserRole


def status_text(key):
    """Text of a status key of the storage table; inventory states use the same keys (``drive.inventory``)."""
    return {
        'not_checked': StorageMappingsTexts.tr("Not checked"),
        'not_checked_yet': StorageMappingsTexts.tr("Not checked yet"),
        'target_checked': StorageMappingsTexts.tr("Windows target checked"),
        'not_assigned': StorageMappingsTexts.tr("Not assigned"),
        'query_failed': StorageMappingsTexts.tr("NAS query failed"),
        'checking': StorageMappingsTexts.tr("Checking …"),
        'visibility_unchecked': StorageMappingsTexts.tr("Visibility not checked"),
        'gone': StorageMappingsTexts.tr("Share no longer visible"),
        'new': StorageMappingsTexts.tr("Newly detected"),
    }.get(key, key)


def inventory_note(key):
    """Text of the inventory note (``drive.inventory``): ``query_failed`` or ``read`` with a home suffix."""
    if key == 'query_failed':
        return StorageMappingsTexts.tr("NAS query failed; existing assignments stay unchanged.")
    if not key.startswith('read'):
        return key
    text = StorageMappingsTexts.tr("Shares and visible home subfolders read. Windows folders are assigned only after an explicit selection.")
    suffix = key[len('read'):]
    if suffix == '_home_partial':
        text += StorageMappingsTexts.tr(" Open more home folders through “Select NAS folder”.")
    elif suffix == '_home_failed':
        text += StorageMappingsTexts.tr(" Home subfolders could not be read; shares stay selectable.")
    return text


def source_text(key):
    """Tooltip of a NAS folder from its inventory source key (``observed``)."""
    return {'observed': StorageMappingsTexts.tr("Loaded share path; current visibility not confirmed")}.get(key, key)


def unresolved_drive_text():
    return StorageMappingsTexts.tr("Drive could not be resolved to a UNC path yet. Check the Windows connection.")


def hint_text():
    return StorageMappingsTexts.tr("Windows folders are assigned only when you select them. Without an assignment the app opens files over HTTPS.")


class StorageMappings:
    def paths_page(self, *, intro=True, layout=None):
        if layout is None:
            layout, _ = self.page(StorageMappingsTexts.tr("Storage locations"))
        config = self.config
        if intro:
            note = QLabel(StorageMappingsTexts.tr("Defines how the app opens search results: through the Synology Drive folder on this PC or through a network share. You set up Windows connections to the NAS under “Network shares …”."))
            note.setWordWrap(True)
            layout.addWidget(note)
        self.mappings = TableWidget(0,5,fill=1,key='storage-mappings',widths={2:self.fontMetrics().horizontalAdvance(kind_text('SMB'))+48,3:self.fontMetrics().horizontalAdvance(status_text('visibility_unchecked'))+40});self.mappings.setProperty('fillColumn',1)
        self.local_locations = ()
        self.inventory_snapshot = None
        self.mappings.setHorizontalHeaderLabels(
            [StorageMappingsTexts.tr("NAS folder"), StorageMappingsTexts.tr("Windows path"), StorageMappingsTexts.tr("Access type"), StorageMappingsTexts.tr("Check status"), StorageMappingsTexts.tr("Action")]
        )
        self.mappings.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        self.mappings.horizontalHeader().moveSection(2,1)
        self.mappings.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        with QSignalBlocker(self.mappings.horizontalHeader()):self.mappings.setColumnHidden(4,True)
        self.mapping_columns_timer = QTimer(self.mappings)
        self.mapping_columns_timer.setSingleShot(True)
        self.mapping_columns_timer.timeout.connect(self.refresh_mapping_columns)
        self.mappings.model().dataChanged.connect(lambda *_: self.mapping_columns_timer.start(0))
        from .kit import StatusLine,EmptyState,Banner
        self.storage_loading=StatusLine(state='checking',word=reading_text(),detail=step_text(1));self.storage_loading.hide();layout.addWidget(self.storage_loading)
        self.storage_error=Banner(kind='error',text='');self.storage_error.hide();layout.addWidget(self.storage_error)
        self.storage_empty=EmptyState(StorageMappingsTexts.tr("Reading storage locations …"),'',icon='folder');self.storage_empty.hide();layout.addWidget(self.storage_empty)
        layout.addWidget(self.mappings, 1)
        for kind, mappings in (
            ("local", config.local_mappings),
            ("SMB", config.smb_mappings),
        ):
            for mapping in mappings:
                self.add_mapping(mapping.share_prefix, mapping.windows_root, kind)
        from .flow_layout import FlowLayout
        actions = QWidget()
        row = FlowLayout(actions, spacing=4)
        self.mapping_actions = []
        for key, label, callback in (
            ("add", StorageMappingsTexts.tr("Add …"), lambda: self.edit_mapping(False)),
            ("edit", StorageMappingsTexts.tr("Edit …"), lambda: self.edit_mapping(True)),
            ("remove", StorageMappingsTexts.tr("Remove …"), self.remove_mapping),
        ):
            button = Button(label,danger=key=="remove")
            button.setProperty("primary", False)
            button.clicked.connect(callback)
            if key != "add":
                self.mapping_actions.append(button)
                set_enabled(button, False, StorageMappingsTexts.tr("Select a matching entry first or finish the running task."))
            row.addWidget(button)
        self.mappings.itemSelectionChanged.connect(lambda: [set_enabled(button, self.mappings.currentRow() >= 0, StorageMappingsTexts.tr("Select an assignment first.")) for button in self.mapping_actions])
        for title, callback in ((StorageMappingsTexts.tr("Check again"), self.test_mapping),
                                (StorageMappingsTexts.tr("Refresh NAS folders"), self.mapping_suggestions_requested.emit)):
            button = Button(title)
            button.clicked.connect(callback)
            row.addWidget(button)
        # "Manage network shares …" sits in the "Windows sign-ins" block.
        self.network_shares_button = Button(StorageMappingsTexts.tr("Set up network shares …"))
        self.network_shares_button.clicked.connect(self.setup_network_shares)
        row.addWidget(self.network_shares_button)
        self.network_shares_button.setVisible(not hasattr(self,'tabs'))
        self.mappings.cellDoubleClicked.connect(lambda *_:self.edit_mapping(True))
        self._probe_inputs={}
        self.mappings.itemChanged.connect(self.mapping_modified)
        from .theme import Reason
        reason = Reason(tuple(row.itemAt(i).widget() for i in range(row.count())))
        row._button_reason = reason
        layout.addWidget(actions)
        layout.addWidget(reason)
        # No hint line for disabled buttons; the reason is in the tooltip.
        reason.setMaximumHeight(0)
        self.suggestions_status = QLabel(hint_text())
        self.suggestions_status.setWordWrap(True)
        layout.addWidget(self.suggestions_status)

    def edit_mapping(self, existing=False, *, prefill=None):
        """Add or edit a storage location; ``prefill=(folder, path, kind)`` from "Map as
        storage location …" of the network shares."""
        from .mapping_dialog import MappingDialog
        row = self.mappings.currentRow() if existing else -1
        if existing and row < 0:
            return
        if prefill is not None:
            dialog = MappingDialog(self, *prefill)
        else:
            dialog = MappingDialog(self,
                self.mappings.item(row, 0).text() if row >= 0 and self.mappings.item(row,0).data(Qt.ItemDataRole.UserRole)!='suggestion' else "",
                self.mapping_root(row) if row >= 0 else "",
                self.mapping_kind(row) if row >= 0 else "local")
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        prefix, root, kind = dialog.prefix.text().strip(), dialog.root.text().strip(), dialog.kind.currentData()
        selected=getattr(dialog,'existing_row',None)
        if selected is not None:row=selected
        if row<0:row=next((i for i in range(self.mappings.rowCount()) if self.mappings.item(i,0).text()==prefix),-1)
        if row < 0:
            self.add_mapping(prefix, root, kind)
        else:
            self.mappings.item(row, 0).setText(prefix)
            if self.mappings.item(row,0).data(Qt.ItemDataRole.UserRole)=='suggestion':self.mappings.item(row,0).setData(Qt.ItemDataRole.UserRole,None)
            self.mappings.removeCellWidget(row,3);self.mappings.removeCellWidget(row,4)
            self.mappings.item(row, 1).setText(root)
            self.set_mapping_kind(row,kind)
            self.set_mapping_status(row, "target_checked" if getattr(dialog, "accepted_checked", False) else "not_checked_yet")
        self.mappings.setCurrentCell(self.mappings.rowCount()-1 if row<0 else row,0);self.test_mapping()

    def add_mapping(self, prefix="/home/Drive", root="", kind="local"):
        index = self.mappings.rowCount()
        self.mappings.insertRow(index)
        self.mappings.setItem(index, 0, QTableWidgetItem(prefix))
        self.mappings.setItem(index, 1, QTableWidgetItem(root))
        self.mappings.item(index, 1).setToolTip(root+('\n'+unresolved_drive_text() if kind=='SMB' and root and not root.startswith('\\\\') else ''))
        state_item=QTableWidgetItem();state_item.setData(STATE_ROLE,'neutral');self.mappings.setItem(index,3,state_item)
        self.set_mapping_status(index,'not_checked' if root else 'not_assigned')
        self.set_mapping_kind(index,kind)
        self.update_dirty()

    def mapping_root(self,row):
        item=self.mappings.item(row,1)
        if item is None:return ''
        path=item.data(Qt.ItemDataRole.UserRole)
        text=item.text()
        return path if path and text.startswith(path+' (') and text.endswith(')') else text

    def mapping_kind(self,row):
        item=self.mappings.item(row,2)
        return item.data(Qt.ItemDataRole.UserRole) if item else '—'

    def set_mapping_status(self,row,key,text=None):
        """Status column: ``key`` stays in the item (``STATUS_KEY_ROLE``), the text is translated."""
        item=self.mappings.item(row,3)
        item.setData(STATUS_KEY_ROLE,key);item.setText(status_text(key) if text is None else text)

    def mapping_status(self,row):
        item=self.mappings.item(row,3)
        return item.data(STATUS_KEY_ROLE) if item else None

    def set_mapping_kind(self,row,kind):
        item=QTableWidgetItem(kind_text(kind))
        item.setData(Qt.ItemDataRole.UserRole,kind);self.mappings.setItem(row,2,item)

    def remove_mapping_row(self,index):
        if self.mappings.item(index,0).data(Qt.ItemDataRole.UserRole)=='detected':
            self.mappings.item(index,1).setText('');self.set_mapping_status(index,'not_assigned');self.set_mapping_kind(index,'—')
        else:self.mappings.removeRow(index)
        self.update_dirty()

    def remove_mapping(self):
        index=self.mappings.currentRow()
        if index<0:return
        from .message_dialog import MessageDialog,StandardButton
        from ..drive.windows_shares import WindowsShares,share_root
        backend=getattr(self,'share_backend',None) or WindowsShares();path=self.mapping_root(index);remote=backend.resolve(path) if __import__('os').name=='nt' else path
        root=share_root(remote);others=any(i!=index and (share_root(self.mapping_root(i)).casefold()==root.casefold() or self.mapping_kind(i)=='SMB' and not share_root(self.mapping_root(i))) for i in range(self.mappings.rowCount()))
        #: %1 is a NAS folder such as /home/Drive.
        text=StorageMappingsTexts.tr("Remove the assignment for %1? The files stay unchanged.").replace('%1',self.mappings.item(index,0).text())
        dialog=MessageDialog(self,StorageMappingsTexts.tr("Remove assignment"),text,StandardButton.Yes|StandardButton.Cancel,StandardButton.Cancel,checkbox_text=StorageMappingsTexts.tr("Also remove from Windows") if root and not others else '',captions={StandardButton.Yes:StorageMappingsTexts.tr("Remove")})
        if dialog.exec()!=QDialog.DialogCode.Accepted or dialog.chosen!=StandardButton.Yes:return
        if dialog.checkbox_checked():
            try:
                from ..drive.windows_shares import mapping_connection
                connection=mapping_connection(backend,path)
                if connection is not None:backend.disconnect(connection)
            except SearchError as error:MessageBox.warning(self,StorageMappingsTexts.tr("Windows connection"),str(error));return
        self.remove_mapping_row(index)

    def mark_inherited(self):
        """Subfolders of an assignment show "via /home"."""
        from .kit import tokens
        mapped=[(self.mappings.item(row,0).text().rstrip('/'),row) for row in range(self.mappings.rowCount())
                if self.mappings.item(row,0) and self.mapping_kind(row) in ('local','SMB') and self.mapping_root(row).strip()]
        with QSignalBlocker(self.mappings):
            for row in range(self.mappings.rowCount()):
                item=self.mappings.item(row,2);prefix=self.mappings.item(row,0).text() if self.mappings.item(row,0) else ''
                if item is None or self.mapping_kind(row) in ('local','SMB'):continue
                parent=max((p for p,_ in mapped if prefix.startswith(p+'/')),key=len,default='')
                #: %1 is the assigned parent NAS folder.
                text=StorageMappingsTexts.tr("via %1").replace('%1',parent) if parent else ''
                if item.text()!=text:
                    item.setText(text)
                    item.setData(Qt.ItemDataRole.ForegroundRole,tokens.palette(self.mappings).color('muted') if parent else None)

    def refresh_mapping_columns(self,*args):
        self.mark_inherited()
        with QSignalBlocker(self.mappings.horizontalHeader()):
            self.mappings.setColumnHidden(4,not any(self.mappings.item(row,4) and self.mappings.item(row,4).text() for row in range(self.mappings.rowCount())))
        self.mappings.column_layout().schedule()

    def apply_inventory(self, snapshot, *, probe=True):
        dirty_ready = self._dirty_ready
        self._dirty_ready = False
        try:
            with QSignalBlocker(self.mappings):
                self._apply_inventory(snapshot)
        finally:
            self._dirty_ready = dirty_ready
        if probe and not snapshot.step:
            self.probe_mappings()

    def apply_shares(self, shares):
        """One row per detected share; an assigned folder is checked later."""
        existing = {
            self.mappings.item(row, 0).text(): row
            for row in range(self.mappings.rowCount())
        }
        for entry in shares:
            prefix = entry["path"]
            if any(part in {"#recycle", "@eaDir"} for part in prefix.split("/")):
                continue
            if prefix not in existing:
                self.add_mapping(prefix, "", "—")
                index = self.mappings.rowCount() - 1
                existing[prefix] = index
            index = existing[prefix]
            self.mappings.item(index,0).setData(Qt.ItemDataRole.UserRole,'detected')
            mapped = bool(self.mapping_root(index).strip())
            self.set_mapping_status(index,
                "not_checked"
                if mapped
                and entry["status"]
                not in {"gone", "query_failed", "visibility_unchecked"}
                else entry["status"]
            )
            self.mappings.item(index, 0).setToolTip(source_text(entry.get("source", "")))

    def settle_statuses(self, snapshot):
        """After the last step no row keeps the state of a running check."""
        states={entry['path']:entry['status'] for entry in snapshot.shares}
        for row in range(self.mappings.rowCount()):
            prefix=self.mappings.item(row,0).text()
            if prefix in states and self.mapping_root(row).strip():
                self.set_mapping_status(row,'query_failed' if snapshot.failed else 'not_checked')
            elif self.mapping_status(row)=='checking':self.set_mapping_status(row,'visibility_unchecked')

    def _apply_inventory(self, snapshot):
        self.inventory_snapshot = snapshot
        if snapshot.failed:
            for row in range(self.mappings.rowCount()):
                self.set_mapping_status(row, "query_failed")
        self.set_storage_loading(snapshot.step)
        self.storage_error.set_text(kind='error',text=inventory_note(snapshot.note) if snapshot.failed else '');self.storage_error.setVisible(snapshot.failed)
        self.local_locations = snapshot.local
        self.apply_shares(snapshot.shares)
        self.suggestions_status.setText(hint_text())
        if not snapshot.step:
            self.settle_statuses(snapshot)
        self.refresh_mapping_columns()
        if not snapshot.step:
            self.order_mapping_rows()
            for row in range(self.mappings.rowCount()):
                item=self.mappings.item(row,3)
                item.setData(STATE_ROLE,'error' if snapshot.failed else 'neutral')
        if snapshot.step:
            for row in range(self.mappings.rowCount()):
                self.set_mapping_status(row,"checking");self.mappings.item(row,3).setData(STATE_ROLE,"checking")

    def set_account_loading(self,name=''):
        """Account switch: table grayed out with "read for <account> …" until the answer."""
        self.mappings.setEnabled(not name)
        if name:
            #: %1 is an account name.
            self.storage_loading.set_state('checking',StorageMappingsTexts.tr("Reading storage locations for %1 …").replace('%1',name),'')
            self.storage_loading.show();self.storage_empty.hide()
        elif not getattr(self,'_inventory_step',0):
            self.storage_loading.hide()

    def set_storage_loading(self,step=0):
        self._inventory_step=step
        if not step:self.mappings.setEnabled(True)
        self.storage_loading.setVisible(bool(step))
        if step:
            self.storage_loading.set_state('checking',reading_text(),step_text(step))
            with QSignalBlocker(self.mappings):
                for row in range(self.mappings.rowCount()):
                    self.set_mapping_status(row, 'checking')
                    self.mappings.item(row, 3).setData(STATE_ROLE, 'checking')
        self.storage_empty.setVisible(bool(step) and self.mappings.rowCount()==0)
        self.mappings.setVisible(self.mappings.rowCount()>0 or not step)

    def setup_network_shares(self,prefix=''):
        from .network_shares_dialog import NetworkSharesDialog
        if not isinstance(prefix,str):prefix=''
        if not prefix and self.mappings.currentRow()>=0:prefix=self.mappings.item(self.mappings.currentRow(),0).text()
        NetworkSharesDialog(self,prefix=prefix if isinstance(prefix,str) else '').exec()

    def test_mapping(self):
        index = self.mappings.currentRow()
        if index < 0:
            return
        prefix, path = (
            self.mappings.item(index, 0).text(),
            self.mapping_root(index),
        )
        if not path:
            self.suggestions_status.setText(StorageMappingsTexts.tr("Explicitly select a Windows path first."))
            return
        self.suggestions_status.setText(StorageMappingsTexts.tr("Checking the assignment in the background …"))
        self.mapping_check_requested.emit(prefix, path)

    def mapping_modified(self,item):
        if not getattr(self,'_dirty_ready',False) or item.column() not in (0,1,2):return
        row=item.row()
        if any(self.mappings.item(row,column) is None for column in range(4)):return
        prefix=self.mappings.item(row,0).text();path=self.mapping_root(row);key=(prefix,path,self.mapping_kind(row))
        if getattr(self,'_probe_inputs',{}).get(row)==key:return
        self._probe_inputs[row]=key
        self.set_mapping_status(row,'not_checked' if path else 'not_assigned')
        self.mappings.item(row,3).setData(STATE_ROLE,'neutral')
        if path:self.mapping_check_requested.emit(prefix,path)

    def order_mapping_rows(self):
        selected=self.mappings.item(self.mappings.currentRow(),0)
        selected=selected.text() if selected else ''
        rows=[[self.mappings.takeItem(row,column) for column in range(self.mappings.columnCount())] for row in range(self.mappings.rowCount())]
        rows.sort(key=lambda items:(not bool(items[1] and items[1].text()),items[0].text().casefold()))
        from PySide6.QtGui import QBrush
        from .kit import tokens
        with QSignalBlocker(self.mappings):
            for row,items in enumerate(rows):
                assigned=bool(items[1] and items[1].text())
                for column,item in enumerate(items):
                    if item is not None:
                        item.setForeground(QBrush(tokens.palette(self).color('text' if assigned else 'muted')));self.mappings.setItem(row,column,item)
                if items[0].text()==selected:self.mappings.setCurrentCell(row,0)
        self._probe_inputs={}

    def mapping_targets(self):
        for row in range(self.mappings.rowCount()):
            path = self.mapping_root(row)
            if path:
                yield self.mappings.item(row, 0).text(), path

    def probe_mappings(self):
        for prefix, path in self.mapping_targets():
            self.mapping_check_requested.emit(prefix, path)

    def mapping_checked(self, prefix, path, available):
        from ..drive.share_probe import ShareProbe
        result=available if isinstance(available,ShareProbe) else ShareProbe('ready' if available else 'unreachable')
        for row in range(self.mappings.rowCount()):
            if self.mappings.item(row,0).text()==prefix and self.mapping_root(row)==path:
                with QSignalBlocker(self.mappings):
                    self.set_mapping_status(row,'probe',result.text);item=self.mappings.item(row,3);item.setToolTip(result.reason_text)
                    item.setData(STATE_ROLE,'ready' if result.readable else 'neutral' if result.state=='unchecked' else 'error')
                    target=self.mappings.item(row,1);target.setData(Qt.ItemDataRole.UserRole,path)
                    target.setText(path+(' ('+result.route+')' if path.startswith('\\\\') and result.readable and result.route else ''))
                    target.setToolTip(path+('\n'+unresolved_drive_text() if self.mapping_kind(row)=='SMB' and not path.startswith('\\\\') else '')+('\n'+result.reason_text if result.reason else ''))

    def storage_values(self):
        values={'local_mappings':[], 'smb_mappings':[]}
        for row in range(self.mappings.rowCount()):
            kind=self.mapping_kind(row);root=self.mapping_root(row).strip()
            if kind not in ('local','SMB') or not root:continue
            values['local_mappings' if kind=='local' else 'smb_mappings'].append(dict(share_prefix=self.mappings.item(row,0).text(),windows_root=root))
        values['network_shares']={'servers':list(getattr(self,'network_servers',self.config.network_servers)), 'not_this_nas':list(getattr(self,'network_not_this_nas',self.config.network_not_this_nas))}
        return values


def kind_text(kind):
    """Access type text of a mapping kind key (``local``, ``SMB``; ``—`` is empty)."""
    return {'local':'Synology Drive','SMB':StorageMappingsTexts.tr("Network share")}.get(kind,'')


def reading_text():
    return StorageMappingsTexts.tr("Reading storage locations")


def step_text(step):
    """Loading step 1 to 3: shares, home folders, index."""
    names=(StorageMappingsTexts.tr("Shares"),StorageMappingsTexts.tr("Home folders"),StorageMappingsTexts.tr("Index"))
    #: %1 is the current step, %2 the step name.
    return StorageMappingsTexts.tr("Step %1 of 3: %2").replace('%2',names[step-1]).replace('%1',str(step))


class StoragePage(StorageMappings, QWidget):
    mapping_suggestions_requested=Signal()
    mapping_check_requested=Signal(str,str)
    changed=Signal()

    def __init__(self,window,*,inspect_only=False):
        super().__init__()
        self.config=window.config;self._dirty_ready=False
        self.url=TextField(self.config.dsm_url);self.username=TextField(self.config.username)
        self.url.setParent(self);self.username.setParent(self);self.url.hide();self.username.hide()
        self.paths_page();self._dirty_ready=True
        from .storage_controller import StorageController
        self.storage_controller=StorageController(window,dialog=self)
        self.mapping_suggestions_requested.connect(self.storage_controller.refresh)
        self.mapping_check_requested.connect(self.storage_controller.test)
        self.mappings.itemChanged.connect(self.update_dirty)
        self.inspect_only=inspect_only

    def page(self,name):
        return QVBoxLayout(self),None

    def update_dirty(self,*_):
        if self._dirty_ready:self.changed.emit()

    def mapping_checked(self, prefix, path, available):
        super().mapping_checked(prefix, path, available)
        # The assistant's completion state tracks reachability as well as edits.
        self.update_dirty()

    def opened(self):
        if not self.inspect_only:self.storage_controller.opened(self)

    def stop(self):
        for identifier in tuple(self.storage_controller.owned):self.storage_controller.cancel_task(identifier)
