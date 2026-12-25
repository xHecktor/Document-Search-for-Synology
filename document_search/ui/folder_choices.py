"""Lazy folder facets from loaded hit metadata, within the shared outer scroll area."""

from .facet_choices import FacetChoices
from PySide6.QtCore import QObject, Qt


class FolderChoicesTexts(QObject):
    pass


class FolderChoices(FacetChoices):
    def __init__(self, parent=None):
        super().__init__(parent, expandable=True)
        self.folder_counts = {}
        self.selected_folders = set()
        self.excluded_folders=set()
        self.groups = {}
        self.selected_shares=set()
        self.changed.connect(self.choose_shares)

    def sync(self, counts, selected=(), labels=None, order=None):
        self.selected_shares=set(selected)
        super().sync(counts, selected, labels, order, update_selection=False)
        self.update_states()
        self.refresh_visibility()
        for key, toggle in self.toggles.items():
            if not toggle.property("folder_connected"):
                toggle.setProperty("folder_connected", True)
                #: %1 name of the shared folder.
                toggle.setAccessibleName(FolderChoicesTexts.tr(
                    "Expand subfolders of %1; sets no filter").replace("%1", key))
                toggle.toggled.connect(
                    lambda enabled, k=key: (
                        self.populate("/" + k, self.bodies[k]) if enabled else None
                    )
                )

    def set_folders(self, counts, selected, excluded=()):
        selected, excluded = set(selected), set(excluded)
        if counts == self.folder_counts and selected == self.selected_folders and excluded == self.excluded_folders:
            return
        changed = {path.rsplit('/', 1)[0] for path in counts.keys() | self.folder_counts.keys()
                   if counts.get(path) != self.folder_counts.get(path)}
        changed.update(path.rsplit('/', 1)[0] for path in self.selected_folders ^ selected)
        self.folder_counts = counts
        self.selected_folders = selected
        self.excluded_folders = excluded
        changed_groups = self.groups.keys() & changed
        for prefix in changed_groups:
            self.populate(prefix, self.groups[prefix].parentWidget(), update_states=False)
        self.update_states()
        for prefix in changed_groups:
            self.groups[prefix].refresh_visibility()

    def populate(self, prefix, body, *, update_states=True):
        keys = {
            path: count
            for path, count in self.folder_counts.items()
            if path.rsplit("/", 1)[0] == prefix
        }
        if prefix not in self.groups:
            group = FacetChoices(body, expandable=True)
            body.layout().addWidget(group)
            self.groups[prefix] = group
            group.changed.connect(lambda g=group: self.choose_folders(g))
        group = self.groups[prefix]
        group.sync(
            keys,
            tuple(
                path
                for path in self.selected_folders
                if path.rsplit("/", 1)[0] == prefix
            ),
            {path: path.rsplit("/", 1)[-1] for path in keys},
            update_selection=False,
        )
        if update_states:
            self.update_states()
            group.refresh_visibility()
        for key, toggle in group.toggles.items():
            if not toggle.property("folder_connected"):
                toggle.setProperty("folder_connected", True)
                toggle.setAccessibleName(FolderChoicesTexts.tr("Expand subfolders; sets no filter"))
                toggle.toggled.connect(
                    lambda enabled, k=key, g=group: (
                        self.populate(k, g.bodies[k]) if enabled else None
                    )
                )

    def checked_values(self):return tuple(sorted(self.selected_shares))

    def choose_shares(self):
        for key,box in self.checkboxes.items():
            previous=box.property('folderState')
            if previous is None or previous==box.checkState().value:continue
            if box.checkState()==Qt.CheckState.Unchecked:self.selected_shares.discard(key)
            else:self.selected_shares.add(key)
            self.selected_folders={path for path in self.selected_folders if not path.startswith('/'+key+'/')}
            self.excluded_folders={path for path in self.excluded_folders if not path.startswith('/'+key+'/')}
        self.update_states()

    def share_state(self,key):
        inside='/'+key+'/'
        if key in self.selected_shares:
            partial=any(path.startswith(inside) for path in self.excluded_folders)
            return Qt.CheckState.PartiallyChecked if partial else Qt.CheckState.Checked
        partial=any(path.startswith(inside) for path in self.selected_folders)
        return Qt.CheckState.PartiallyChecked if partial else Qt.CheckState.Unchecked
    def folder_state(self,path):
        def within(roots):return any(path==root or path.startswith(root+'/') for root in roots)
        def above(roots):return any(root.startswith(path+'/') for root in roots)
        if within(self.excluded_folders):return Qt.CheckState.Unchecked
        if path.split('/')[1] in self.selected_shares or within(self.selected_folders):
            return Qt.CheckState.PartiallyChecked if above(self.excluded_folders) else Qt.CheckState.Checked
        return Qt.CheckState.PartiallyChecked if above(self.selected_folders) else Qt.CheckState.Unchecked
    def update_states(self):
        for key,box in self.checkboxes.items():self.set_state(box, self.share_state(key))
        for group in self.groups.values():
            for path,box in group.checkboxes.items():self.set_state(box, self.folder_state(path))

    @staticmethod
    def set_state(box, state):
        if box.checkState() == state and box.property('folderState') == state.value:
            return
        blocked = box.blockSignals(True)
        box.setTristate(True)
        box.setCheckState(state)
        box.setProperty('folderState', state.value)
        box.blockSignals(blocked)

    def choose_folders(self, group):
        for path,box in group.checkboxes.items():
            if box.property('folderState')==box.checkState().value:continue
            self.selected_folders={root for root in self.selected_folders if root!=path and not root.startswith(path+'/')}
            self.excluded_folders={root for root in self.excluded_folders if root!=path and not root.startswith(path+'/')}
            if box.checkState()!=Qt.CheckState.Unchecked:self.selected_folders.add(path)
            elif path.split('/')[1] in self.selected_shares or any(path.startswith(root+'/') for root in self.selected_folders):self.excluded_folders.add(path)
        self.update_states();self.changed.emit()
