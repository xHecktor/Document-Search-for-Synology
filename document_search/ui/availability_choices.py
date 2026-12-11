"""Flat, independent availability choices; legacy local input expands on load."""
from PySide6.QtCore import Qt, Signal, QSignalBlocker
from .facet_choices import FacetChoices
from ..storage_status import AVAILABILITY_LABELS, AVAILABILITY_ICONS
from .storage_icons import status_icon

class AvailabilityChoices(FacetChoices):
    currentIndexChanged = Signal(int)
    children = ('synology_pinned', 'local_available')

    def __init__(self, parent=None):
        super().__init__(parent, tristate=True)
        self.keys = ['all', 'synology_pinned', 'local_available', 'online_only', 'smb', 'app_cache', 'unknown']
        # Use the canonical keys from the storage classifier.
        from ..storage_status import AVAILABILITY_FILTERS
        self.keys = ['all'] + [key for _, key in AVAILABILITY_FILTERS if key not in ('all', 'local')]
        self.sync(dict.fromkeys(self.keys[1:], 0), labels=AVAILABILITY_LABELS, order=self.keys[1:])
        for key, box in self.checkboxes.items():
            if key in AVAILABILITY_ICONS: box.setIcon(status_icon(AVAILABILITY_ICONS[key]))
        self.changed.connect(lambda: self.currentIndexChanged.emit(self.currentIndex()))
        self.set_stale_counts({})

    def checked_values(self):
        return tuple(key for key, box in self.checkboxes.items() if box.isChecked())

    def check_state_changed(self, key, state):
        box = self.checkboxes[key]
        if state == Qt.CheckState.PartiallyChecked:
            with QSignalBlocker(box):
                box.setCheckState(Qt.CheckState.Checked)
        self.changed.emit()

    def set_stale_counts(self, counts):
        for key, box in self.checkboxes.items():
            count = counts.get(key, 0) if box.isChecked() else 0
            with QSignalBlocker(box):
                box.setTristate(bool(count))
                if box.isChecked():
                    box.setCheckState(Qt.CheckState.PartiallyChecked if count else Qt.CheckState.Checked)
            box.setToolTip(
                f'{count} Treffer haben ihren Status geändert und bleiben bis zur nächsten Suche sichtbar. '
                'Klicken, um den Filter neu anzuwenden.' if count else AVAILABILITY_LABELS[key]
            )

    def currentData(self):
        values = self.checked_values()
        return values if len(values) > 1 else values[0] if values else 'all'

    def set_values(self, values):
        if isinstance(values, str): values = () if values == 'all' else (values,)
        selected = set(values)
        if 'local' in selected: selected.update(self.children)
        for key, box in self.checkboxes.items():
            with QSignalBlocker(box): box.setChecked(key in selected)
        self.set_stale_counts({})

    def count(self): return len(self.keys)
    def itemData(self, index): return self.keys[index]
    def findData(self, value): return self.keys.index(value) if isinstance(value, str) and value in self.keys else -1
    def currentIndex(self): return self.findData(self.currentData())
    def setCurrentIndex(self, index):
        self.set_values(self.keys[index] if 0 <= index < len(self.keys) else 'all')
        self.currentIndexChanged.emit(index)
    def update_counts(self, counts):
        for key, number in self.numbers.items():
            text = str(counts.get(key, 0))
            if number.text() != text:
                number.setText(text)
    def refresh_visibility(self, *args):
        for row in self.entries.values(): row.show()
        self.more.hide()
