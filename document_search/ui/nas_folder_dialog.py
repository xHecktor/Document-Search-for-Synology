"""Lazy, read-only browsing of the current account's FileStation folders."""
from .kit import Button

from .theme import set_enabled

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QDialog, QTreeWidgetItem, QDialogButtonBox

from .kit import TreeWidget, Section, Hint, EmptyState, Banner, Form, PathLabel, tokens
from .dialog_kit import dialog_layout,section as content_section,StandardButtons

class NasFolderTexts(QObject):
    pass


class NasFolderDialog(QDialog):
    def __init__(self, service, submit, cancel, parent=None, *, network_settings=None):
        super().__init__(parent)
        self.service, self.submit, self.cancel_task = service, submit, cancel
        self.network_settings=network_settings;self.network_probe=None;self.network_checked=None
        self.pending = {}
        self.closed = False
        self.nodes = 0
        self.setWindowTitle(NasFolderTexts.tr("Choose NAS folder"))
        self.resize(650, 480)
        layout=dialog_layout(self)
        note = Hint(NasFolderTexts.tr(
            "Expand and choose NAS folders. Then choose the matching Windows folder. “Shared with me” in Drive can contain virtual shares; only folders actually visible through File Station appear here."))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.tree = TreeWidget()
        self.tree.setHeaderLabel(NasFolderTexts.tr("NAS folder"))
        self.tree.itemExpanded.connect(self.expand)
        self.tree.itemActivated.connect(self.activate)
        self.tree.currentItemChanged.connect(self.selection_changed)
        section=content_section(layout,NasFolderTexts.tr("NAS folder"),expand=True);section.add(self.tree,1)
        self.empty=EmptyState(NasFolderTexts.tr("No folders yet"),NasFolderTexts.tr("Loading shares …"),icon='folder');section.add(self.empty,1);self.tree.hide()
        self.status_banner=Banner(kind="info",text=NasFolderTexts.tr("Loading shares …"));self.status=self.status_banner.text
        self.status.setWordWrap(True)
        layout.addWidget(self.status_banner)
        self.retry = Button(NasFolderTexts.tr("Reload"))
        self.retry.clicked.connect(self.retry_selected)
        self.buttons = StandardButtons(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(NasFolderTexts.tr("Use folder"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(NasFolderTexts.tr("Cancel"))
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
            self.setWindowTitle(NasFolderTexts.tr("Set up network shares"))
            note.setText(NasFolderTexts.tr("Expand and choose NAS shares. Windows checks the proposed UNC path read-only; its existing sign-in is used."))
            self.tree.setHeaderLabels([NasFolderTexts.tr("NAS folder"),NasFolderTexts.tr("Existing mapping")])
            self.network_section=Section(NasFolderTexts.tr("Network share"));form=Form();self.network_section.add(form)
            self.network_path=PathLabel('',wrap=True);check=Button(NasFolderTexts.tr("Check reachability"));check.clicked.connect(self.check_network)
            form.add_row(NasFolderTexts.tr("Windows path"),self.network_path,check)
            layout.insertWidget(layout.indexOf(self.status_banner),self.network_section)
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(NasFolderTexts.tr("Add mapping"))
            self.selection_changed()

    def selection_changed(self, *args):
        if self.network_settings is not None:
            self.network_checked=None
            if self.network_probe is not None:self.cancel_task(self.network_probe);self.network_probe=None
            if hasattr(self,'network_path'):
                item=self.tree.currentItem();data=item.data(0,Qt.ItemDataRole.UserRole) if item else {}
                path=self.selected_path();target=self.unc_path(path) if path else ''
                self.network_path.setText(target)
                #: %1 Windows path of the existing mapping.
                self.status_banner.set_text(kind='info',text=NasFolderTexts.tr("Already mapped: %1").replace('%1',data['mapping']) if data and data.get('mapping') else NasFolderTexts.tr("Checking whether the Windows path is reachable …") if target else NasFolderTexts.tr("Choose a NAS folder."))
                if target:QTimer.singleShot(0,self,self.check_network)
            set_enabled(self.buttons.button(QDialogButtonBox.StandardButton.Ok),False,NasFolderTexts.tr("Choose a reachable folder."))
            return
        set_enabled(self.buttons.button(QDialogButtonBox.StandardButton.Ok), bool(self.selected_path()), NasFolderTexts.tr("Choose a NAS folder first."))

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
        self.status.setText(NasFolderTexts.tr("Loading folders …"))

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
            if not self.closed and identifier==self.network_probe:
                self.network_probe=None
                self.share_probed(*value)
            return
        context = self.pending.pop(identifier, None)
        if self.closed or context is None:
            return
        parent, offset = context
        rows = value if parent is None else value["folders"]
        if parent is not None:
            self.remove_placeholders(parent)
        target = parent or self.tree.invisibleRootItem()
        existing = {target.child(i).data(0, Qt.ItemDataRole.UserRole)["path"]
                    for i in range(target.childCount())}
        for row in rows:
            if any(part in {"#recycle","@eaDir"} for part in row.get("path","").split("/")):continue
            if row["path"] in existing:
                continue
            if self.nodes >= 5000:
                self.status.setText(NasFolderTexts.tr("The selection contains 5000 folders. Please choose the part of the tree you need."))
                return
            target.addChild(self.folder_item(row))
            existing.add(row["path"])
            self.nodes += 1
        if parent is not None and value["next_offset"] is not None:
            more = QTreeWidgetItem([NasFolderTexts.tr("Load more folders … (double-click)")])
            more.setData(0, Qt.ItemDataRole.UserRole,
                         dict(kind="more", path="", offset=value["next_offset"]))
            parent.addChild(more)
        self.tree.setVisible(bool(self.tree.topLevelItemCount()));self.empty.setVisible(not self.tree.topLevelItemCount())
        self.empty.set_text(NasFolderTexts.tr("No NAS folders"),NasFolderTexts.tr("No visible shares were found for this account."))
        self.status.setText(NasFolderTexts.tr("Choose or expand a folder. No files are loaded."))

    def failed(self, identifier, kind, text, expired):
        if kind=='network_share_probe':
            if not self.closed and identifier==self.network_probe:
                self.network_probe=None;self.network_checked=None;self.status_banner.set_text(kind='error',text=NasFolderTexts.tr("The network share could not be checked. Check the share and Windows access rights."))
            return
        self.pending.pop(identifier, None)
        if not self.closed:
            #: %1 error message.
            self.status.setText(NasFolderTexts.tr("%1 To try again, select the folder and choose “Reload”.").replace("%1", text))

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
            if self.network_settings.mapping_kind(row) not in {'local','SMB'}:continue
            try:mapping=PathMapping(table.item(row,0).text(),table.item(row,1).text());candidate=mapping.candidate(path)
            except Exception:continue
            if candidate:return candidate
        return ''

    @staticmethod
    def remove_placeholders(parent):
        """The folder is loaded: remove "Expand to load …" and "Load more folders …"."""
        for index in reversed(range(parent.childCount())):
            data = parent.child(index).data(0, Qt.ItemDataRole.UserRole)
            if not data or data["kind"] == "more":
                parent.takeChild(index)
        data = parent.data(0, Qt.ItemDataRole.UserRole)
        parent.setData(0, Qt.ItemDataRole.UserRole, dict(data, loaded=True))

    def folder_item(self, row):
        item = QTreeWidgetItem([row.get("name") or row["path"]])
        item.setData(0, Qt.ItemDataRole.UserRole,
                     dict(kind="folder", path=row["path"], loaded=False))
        item.setToolTip(0, row["path"])
        item.addChild(QTreeWidgetItem([NasFolderTexts.tr("Expand to load …")]))
        if self.network_settings is not None:
            mapping=self.existing_mapping(row['path'])
            if mapping:
                from PySide6.QtGui import QBrush
                data=item.data(0,Qt.ItemDataRole.UserRole);item.setData(0,Qt.ItemDataRole.UserRole,dict(data,mapping=mapping));item.setText(1,mapping)
                for column in (0,1):item.setForeground(column,QBrush(tokens.palette(self).muted))
        return item

    def share_probed(self,path,target,available):
        if path!=self.selected_path():return
        self.network_checked=(path,target) if available else None
        notice=self.mapping_notice(path)
        self.status_banner.set_text(kind='info' if available and notice else 'ready' if available else 'error',text=notice if available and notice else NasFolderTexts.tr("Windows network share reachable. Add the mapping to use it.") if available else NasFolderTexts.tr("Network share not reachable. Check the share name and Windows access rights."))
        set_enabled(self.buttons.button(QDialogButtonBox.StandardButton.Ok),bool(available),NasFolderTexts.tr("Confirm the reachability first."))

    def mapping_notice(self,path):
        table=self.network_settings.mappings
        for row in range(table.rowCount()):
            prefix=table.item(row,0).text().rstrip('/')
            kind=self.network_settings.mapping_kind(row)
            if kind not in {'local','SMB'}:continue
            local=kind=='local'
            target=table.item(row,1).text()
            if path==prefix:
                #: %1 NAS folder, %2 Windows path.
                text=NasFolderTexts.tr("%1 is already mapped locally (%2). The network share is added as well.") if local else NasFolderTexts.tr("%1 is already mapped through a network share (%2). The network share is added as well.")
                return text.replace('%2',target).replace('%1',path)
            if path.startswith(prefix+'/'):
                #: %1 mapped NAS folder that contains the chosen folder.
                text=NasFolderTexts.tr("Inside %1 (mapped locally). The network share then applies to this subfolder.") if local else NasFolderTexts.tr("Inside %1 (mapped through a network share). The network share then applies to this subfolder.")
                return text.replace('%1',prefix)
            if prefix.startswith(path.rstrip('/')+'/'):
                #: %1 mapped NAS folder inside the chosen folder.
                text=NasFolderTexts.tr("Contains %1 (mapped locally). Its own mapping keeps priority for that subfolder.") if local else NasFolderTexts.tr("Contains %1 (mapped through a network share). Its own mapping keeps priority for that subfolder.")
                return text.replace('%1',prefix)
        return ''

    def check_network(self):
        from ..drive.inventory import path_available
        if self.closed or self.network_probe is not None:return
        path=self.selected_path();target=self.unc_path(path)
        if not target:return
        self.network_checked=None;set_enabled(self.buttons.button(QDialogButtonBox.StandardButton.Ok),False,NasFolderTexts.tr("Checking reachability."))
        self.status_banner.set_text(kind='info',text=NasFolderTexts.tr("Checking the Windows network share read-only …"))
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
