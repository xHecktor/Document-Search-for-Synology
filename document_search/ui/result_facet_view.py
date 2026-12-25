"""Present result-facet counts and labels in the filter sidebar."""

from PySide6.QtCore import QObject, QTimer

from ..search.result_filters import OWNER_UNKNOWN
from .kit import tokens
from .result_filter_labels import fill
from .result_load_metrics import measure_load
from .scrolling import scroll_parent
from .. import observations


class ResultFacetTexts(QObject):
    pass


def retain_counts(previous, incoming):
    return dict.fromkeys(previous, 0) | incoming


class ResultFacetView:
    def show_photo_facet(self, field, available):
        config = getattr(self.window(), 'config', None)
        setting = 'photos_show_' + field.removeprefix('photo_')
        return available and getattr(config, setting, True)

    @measure_load('facets')
    def set_facets(self, values):
        from .photo_filters import photo_fields

        # All photo fields, also as long as the groups of "Photos" have not been built.
        signature = values, self.current, tuple(self.show_photo_facet(field, True) for field in photo_fields())
        previous = getattr(self, '_presented_facets', None)
        if previous == signature:
            return
        observations.count('result_filters_rebuilt')
        self._presented_facets = signature
        previous_values, previous_selection = previous[:2] if previous else (None, None)
        old_categories, old_extensions, old_shares = self.category_counts, self.extension_counts, self.share_counts
        old_owners = self.owner_counts, self.owner_names
        old_labels = self.drive_label_counts
        area = scroll_parent(self)
        position = area.verticalScrollBar().value() if area else None
        recycle = str(values.get('recycle', 0))
        if self.recycle_count.text() != recycle:
            self.recycle_count.setText(recycle)
            self.update_recycle_tooltip()
        self.show_account_and_source_counts(values, previous_selection)
        availability = values.get('availability', {})
        if previous_values is None or availability != previous_values.get('availability', {}):
            self.availability.update_counts(availability)
        self.remember_counts(values, previous_selection)
        self.restoring = True
        try:
            if self.selection_changed(previous_selection, 'owners') or old_owners != (self.owner_counts, self.owner_names):
                self.sync_owners()
            if self.selection_changed(previous_selection, 'drive_labels') or old_labels != self.drive_label_counts:
                self.sync_drive_labels()
            self.sync_photo_facets()
            if self.selection_changed(previous_selection, 'categories') or old_categories != self.category_counts:
                self.sync_list(self.categories, self.category_counts, self.current.categories, "category")
            if self.selection_changed(previous_selection, 'extensions') or old_extensions != self.extension_counts:
                # While typing, keep selections already made since the last facet job.
                endings = (self.extension_choices.checked_values() if self.extension_timer.isActive()
                           else self.current.extensions.split(","))
                self.sync_list(self.extension_choices, self.extension_counts,
                               tuple(ending.strip() for ending in endings if ending.strip()), "extension")
            if self.selection_changed(previous_selection, 'shares') or old_shares != self.share_counts:
                self.sync_list(self.shares, self.share_counts, self.current.shares, "share")
        finally:
            self.restoring = False
        if any(self.photo_terms.values()) and self.translate_photo_terms(self.current) != self.current:
            # Stored tag/place/person words, once matching entries are loaded.
            QTimer.singleShot(0, self, lambda: self.restore(self.translate_photo_terms(self.current)))
        if self.current.extensions and set(old_extensions) != set(self.extension_counts):
            self.update_chips()
        if area and area.verticalScrollBar().value() != position:
            area.verticalScrollBar().setValue(position)

    def selection_changed(self, previous, *fields):
        """Has the user's choice for one of ``fields`` changed since the last counts (or are there none yet)?"""
        return previous is None or any(getattr(previous, field) != getattr(self.current, field) for field in fields)

    def show_account_and_source_counts(self, values, previous_selection):
        account_counts = values.get('accounts', {})
        if self.selection_changed(previous_selection, 'account_id') or account_counts != self.account_counts:
            self.account_counts = account_counts
            self.set_account_selection(self.current.account_id)
        source_counts = values.get('sources', {})
        if self.selection_changed(previous_selection, 'match_source') or source_counts != self.source_counts:
            self.source_counts = source_counts
            self.set_match_sources(self.match_source.checked_values())

    def remember_counts(self, values, previous_selection):
        """Values seen before stay in the lists with 0 while the same search loads more results."""
        from .photo_filters import photo_fields

        self.category_counts = retain_counts(self.category_counts, values["categories"])
        self.extension_counts = retain_counts(self.extension_counts, values["extensions"])
        self.share_counts = retain_counts(self.share_counts, values["shares"])
        old_folders = self.known.get("folders", {})
        self.known["folders"] = retain_counts(old_folders, values.get("folders", {}))
        if old_folders != self.known["folders"] or self.selection_changed(previous_selection, 'folders', 'excluded_folders'):
            self.shares.set_folders(self.known["folders"], self.current.folders, self.current.excluded_folders)
        self.owner_counts = values.get('owners', {})
        self.drive_label_counts = values.get('drive_labels', {})
        self.owner_names = values.get('owner_names', {})
        incoming_photos = values.get('photos', {})
        previous_photos = getattr(self, 'photo_counts', {})
        self.photo_counts = {field: retain_counts(previous_photos.get(field, {}), incoming_photos.get(field, {}))
                             for field in photo_fields()}

    def sync_owners(self):
        selected = self.current.owners
        self.owner_choices.sync(self.owner_counts, selected, labels={OWNER_UNKNOWN: ResultFacetTexts.tr('not specified')})
        self.owner_row.set_visible(len(self.owner_counts) > 1 or bool(selected))

    def decorate_owner(self, key, box):
        text = self.owner_names.get(key, box.text())
        if box.toolTip() != text:
            box.setToolTip(text)

    def drive_label_name(self, key):
        return self.drive_label_catalog.get(key, {}).get('name') or fill(ResultFacetTexts.tr('Label %1'), str(key))

    def set_drive_label_catalog(self, catalog):
        if self.drive_label_catalog == catalog:
            return
        self.drive_label_catalog = catalog
        self.sync_drive_labels()
        if self.current.drive_labels:
            self.update_chips()

    def sync_drive_labels(self):
        selected = self.current.drive_labels
        keys = set(self.drive_label_counts) | set(selected)
        self.drive_label_choices.sync(self.drive_label_counts, selected,
                                      labels={key: self.drive_label_name(key) for key in keys})
        self.drive_label_row.set_visible(bool(keys))

    def decorate_drive_label(self, key, box):
        from .icons import color_dot

        color = self.drive_label_catalog.get(key, {}).get('color') or tokens.palette(box).label_fallback
        if box.property('labelColor') != color:
            box.setProperty('labelColor', color)
            box.setIcon(color_dot(color))

    @measure_load('facets_photos')
    def sync_photo_facets(self):
        from .photo_filters import CAPTURE, PHOTO_GROUPS, capture_fields, capture_labels, group_labels

        if self.photo_groups is None:
            return  # ``ensure_photo_groups`` syncs when it builds them
        shown = {}
        photo_counts = getattr(self, 'photo_counts', {})
        previous_counts = getattr(self, '_shown_photo_counts', {})
        pending = getattr(self, '_pending_photo_facets', {})
        for field, (_, choices) in self.photo_facets.items():
            counts = photo_counts.get(field, {})
            selected = getattr(self.current, field)
            selection_changed = set(selected) != set(choices.checked_values())
            if selection_changed or counts != previous_counts.get(field, {}):
                if not selection_changed and len(counts) > 8:
                    pending[field] = choices, counts
                else:
                    pending.pop(field, None)
                    choices.sync(counts, selected)
            if self.show_photo_facet(field, bool(counts or selected)):
                shown[field] = len(counts)
        exif = {field: shown[field] for field in capture_fields() if field in shown}
        top = {field: shown[field] for field in PHOTO_GROUPS if field in shown}
        if exif:
            top[CAPTURE] = len(exif)
        old_exif, old_top = getattr(self, '_shown_photo_groups', ({}, {}))
        if exif != old_exif:
            self.photo_capture.sync(exif, (), capture_labels(), capture_fields(), update_selection=False)
        if top != old_top:
            self.photo_groups.sync(top, (), group_labels(), (*PHOTO_GROUPS, CAPTURE), update_selection=False)
        if pending:
            self._pending_photo_facets = pending
            timer = getattr(self, '_photo_facet_timer', None)
            if timer is None:
                timer = self._photo_facet_timer = QTimer(self)
                timer.setSingleShot(True)
                timer.timeout.connect(self.sync_next_photo_facet)
            if not timer.isActive():
                timer.start(1)
        self._shown_photo_counts = photo_counts
        self._shown_photo_groups = exif, top
        self.update_photo_states()

    @measure_load('facets_photos')
    def sync_next_photo_facet(self):
        # Creating checkboxes for several large Photos groups in a single
        # callback can stall the entire GUI. Apply one group per timer tick.
        pending = self._pending_photo_facets
        if not pending:
            return
        field = next(iter(pending))
        choices, counts = pending.pop(field)
        restoring, self.restoring = self.restoring, True
        try:
            choices.sync(counts, getattr(self.current, field))
        finally:
            self.restoring = restoring
        if pending:
            self._photo_facet_timer.start(1)

    def photo_group_state(self, fields):
        from PySide6.QtCore import Qt

        counts = getattr(self, 'photo_counts', {})
        chosen = [field for field in fields if getattr(self.current, field)]
        if not chosen:
            return Qt.CheckState.Unchecked
        complete = all(counts.get(field) and counts[field].keys() <= set(getattr(self.current, field))
                       for field in fields if counts.get(field) or getattr(self.current, field))
        return Qt.CheckState.Checked if complete else Qt.CheckState.PartiallyChecked

    def update_photo_states(self):
        from .photo_filters import group_fields, group_row

        for owner in (self.photo_groups, self.photo_capture):
            if owner is None:
                continue
            for key in owner.entries:
                box = group_row(owner, key).checkbox
                state = self.photo_group_state(group_fields(key))
                if box.checkState() != state:
                    blocked = box.blockSignals(True)
                    box.setTristate(True)
                    box.setCheckState(state)
                    box.blockSignals(blocked)

    def choose_photo_group(self, key):
        """Click on a group's checkbox: select all entries, or clear them when all are selected."""
        from dataclasses import replace
        from PySide6.QtCore import Qt
        from .photo_filters import group_fields

        fields = group_fields(key)
        counts = getattr(self, 'photo_counts', {})
        clear = self.photo_group_state(fields) == Qt.CheckState.Checked
        self.restore(replace(self.current, **{field: () if clear else tuple(counts.get(field, {}))
                                               for field in fields}))

    def translate_photo_terms(self, filters):
        """Take over stored search words for tag, place and person as checkboxes.

        Without a matching entry the value is kept and appears as a chip.
        """
        from dataclasses import replace
        from ..photos.metadata import PLACE_SEPARATOR
        from .photo_filters import PHOTO_TERMS

        counts = getattr(self, 'photo_counts', {})
        changes = {}
        for name, field in PHOTO_TERMS:
            wanted = getattr(filters, name).strip().casefold()
            if not wanted:
                continue
            matches = tuple(key for key in counts.get(field, {})
                            if key.casefold() == wanted or key.rsplit(PLACE_SEPARATOR, 1)[-1].strip().casefold() == wanted)
            if matches:
                changes[name] = ''
                changes[field] = tuple(dict.fromkeys((*getattr(filters, field), *matches)))
        return replace(filters, **changes) if changes else filters
