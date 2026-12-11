"""Render active local filters and keep the header reset count in sync."""

from dataclasses import replace

from PySide6.QtCore import Qt

from ..search.facets import CATEGORIES
from ..search.result_filters import PHOTO_FACETS, ResultFilters
from ..storage_status import availability_text
from .kit import Chip
from .layout_items import take_widget
from .result_filter_labels import FILTER_LABELS

TYPES = {'docx': 'Word (DOCX)', 'doc': 'Word (DOC)', 'odt': 'OpenDocument (ODT)'}
VALUES = {
    'files': 'Dateien', 'directories': 'Ordner', 'name': 'Dateiname', 'content': 'Dateiinhalt',
    'both': 'Name und Volltext', 'unknown': 'Nicht zugeordnet', 'local': 'Lokal vorhanden',
    'online': 'Drive, noch nicht heruntergeladen', 'smb': 'Über SMB erreichbar',
    'browser': 'Nur Webbrowser', 'True': 'Ja', 'False': 'Nein',
}
SPECIAL = {'extensions', 'categories', 'shares', 'folders', 'excluded_folders', 'availability'}
MAP_LABELS = {'map_bounds': 'Kartenausschnitt', 'photo_without_location': 'Fotos ohne Ort'}


def map_photo_name(panel, token):
    view = getattr(getattr(panel.window(), 'tiles', None), 'photo_map', None)
    return next((point['name'] for point in getattr(view, 'points', ()) if point['id'] == token), '')


def update_chips(panel):
    while panel.chips.count():
        take_widget(panel.chips, 0, retire=True)

    types = [CATEGORIES[key][0] for key in panel.current.categories]
    remaining = set(panel.selected_endings())
    for key, (title, _) in CATEGORIES.items():
        members = panel.group_members(key)
        if members and members <= remaining and (key != 'other' or members <= panel.extension_counts.keys()):
            types.append(title)
            remaining.difference_update(members)
    types.extend(TYPES.get(ext, ext.upper()) for ext in sorted(remaining))
    if types:
        chip = Chip('Dateityp: ' + ', '.join(types), removable=True)
        chip.removed.connect(lambda: panel.restore(replace(panel.current, extensions='', categories=())))
        chip.clicked.connect(panel.focus_types)
        panel.chips.addWidget(chip)

    locations = (*panel.current.shares, *panel.current.folders)
    if locations:
        suffix = ' (teilweise)' if panel.current.excluded_folders else ''
        text = 'NAS-Ordner: ' + ', '.join(path.rstrip('/').rsplit('/', 1)[-1] for path in locations) + suffix
        chip = Chip(panel.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, 310), removable=True)
        chip.setMaximumWidth(360)
        chip.setToolTip('NAS-Ordner: ' + ', '.join(locations) + suffix)
        chip.label.setMinimumWidth(0)
        chip.removed.connect(lambda: panel.restore(replace(panel.current, shares=(), folders=(), excluded_folders=())))
        chip.clicked.connect(panel.focus_storage)
        panel.chips.addWidget(chip)

    if panel.current.availability != 'all':
        chip = Chip('Verfügbarkeit: ' + availability_text(panel.current.availability), removable=True)
        chip.removed.connect(lambda: panel.remove_filter('availability'))
        chip.clicked.connect(panel.focus_availability)
        panel.chips.addWidget(chip)

    defaults = ResultFilters().to_dict()
    for key, value in panel.current.to_dict(save=False).items():
        if key in SPECIAL or value == defaults.get(key, ''):
            continue
        if key == 'map_group':
            name = map_photo_name(panel, value[0]) if len(value) == 1 else ''
            chip = Chip(f'Kartenfoto: {name}' if name else f'Kartengruppe: {len(value)} Fotos', removable=True)
            chip.removed.connect(lambda: panel.remove_filter('map_group'))
            panel.chips.addWidget(chip)
            continue
        if key in MAP_LABELS:
            chip = Chip(MAP_LABELS[key], removable=True)
            chip.removed.connect(lambda filter_key=key: panel.remove_filter(filter_key))
            panel.chips.addWidget(chip)
            continue
        members = value if isinstance(value, (tuple, list)) else (value,)
        if key in PHOTO_FACETS and len(members) > 12:
            chip = Chip(f'{FILTER_LABELS.get(key, PHOTO_FACETS[key])}: {len(members)} ausgewählt', removable=True)
            chip.removed.connect(lambda filter_key=key: panel.remove_filter(filter_key))
            panel.chips.addWidget(chip)
            continue
        for member in members:
            display = VALUES.get(str(member), str(member))
            if key in {'min_bytes', 'max_bytes'}:
                display = getattr(panel, key).text()
            elif key == 'account_id':
                account = panel.accounts.get(member)
                display = account.name if account is not None else 'Unbekanntes Konto'
            elif key == 'owners':
                from ..search.result_filters import OWNER_UNKNOWN
                display = 'ohne Angabe' if member == OWNER_UNKNOWN else member
            elif key == 'drive_labels':
                display = panel.drive_label_name(member)
            elif key == 'photos_only':
                display = 'Synology Photos'
            elif key == 'exclude_recycle':
                display = 'Nein' if value else 'Ja'
            caption = FILTER_LABELS.get(key, 'Papierkorb einblenden' if key == 'exclude_recycle' else key)
            chip = Chip(f'{caption}: {display[:28]}', removable=True)
            chip.setToolTip(display)
            chip.removed.connect(lambda filter_key=key, item=member: panel.remove_member(filter_key, item))
            panel.chips.addWidget(chip)

    count = panel.chips.count()
    panel.active_bar.setVisible(count > 0)
    panel.reset_button.setText(f'Zurücksetzen ({count})')
    panel.reset_button.setVisible(count > 0)
