"""One label selection control shared by single and complete NAS editors."""
from .kit import Button, ListWidget, TextField
from .theme import LABEL_FALLBACK_COLOR

from .theme import set_margins
from PySide6.QtCore import QObject, Qt, Signal, QEvent, QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QListWidgetItem, QLabel, QSizePolicy
from .icons import color_dot


class LabelList(ListWidget):
    exclusive_accepted = Signal(str)

    def mousePressEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if item and event.button() == Qt.MouseButton.LeftButton:
            # Own both row and indicator clicks. The standard delegate toggles
            # the checkbox on release; combining that with a row toggle would
            # change it twice when the user clicks directly on the indicator.
            self.setCurrentItem(item)
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            item.setCheckState(Qt.CheckState.Unchecked if item.checkState() == Qt.CheckState.Checked else Qt.CheckState.Checked)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if item and event.button() == Qt.MouseButton.LeftButton:
            self.exclusive_accepted.emit(item.data(Qt.ItemDataRole.UserRole))
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class LabelSelectionTexts(QObject):
    pass


class LabelSelection(QWidget):
    changed = Signal()
    catalog_changed = Signal()
    accepted = Signal()
    refresh_requested = Signal()

    def __init__(self, selected=(), parent=None):
        super().__init__(parent)
        self.selected_ids = set(selected)
        self.original_order = tuple(selected)
        self.catalog = ()
        layout = QVBoxLayout(self)
        set_margins(layout, 'flat')
        self.search = TextField()
        self.search.setPlaceholderText(LabelSelectionTexts.tr('Search label …'))
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.listing = LabelList()
        self.listing.setAccessibleName(LabelSelectionTexts.tr('Select labels'))
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listing.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        layout.addWidget(self.listing, 1)
        controls = QHBoxLayout()
        self.all_button = Button(LabelSelectionTexts.tr('All'))
        self.none_button = Button(LabelSelectionTexts.tr('None'))
        self.refresh_button = Button(LabelSelectionTexts.tr('Refresh'))
        self.count = QLabel()
        for widget in (self.all_button, self.none_button, self.count, self.refresh_button):
            controls.addWidget(widget)
        layout.addLayout(controls)
        self.message = QLabel(LabelSelectionTexts.tr('Labels exist only in Drive. AND checks each label separately.'))
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.search.textChanged.connect(self.narrow)
        self.listing.itemChanged.connect(self.item_changed)
        self.listing.exclusive_accepted.connect(self.exclusive)
        self.all_button.clicked.connect(lambda: self.select_all(True))
        self.none_button.clicked.connect(lambda: self.select_all(False))
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        self.update_count()

    def set_catalog(self, rows):
        self.catalog = tuple(dict(row) for row in rows)
        self.listing.blockSignals(True)
        self.listing.clear()
        # IDs absent from the current catalog remain selected until explicitly
        # cleared. A refresh must not silently change an existing saved query.
        known = {row['label_id'] for row in self.catalog}
        rows = self.catalog + tuple(dict(label_id=key, name=LabelSelectionTexts.tr('Stored label'), color=LABEL_FALLBACK_COLOR) for key in sorted(self.selected_ids - known))
        for row in rows:
            item = QListWidgetItem(row['name'], self.listing)
            item.setData(Qt.ItemDataRole.UserRole, row['label_id'])
            item.setToolTip(row['name'])
            item.setIcon(color_dot(row['color']))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if row['label_id'] in self.selected_ids else Qt.CheckState.Unchecked)
        self.listing.blockSignals(False)
        self.update_height()
        self.catalog_changed.emit()
        self.narrow(self.search.text())
        self.update_count()

    def update_height(self):
        row_height = max(self.fontMetrics().lineSpacing(), self.listing.sizeHintForRow(0))
        self.listing.setFixedHeight(row_height * max(1,min(8,sum(not self.listing.item(i).isHidden() for i in range(self.listing.count())))) + 2 * self.listing.frameWidth())

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, 'listing'):
            QTimer.singleShot(0, self, self.update_height)

    def narrow(self, text):
        from .filter_picker import normalized
        for i in range(self.listing.count()):
            item = self.listing.item(i)
            item.setHidden(normalized(text) not in normalized(item.text()))
        self.update_height()

    def item_changed(self, item):
        key = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            self.selected_ids.add(key)
        else:
            self.selected_ids.discard(key)
        self.update_count()
        self.changed.emit()

    def update_count(self):
        self.count.setText(LabelSelectionTexts.tr('%n selected', '', len(self.selected_ids)))

    def select_all(self, selected):
        if not selected:
            self.selected_ids.clear()
        for i in range(self.listing.count()):
            self.listing.item(i).setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
        self.update_count()
        self.changed.emit()

    def exclusive(self, key):
        self.select_all(False)
        for i in range(self.listing.count()):
            item = self.listing.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == key:
                item.setCheckState(Qt.CheckState.Checked)
        self.accepted.emit()

    def values(self):
        return tuple(key for key in self.original_order if key in self.selected_ids) + tuple(sorted(self.selected_ids - set(self.original_order)))
