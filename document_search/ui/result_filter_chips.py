"""Render active local filters and keep the header reset count in sync."""

from dataclasses import replace
from datetime import date

from PySide6.QtCore import QObject, Qt

from ..formatting import date_text
from ..search.facets import CATEGORIES
from ..search.result_filters import PHOTO_FACETS, ResultFilters
from ..storage_status import availability_text
from .kit import Chip
from .layout_items import take_widget
from .result_filter_labels import category_labels, extension_label, fill, filter_labels, source_labels


class ResultFilterChipTexts(QObject):
    pass


def value_labels():
    """Captions of stored filter values, keyed by the value."""
    return {
        'files': ResultFilterChipTexts.tr('Files'), 'directories': ResultFilterChipTexts.tr('Folders'),
        **source_labels(),
        'local': ResultFilterChipTexts.tr('Available locally'),
        'online': ResultFilterChipTexts.tr('Drive, not downloaded yet'),
        'smb': ResultFilterChipTexts.tr('Reachable via SMB'),
        'browser': ResultFilterChipTexts.tr('Web browser only'),
        'True': ResultFilterChipTexts.tr('Yes'), 'False': ResultFilterChipTexts.tr('No'),
    }


def map_labels():
    return {'map_bounds': ResultFilterChipTexts.tr('Map section'),
            'photo_without_location': ResultFilterChipTexts.tr('Photos without location')}


SPECIAL = {'extensions', 'categories', 'shares', 'folders', 'excluded_folders', 'availability'}
DATE_KEYS = frozenset({'date_from', 'date_to', 'created_from', 'created_to', 'captured_from', 'captured_to'})
MAP_KEYS = frozenset({'map_bounds', 'photo_without_location'})


def map_photo_name(panel, token):
    view = getattr(getattr(panel.window(), 'tiles', None), 'photo_map', None)
    return next((point['name'] for point in getattr(view, 'points', ()) if point['id'] == token), '')


CHIP_KEY = 'filter_key'
CHIP_MEMBER = 'filter_member'


def _add(panel, chip, key, member=''):
    """Add a chip that names its filter by key, so checks need not read its caption."""
    chip.setProperty(CHIP_KEY, key)
    chip.setProperty(CHIP_MEMBER, member)
    panel.chips.addWidget(chip)


def chip_keys(panel):
    """The (key, member) pairs of the active result-filter chips, in display order."""
    widgets = (panel.chips.itemAt(index).widget() for index in range(panel.chips.count()))
    return [(widget.property(CHIP_KEY), widget.property(CHIP_MEMBER)) for widget in widgets if widget is not None]


def update_chips(panel):
    while panel.chips.count():
        take_widget(panel.chips, 0, retire=True)

    categories = category_labels()
    types = [categories[key] for key in panel.current.categories]
    remaining = set(panel.selected_endings())
    for key in CATEGORIES:
        members = panel.group_members(key)
        if members and members <= remaining and (key != 'other' or members <= panel.extension_counts.keys()):
            types.append(categories[key])
            remaining.difference_update(members)
    types.extend(extension_label(ext) for ext in sorted(remaining))
    if types:
        chip = Chip(fill(ResultFilterChipTexts.tr('File type: %1'), ', '.join(types)), removable=True)
        chip.removed.connect(lambda: panel.restore(replace(panel.current, extensions='', categories=())))
        chip.clicked.connect(panel.focus_types)
        _add(panel, chip, 'types')

    locations = (*panel.current.shares, *panel.current.folders)
    if locations:
        # Some subfolders of a chosen folder are excluded.
        caption = (ResultFilterChipTexts.tr('NAS folders: %1 (partial)') if panel.current.excluded_folders
                   else ResultFilterChipTexts.tr('NAS folders: %1'))
        text = fill(caption, ', '.join(path.rstrip('/').rsplit('/', 1)[-1] for path in locations))
        chip = Chip(panel.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, 310), removable=True)
        chip.setMaximumWidth(360)
        chip.setToolTip(fill(caption, ', '.join(locations)))
        chip.label.setMinimumWidth(0)
        chip.removed.connect(lambda: panel.restore(replace(panel.current, shares=(), folders=(), excluded_folders=())))
        chip.clicked.connect(panel.focus_storage)
        _add(panel, chip, 'locations')

    if panel.current.availability != 'all':
        chip = Chip(fill(ResultFilterChipTexts.tr('Availability: %1'), availability_text(panel.current.availability)),
                    removable=True)
        chip.removed.connect(lambda: panel.remove_filter('availability'))
        chip.clicked.connect(panel.focus_availability)
        _add(panel, chip, 'availability')

    defaults = ResultFilters().to_dict()
    labels = filter_labels()
    values = value_labels()
    for key, value in panel.current.to_dict(save=False).items():
        if key in SPECIAL or value == defaults.get(key, ''):
            continue
        if key == 'map_group':
            name = map_photo_name(panel, value[0]) if len(value) == 1 else ''
            chip = Chip(fill(ResultFilterChipTexts.tr('Map photo: %1'), name) if name
                        else ResultFilterChipTexts.tr('Map group: %Ln photo(s)', '', len(value)), removable=True)
            chip.removed.connect(lambda: panel.remove_filter('map_group'))
            _add(panel, chip, key, name)
            continue
        if key in MAP_KEYS:
            chip = Chip(map_labels()[key], removable=True)
            chip.removed.connect(lambda filter_key=key: panel.remove_filter(filter_key))
            _add(panel, chip, key)
            continue
        members = value if isinstance(value, (tuple, list)) else (value,)
        if key in PHOTO_FACETS and len(members) > 12:
            chip = Chip(fill(ResultFilterChipTexts.tr('%1: %2 selected'), labels.get(key, PHOTO_FACETS[key]), str(len(members))), removable=True)
            chip.removed.connect(lambda filter_key=key: panel.remove_filter(filter_key))
            _add(panel, chip, key)
            continue
        for member in members:
            display = values.get(str(member), str(member))
            if key in {'min_bytes', 'max_bytes'}:
                display = getattr(panel, key).text()
            elif key in DATE_KEYS:
                try:
                    display = date_text(date.fromisoformat(member))
                except (TypeError, ValueError):
                    pass
            elif key == 'account_id':
                account = panel.accounts.get(member)
                display = account.name if account is not None else ResultFilterChipTexts.tr('Unknown account')
            elif key == 'owners':
                from ..search.result_filters import OWNER_UNKNOWN
                display = ResultFilterChipTexts.tr('not specified') if member == OWNER_UNKNOWN else member
            elif key == 'drive_labels':
                display = panel.drive_label_name(member)
            elif key == 'photos_only':
                display = ResultFilterChipTexts.tr('Synology Photos')
            elif key == 'exclude_recycle':
                display = values['False'] if value else values['True']
            caption = labels.get(key, ResultFilterChipTexts.tr('Show recycle bin') if key == 'exclude_recycle' else key)
            chip = Chip(fill(ResultFilterChipTexts.tr('%1: %2'), caption, display[:28]), removable=True)
            chip.setToolTip(display)
            chip.removed.connect(lambda filter_key=key, item=member: panel.remove_member(filter_key, item))
            _add(panel, chip, key, str(member))

    show_chip_count(panel, panel.chips.count())


def show_chip_count(panel, count):
    panel.active_bar.setVisible(count > 0)
    panel.reset_button.setText(fill(ResultFilterChipTexts.tr('Reset (%1)'), str(count)))
    panel.reset_button.setVisible(count > 0)
