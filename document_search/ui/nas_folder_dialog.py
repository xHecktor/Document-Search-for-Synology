"""Lazy, read-only browsing of the current account's FileStation folders."""
from .kit import Button

from .theme import set_enabled

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QTreeWidgetItem, QDialogButtonBox

from .kit import TreeWidget, Section, Hint, EmptyState, Banner, Form, PathLabel, tokens
from .dialog_kit import dialog_layout,section as content_section,StandardButtons

class NasFolderDialog(QDialog):
    def __init__(self, service, submit, cancel, parent=None, *, network_settings=None):
        super().__init__(parent)
        self.service, self.submit, self.cancel_task = service, submit, cancel
        self.network_settings=network_settings;self.network_probe=None;self.network_checked=None
        self.pending = {}
        self.closed = False
        self.nodes = 0
        self.setWindowTitle("NAS-Ordner auswählen")
        self.resize(650, 480)
        layout=dialog_layout(self)
        note = Hint(
            "NAS-Ordner aufklappen und auswählen. Danach den passenden Windows-Ordner wählen. "
            "„Für mich freigegeben“ in Drive kann virtuelle Freigaben enthalten; "
            "hier erscheinen nur tatsächlich über FileStation sichtbare Ordner."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.tree = TreeWidget()
        self.tree.setHeaderLabel("NAS-Ordner")
        self.tree.itemExpanded.connect(self.expand)
        self.tree.itemActivated.connect(self.activate)
        self.tree.currentItemChanged.connect(self.selection_changed)
        section=content_section(layout,'NAS-Ordner',expand=True);section.add(self.tree,1)
        self.empty=EmptyState('Noch keine Ordner','Freigaben werden geladen …',icon='folder');section.add(self.empty,1);self.tree.hide()
        self.status_banner=Banner("info","Freigaben werden geladen …");self.status=self.status_banner.text
        self.status.setWordWrap(True)
        layout.addWidget(self.status_banner)
        self.retry = Button("Erneut laden")
        self.retry.clicked.connect(self.retry_selected)
        self.buttons = StandardButtons(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Ordner übernehmen")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.row.row.insertWidget(0,self.retry);layout.addWidget(self.buttons)
        self.finished.connect(self.stop)
        self.selection_changed()
        self.initial_timer = QTimer(self)
        self.initial_timer.setSingleShot(True)
        self.initial_timer.timeout.connect(self.load_roots)
        self.initial_timer.start(0)
        if network_settings is not None:
            self.setWindowTitle('Netzwerkfreigaben einrichten')
            note.setText('NAS-Freigaben aufklappen und auswählen. Windows prüft den vorgeschlagenen UNC-Pfad nur lesend; seine vorhandene Anmeldung wird verwendet.')
            self.tree.setHeaderLabels(['NAS-Ordner','Vorhandene Zuordnung'])
            self.network_section=Section('Netzwerkfreigabe');form=Form();self.network_section.add(form)
            self.network_path=PathLabel('',wrap=True);check=Button('Erreichbarkeit prüfen');check.clicked.connect(self.check_network)
            form.add_row('Windows-Pfad',self.network_path,check)
            layout.insertWidget(layout.indexOf(self.status_banner),self.network_section)
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Zuordnung hinzufügen')
            self.selection_changed()

    def selection_changed(self, *args):
        if self.network_settings is not None:
            self.network_checked=None
            if self.network_probe is not None:self.cancel_task(self.network_probe);self.network_probe=None
            if hasattr(self,'network_path'):
                item=self.tree.currentItem();data=item.data(0,Qt.ItemDataRole.UserRole) if item else {}
                path=self.selected_path();target=self.unc_path(path) if path else ''
                self.network_path.setText(target)
                self.status_banner.set_text('info','Bereits zugeordnet: '+data['mapping'] if data and data.get('mapping') else 'Erreichbarkeit des Windows-Pfads wird geprüft …' if target else 'NAS-Ordner auswählen.')
                if target:QTimer.singleShot(0,self,self.check_network)
            set_enabled(self.buttons.button(QDialogButtonBox.StandardButton.Ok),False,'Einen erreichbaren Ordner auswählen.')
            return
        set_enabled(self.buttons.button(QDialogButtonBox.StandardButton.Ok), bool(self.selected_path()), 'Zuerst einen NAS-Ordner auswählen.')

    def selected_path(self):
        item = self.tree.currentItem()
        data = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        return data.get("path", "") if data and data["kind"] == "folder" else ""

    def request(self, item=None, offset=0):
        if self.closed or any(context[0] is item for context in self.pending.values()):
            return
        if item is None:
            operation = self.service.locations
        else:
            path = item.data(0, Qt.ItemDataRole.UserRole)["path"]
            operation = lambda event: self.service.folders(path, event, offset=offset)
        identifier = self.submit("storage_folders", operation, self)
        self.pending[identifier] = (item, offset)
        self.status.setText("Ordner werden geladen …")

    def load_roots(self):
        if not self.closed and not self.tree.topLevelItemCount():
            self.request()

    def expand(self, item):
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data and data["kind"] == "folder" and not data.get("loaded"):
            self.request(item)

    def activate(self, item, column):
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data and data["kind"] == "more":
            self.request(item.parent(), data["offset"])

    def retry_selected(self):
        item = self.tree.currentItem()
        data = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if data and data["kind"] == "more":
            self.activate(item, 0)
        elif data and not data.get("loaded"):
            self.request(item)
        elif not self.tree.topLevelItemCount():
            self.request()

    def completed(self, identifier, kind, value):
        if kind=='network_share_probe':
            if self.closed or identifier!=self.network_probe:return
            self.network_probe=None;path,target,available=value
            if path!=self.selected_path():return
            self.network_checked=(path,target) if available else None
            notice=self.mapping_notice(path)
            self.status_banner.set_text('info' if available and notice else 'ready' if available else 'error',notice if available and notice else 'Windows-Netzwerkfreigabe erreichbar. Zum Übernehmen Zuordnung hinzufügen.' if available else 'Netzwerkfreigabe nicht erreichbar. Freigabename und Windows-Zugriffsrechte prüfen.')
            set_enabled(self.buttons.button(QDialogButtonBox.StandardButton.Ok),bool(available),'Zuerst die Erreichbarkeit bestätigen.')
            return
        context = self.pending.pop(identifier, None)
        if self.closed or context is None:
            return
        parent, offset = context
        rows = value if parent is None else value["folders"]
        if parent is not None:
            for index in reversed(range(parent.childCount())):
                data = parent.child(index).data(0, Qt.ItemDataRole.UserRole)
                if not data or data["kind"] == "more":
                    parent.takeChild(index)
            data = parent.data(0, Qt.ItemDataRole.UserRole)
            parent.setData(0, Qt.ItemDataRole.UserRole, dict(data, loaded=True))
        target = parent or self.tree.invisibleRootItem()
        existing = {target.child(i).data(0, Qt.ItemDataRole.UserRole)["path"]
                    for i in range(target.childCount())}
        for row in rows:
            if any(part in {"#recycle","@eaDir"} for part in row.get("path","").split("/")):continue
            if row["path"] in existing:
                continue
            if self.nodes >= 5000:
                self.status.setText("Auswahl enthält 5000 Ordner. Bitte den gewünschten Teilbaum auswählen.")
                return
            item = QTreeWidgetItem([row.get("name") or row["path"]])
            item.setData(0, Qt.ItemDataRole.UserRole,
                         dict(kind="folder", path=row["path"], loaded=False))
            item.setToolTip(0, row["path"])
            item.addChild(QTreeWidgetItem(["Aufklappen zum Laden …"]))
            if self.network_settings is not None:
                mapping=self.existing_mapping(row['path'])
                if mapping:
                    from PySide6.QtGui import QBrush
                    data=item.data(0,Qt.ItemDataRole.UserRole);item.setData(0,Qt.ItemDataRole.UserRole,dict(data,mapping=mapping));item.setText(1,mapping)
                    for column in (0,1):item.setForeground(column,QBrush(tokens.palette(self).muted))
            target.addChild(item)
            existing.add(row["path"])
            self.nodes += 1
        if parent is not None and value["next_offset"] is not None:
            more = QTreeWidgetItem(["Weitere Ordner laden … (Doppelklick)"])
            more.setData(0, Qt.ItemDataRole.UserRole,
                         dict(kind="more", path="", offset=value["next_offset"]))
            parent.addChild(more)
        self.tree.setVisible(bool(self.tree.topLevelItemCount()));self.empty.setVisible(not self.tree.topLevelItemCount())
        self.empty.set_text('Keine NAS-Ordner','Für dieses Konto wurden keine sichtbaren Freigaben gefunden.')
        self.status.setText("Ordner auswählen oder aufklappen. Es werden keine Dateien geladen.")

    def failed(self, identifier, kind, text, expired):
        if kind=='network_share_probe':
            if not self.closed and identifier==self.network_probe:
                self.network_probe=None;self.network_checked=None;self.status_banner.set_text('error','Netzwerkfreigabe konnte nicht geprüft werden. Freigabe und Windows-Zugriffsrechte prüfen.')
            return
        self.pending.pop(identifier, None)
        if not self.closed:
            self.status.setText(text + " Zum Wiederholen den Ordner markieren und „Erneut laden“ wählen.")

    def unc_path(self,path):
        from urllib.parse import urlsplit
        from ..drive.paths import PathMapping
        host=urlsplit(self.service.config.dsm_url).hostname or ''
        if not host or ':' in host or not path:return ''
        target='\\\\'+host+'\\'+path.strip('/').replace('/','\\')
        try:PathMapping(path,target)
        except Exception:return ''
        return target

    def existing_mapping(self,path):
        from ..drive.paths import PathMapping
        table=self.network_settings.mappings
        for row in range(table.rowCount()):
            if self.network_settings.mapping_kind(row) not in {'Lokal','SMB'}:continue
            try:mapping=PathMapping(table.item(row,0).text(),table.item(row,1).text());candidate=mapping.candidate(path)
            except Exception:continue
            if candidate:return candidate
        return ''

    def mapping_notice(self,path):
        table=self.network_settings.mappings
        for row in range(table.rowCount()):
            prefix=table.item(row,0).text().rstrip('/')
            kind=self.network_settings.mapping_kind(row)
            if kind not in {'Lokal','SMB'}:continue
            access='lokal' if kind=='Lokal' else 'über Netzwerkfreigabe'
            target=table.item(row,1).text()
            if path==prefix:return f'{path} ist bereits {access} zugeordnet ({target}). Die Netzwerkfreigabe wird zusätzlich eingetragen.'
            if path.startswith(prefix+'/'):return f'Liegt in {prefix} ({access} zugeordnet). Für diesen Unterordner gilt dann die Netzwerkfreigabe.'
            if prefix.startswith(path.rstrip('/')+'/'):return f'Enthält {prefix} ({access} zugeordnet). Für diesen Unterordner bleibt die eigene Zuordnung vorrangig.'
        return ''

    def check_network(self):
        from ..drive.inventory import path_available
        if self.closed or self.network_probe is not None:return
        path=self.selected_path();target=self.unc_path(path)
        if not target:return
        self.network_checked=None;set_enabled(self.buttons.button(QDialogButtonBox.StandardButton.Ok),False,'Die Erreichbarkeit wird geprüft.')
        self.status_banner.set_text('info','Windows-Netzwerkfreigabe wird nur lesend geprüft …')
        self.network_probe=self.submit('network_share_probe',lambda event:(path,target,path_available(target,event)),self)

    def accept(self):
        if self.network_settings is not None:
            if not self.network_checked or self.network_checked[0]!=self.selected_path():return
            path,target=self.network_checked
            self.network_settings.add_mapping(path,target,'SMB');self.network_settings.update_dirty()
        super().accept()

    def stop(self, *args):
        self.closed = True
        self.initial_timer.stop()
        if self.network_probe is not None:self.cancel_task(self.network_probe);self.network_probe=None
        for identifier in self.pending:
            self.cancel_task(identifier)
        self.pending.clear()
