"""Shared storage table and actions for settings and the setup assistant."""
from PySide6.QtCore import QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QHeaderView, QTableWidget, QTableWidgetItem, QDialog, QFileDialog
from .kit import TableWidget, Button, STATE_ROLE, ProgressBar, TextField
from .theme import set_enabled
from .message_dialog import MessageBox
from ..errors import SearchError


class StorageMappings:
    def paths_page(self, *, intro=True, layout=None):
        if layout is None:
            layout, _ = self.page("Speicherorte")
        config = self.config
        if intro:
            note = QLabel('Legt fest, wie die App Suchergebnisse öffnet: über den Ordner von Synology Drive auf diesem PC oder über eine Netzwerkfreigabe. Windows-Verbindungen zur NAS richtest du unter „Netzwerkfreigaben …“ ein.')
            note.setWordWrap(True)
            layout.addWidget(note)
        self.mappings = TableWidget(0,5,fill=1,key='storage-mappings',widths={2:self.fontMetrics().horizontalAdvance('Netzwerkfreigabe')+48,3:self.fontMetrics().horizontalAdvance('Sichtbarkeit nicht geprüft')+40});self.mappings.setProperty('fillColumn',1)
        self.local_locations = ()
        self.inventory_snapshot = None
        self.mappings.setHorizontalHeaderLabels(
            ["NAS-Ordner", "Windows-Pfad", "Zugriffsart", "Prüfstatus", "Aktion"]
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
        self.storage_loading=StatusLine('checking','Speicherorte werden gelesen','Schritt 1 von 3: Freigaben');self.storage_loading.hide();layout.addWidget(self.storage_loading)
        self.storage_error=Banner('error','');self.storage_error.hide();layout.addWidget(self.storage_error)
        self.storage_empty=EmptyState('Speicherorte werden gelesen …','',icon='folder');self.storage_empty.hide();layout.addWidget(self.storage_empty)
        layout.addWidget(self.mappings, 1)
        for kind, mappings in (
            ("Lokal", config.local_mappings),
            ("SMB", config.smb_mappings),
        ):
            for mapping in mappings:
                self.add_mapping(mapping.share_prefix, mapping.windows_root, kind)
        from .flow_layout import FlowLayout
        actions = QWidget()
        row = FlowLayout(actions, spacing=4)
        self.mapping_actions = []
        for label, callback in (
            ("Hinzufügen …", lambda: self.edit_mapping(False)),
            ("Bearbeiten …", lambda: self.edit_mapping(True)),
            ("Entfernen …", self.remove_mapping),
        ):
            button = Button(label,danger=label=="Entfernen …")
            button.setProperty("primary", False)
            button.clicked.connect(callback)
            if label != "Hinzufügen …":
                self.mapping_actions.append(button)
                set_enabled(button, False)
            row.addWidget(button)
        self.mappings.itemSelectionChanged.connect(lambda: [set_enabled(button, self.mappings.currentRow() >= 0, 'Zuerst eine Zuordnung auswählen.') for button in self.mapping_actions])
        for title, callback in (('Erneut prüfen', self.test_mapping),
                                ('NAS-Ordner aktualisieren', self.mapping_suggestions_requested.emit)):
            button = Button(title)
            button.clicked.connect(callback)
            row.addWidget(button)
        # Teil M2: „Netzwerkfreigaben verwalten …“ sitzt im Block „Windows-Anmeldungen“.
        self.network_shares_button = Button('Netzwerkfreigaben einrichten …')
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
        # Teil M2: keine Hinweiszeile für gesperrte Knöpfe; der Grund steht im Tooltip.
        reason.setMaximumHeight(0)
        self.suggestions_status = QLabel("Windows-Ordner werden nur zugeordnet, wenn du sie auswählst. Ohne Zuordnung öffnet die App Dateien über HTTPS.")
        self.suggestions_status.setWordWrap(True)
        layout.addWidget(self.suggestions_status)

    def edit_mapping(self, existing=False, *, prefill=None):
        """Speicherort hinzufügen/bearbeiten; ``prefill=(Ordner, Pfad, Art)`` aus „Als
        Speicherort zuordnen …“ der Netzwerkfreigaben (Teil M5)."""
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
                self.mapping_kind(row) if row >= 0 else "Lokal")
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
            self.mappings.item(row, 3).setText("Windows-Ziel geprüft" if getattr(dialog, "accepted_checked", False) else "Noch nicht geprüft")
        self.mappings.setCurrentCell(self.mappings.rowCount()-1 if row<0 else row,0);self.test_mapping()

    def add_mapping(self, prefix="/home/Drive", root="", kind="Lokal"):
        index = self.mappings.rowCount()
        self.mappings.insertRow(index)
        self.mappings.setItem(index, 0, QTableWidgetItem(prefix))
        self.mappings.setItem(index, 1, QTableWidgetItem(root))
        self.mappings.item(index, 1).setToolTip(root+('\nLaufwerk konnte noch nicht in einen UNC-Pfad aufgelöst werden. Windows-Verbindung prüfen.' if kind=='SMB' and root and not root.startswith('\\\\') else ''))
        state_item=QTableWidgetItem('Nicht geprüft' if root else 'Nicht zugeordnet');state_item.setData(STATE_ROLE,'neutral');self.mappings.setItem(index,3,state_item)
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

    def set_mapping_kind(self,row,kind):
        item=QTableWidgetItem({'Lokal':'Synology Drive','SMB':'Netzwerkfreigabe'}.get(kind,''))
        item.setData(Qt.ItemDataRole.UserRole,kind);self.mappings.setItem(row,2,item)

    def remove_mapping_row(self,index):
        if self.mappings.item(index,0).data(Qt.ItemDataRole.UserRole)=='detected':
            self.mappings.item(index,1).setText('');self.mappings.item(index,3).setText('Nicht zugeordnet');self.set_mapping_kind(index,'—')
        else:self.mappings.removeRow(index)
        self.update_dirty()

    def remove_mapping(self):
        index=self.mappings.currentRow()
        if index<0:return
        from .message_dialog import MessageDialog,StandardButton
        from ..drive.windows_shares import WindowsShares,share_root
        backend=getattr(self,'share_backend',None) or WindowsShares();path=self.mapping_root(index);remote=backend.resolve(path) if __import__('os').name=='nt' else path
        root=share_root(remote);others=any(i!=index and (share_root(self.mapping_root(i)).casefold()==root.casefold() or self.mapping_kind(i)=='SMB' and not share_root(self.mapping_root(i))) for i in range(self.mappings.rowCount()))
        dialog=MessageDialog(self,'Zuordnung entfernen',f'Zuordnung für {self.mappings.item(index,0).text()} entfernen? Die Dateien bleiben erhalten.',StandardButton.Yes|StandardButton.Cancel,StandardButton.Cancel,checkbox_text='Auch aus Windows entfernen' if root and not others else '',captions={StandardButton.Yes:'Entfernen'})
        if dialog.exec()!=QDialog.DialogCode.Accepted or dialog.chosen!=StandardButton.Yes:return
        if dialog.checkbox_checked():
            try:
                from ..drive.windows_shares import mapping_connection
                connection=mapping_connection(backend,path)
                if connection is not None:backend.disconnect(connection)
            except SearchError as error:MessageBox.warning(self,'Windows-Verbindung',str(error));return
        self.remove_mapping_row(index)

    def mark_inherited(self):
        """Unterordner einer Zuordnung zeigen „über /home“ (Entwurf 0451d, Marke 3)."""
        from .kit import tokens
        mapped=[(self.mappings.item(row,0).text().rstrip('/'),row) for row in range(self.mappings.rowCount())
                if self.mappings.item(row,0) and self.mapping_kind(row) in ('Lokal','SMB') and self.mapping_root(row).strip()]
        with QSignalBlocker(self.mappings):
            for row in range(self.mappings.rowCount()):
                item=self.mappings.item(row,2);prefix=self.mappings.item(row,0).text() if self.mappings.item(row,0) else ''
                if item is None or self.mapping_kind(row) in ('Lokal','SMB'):continue
                parent=max((p for p,_ in mapped if prefix.startswith(p+'/')),key=len,default='')
                text=f'über {parent}' if parent else ''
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

    def _apply_inventory(self, snapshot):
        self.inventory_snapshot = snapshot
        if snapshot.failed:
            for row in range(self.mappings.rowCount()):
                self.mappings.item(row, 3).setText("NAS-Abfrage fehlgeschlagen")
        self.set_storage_loading(snapshot.step)
        self.storage_error.set_text('error',snapshot.note if snapshot.failed else '');self.storage_error.setVisible(snapshot.failed)
        self.local_locations = snapshot.local
        existing = {
            self.mappings.item(row, 0).text(): row
            for row in range(self.mappings.rowCount())
        }
        for entry in snapshot.shares:
            prefix = entry["path"]
            if any(part in {"#recycle", "@eaDir"} for part in prefix.split("/")):
                continue
            if prefix not in existing:
                self.add_mapping(prefix, "", "—")
                index = self.mappings.rowCount() - 1
                self.mappings.item(index, 0).setData(
                    Qt.ItemDataRole.UserRole, "detected"
                )
                existing[prefix] = index
            index = existing[prefix]
            self.mappings.item(index,0).setData(Qt.ItemDataRole.UserRole,'detected')
            mapped = bool(self.mapping_root(index).strip())
            self.mappings.item(index, 3).setText(
                "Nicht geprüft"
                if mapped
                and entry["status"]
                not in {"Freigabe nicht mehr sichtbar", "NAS-Abfrage fehlgeschlagen", "Sichtbarkeit nicht geprüft"}
                else entry["status"]
            )
            self.mappings.item(index, 0).setToolTip(entry.get("source", ""))
        self.suggestions_status.setText("Windows-Ordner werden nur zugeordnet, wenn du sie auswählst. Ohne Zuordnung öffnet die App Dateien über HTTPS.")
        if not snapshot.step:
            states={entry['path']:entry['status'] for entry in snapshot.shares}
            for row in range(self.mappings.rowCount()):
                prefix=self.mappings.item(row,0).text()
                if prefix in states and self.mapping_root(row).strip():
                    self.mappings.item(row,3).setText('NAS-Abfrage fehlgeschlagen' if snapshot.failed else 'Nicht geprüft')
                elif self.mappings.item(row,3).text()=='Wird geprüft …':self.mappings.item(row,3).setText('Sichtbarkeit nicht geprüft')
        self.refresh_mapping_columns()
        if not snapshot.step:
            self.order_mapping_rows()
            for row in range(self.mappings.rowCount()):
                item=self.mappings.item(row,3);text=item.text()
                item.setData(STATE_ROLE,'error' if snapshot.failed else 'neutral')
        if snapshot.step:
            for row in range(self.mappings.rowCount()):
                item=self.mappings.item(row,3);item.setText("Wird geprüft …");item.setData(STATE_ROLE,"checking")

    def set_account_loading(self,name=''):
        """Kontowechsel (Teil M2): Tabelle grau mit „werden für <Konto> gelesen …“ bis zur Antwort."""
        self.mappings.setEnabled(not name)
        if name:
            self.storage_loading.set_state('checking',f'Speicherorte werden für {name} gelesen …','')
            self.storage_loading.show();self.storage_empty.hide()
        elif not getattr(self,'_inventory_step',0):
            self.storage_loading.hide()

    def set_storage_loading(self,step=0):
        self._inventory_step=step
        if not step:self.mappings.setEnabled(True)
        self.storage_loading.setVisible(bool(step))
        if step:
            names=('Freigaben','Home-Ordner','Index')
            self.storage_loading.set_state('checking','Speicherorte werden gelesen',f'Schritt {step} von 3: {names[step-1]}')
            with QSignalBlocker(self.mappings):
                for row in range(self.mappings.rowCount()):
                    item = self.mappings.item(row, 3)
                    item.setText('Wird geprüft …')
                    item.setData(STATE_ROLE, 'checking')
        self.storage_empty.setVisible(bool(step) and self.mappings.rowCount()==0)
        self.mappings.setVisible(self.mappings.rowCount()>0 or not step)

    def setup_network_shares(self,prefix=''):
        from .network_shares_dialog import NetworkSharesDialog
        if not isinstance(prefix,str):prefix=''
        if not prefix and self.mappings.currentRow()>=0:prefix=self.mappings.item(self.mappings.currentRow(),0).text()
        NetworkSharesDialog(self,prefix=prefix if isinstance(prefix,str) else '').exec()

    def select_location(self):
        index=self.mappings.currentRow()
        if index<0:return
        folder=QFileDialog.getExistingDirectory(self,'Lokalen Drive-Ordner wählen')
        if folder:
            self.mappings.item(index,1).setText(folder)
            self.set_mapping_kind(index,'Lokal')
            self.mappings.item(index,3).setText('Noch nicht geprüft')

    def choose_smb(self):
        from .field_dialog import FieldDialog

        index = self.mappings.currentRow()
        if index < 0:
            return
        path, ok = FieldDialog.getText(
            self, "SMB-Pfad auswählen", "UNC-Pfad oder verbundenes Netzlaufwerk"
        )
        if ok and path:
            from ..drive.paths import PathMapping
            from .mapping_dialog import drive_root

            path = drive_root(path)  # Teil R2: „W:“ → „W:\\“
            try:
                PathMapping(self.mappings.item(index, 0).text(), path)
            except SearchError as error:
                MessageBox.warning(self, "Zuordnung", str(error))
                return
            self.mappings.item(index, 1).setText(path)
            self.set_mapping_kind(index,'SMB')
            self.mappings.item(index, 3).setText("Zugeordnet")

    def test_mapping(self):
        index = self.mappings.currentRow()
        if index < 0:
            return
        prefix, path = (
            self.mappings.item(index, 0).text(),
            self.mapping_root(index),
        )
        if not path:
            self.suggestions_status.setText(
                "Zuerst ausdrücklich einen Windows-Pfad auswählen."
            )
            return
        self.suggestions_status.setText("Zuordnung wird im Hintergrund geprüft …")
        self.mapping_check_requested.emit(prefix, path)

    def mapping_modified(self,item):
        if not getattr(self,'_dirty_ready',False) or item.column() not in (0,1,2):return
        row=item.row()
        if any(self.mappings.item(row,column) is None for column in range(4)):return
        prefix=self.mappings.item(row,0).text();path=self.mapping_root(row);key=(prefix,path,self.mapping_kind(row))
        if getattr(self,'_probe_inputs',{}).get(row)==key:return
        self._probe_inputs[row]=key
        self.mappings.item(row,3).setText('Nicht geprüft' if path else 'Nicht zugeordnet')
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
                    item=self.mappings.item(row,3);item.setText(result.text);item.setToolTip(result.reason)
                    item.setData(STATE_ROLE,'ready' if result.readable else 'neutral' if result.state=='unchecked' else 'error')
                    target=self.mappings.item(row,1);target.setData(Qt.ItemDataRole.UserRole,path)
                    target.setText(path+(' ('+result.route+')' if path.startswith('\\\\') and result.readable and result.route else ''))
                    target.setToolTip(path+('\nLaufwerk konnte noch nicht in einen UNC-Pfad aufgelöst werden. Windows-Verbindung prüfen.' if self.mapping_kind(row)=='SMB' and not path.startswith('\\\\') else '')+('\n'+result.reason if result.reason else ''))

    def choose_folder(self):
        index = self.mappings.currentRow()
        if index >= 0:
            folder = QFileDialog.getExistingDirectory(
                self, "Lokalen Drive-Ordner wählen"
            )
            if folder:
                self.mappings.setItem(index, 1, QTableWidgetItem(folder))
                self.set_mapping_kind(index,'Lokal')
                self.mappings.item(index, 3).setText("Zugeordnet")

    def storage_values(self):
        values={'local_mappings':[], 'smb_mappings':[]}
        for row in range(self.mappings.rowCount()):
            kind=self.mapping_kind(row);root=self.mapping_root(row).strip()
            if kind not in ('Lokal','SMB') or not root:continue
            values['local_mappings' if kind=='Lokal' else 'smb_mappings'].append(dict(share_prefix=self.mappings.item(row,0).text(),windows_root=root))
        values['network_shares']={'servers':list(getattr(self,'network_servers',self.config.network_servers)), 'not_this_nas':list(getattr(self,'network_not_this_nas',self.config.network_not_this_nas))}
        return values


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
