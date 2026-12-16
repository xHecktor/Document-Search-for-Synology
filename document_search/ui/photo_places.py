"""Expandable, counted address facets for loaded Photos results."""
from PySide6.QtCore import QObject, QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ..photos.metadata import PLACE_SEPARATOR
from .kit import CheckRow, TextField
from .result_load_metrics import measure_load
from .theme import set_margins


class PhotoPlaceTexts(QObject):
    pass


class PhotoPlaceChoices(QWidget):
    changed = Signal()
    ROW_BATCH_SIZE = 8

    def __init__(self):
        super().__init__()
        self.layout = QVBoxLayout(self)
        set_margins(self.layout, 'flat')
        self.layout.setSpacing(0)
        self.rows = {}
        self.expanded = set()
        self.selected = set()
        self._counts = {}
        self._order = ()
        self._positions = {}
        self._parents = {}
        self._children = set()
        self._pending = []
        self._row_timer = QTimer(self)
        self._row_timer.setSingleShot(True)
        self._row_timer.timeout.connect(self.add_rows)
        # Part L2: search field from more than eight places, as in FacetChoices.
        self.search = TextField(placeholder=PhotoPlaceTexts.tr("Search places"))
        self.search.setClearButtonEnabled(True)
        self.search.setMaxLength(200)
        self.search.setAccessibleName(PhotoPlaceTexts.tr("Search places"))
        self.search.textChanged.connect(lambda _text: self.update_rows())
        self.layout.addWidget(self.search)
        self.search.hide()

    def checked_values(self):
        return tuple(key for key in self._order if key in self.selected)

    @measure_load('facetten_orte')
    def sync(self, counts, selected):
        selected = set(selected)
        keys = set(counts) | selected
        if keys != self._positions.keys():
            self.update_structure(keys)
        self._counts = counts
        self.selected = selected
        for key in selected:
            parent = self._parents[key]
            while parent:
                self.expanded.add(parent)
                parent = parent.rpartition(PLACE_SEPARATOR)[0]
        self.update_counts()
        if self._pending and not self._row_timer.isActive():
            self.add_rows()
        else:
            self.sync_selection()
            self.update_rows()

    def update_structure(self, keys):
        self._parents = {key: key.rpartition(PLACE_SEPARATOR)[0] for key in keys}
        self._children = set(self._parents.values())
        rank = self._positions

        def sibling_order(key):
            pieces = key.split(PLACE_SEPARATOR)
            return tuple((rank.get(PLACE_SEPARATOR.join(pieces[:index + 1]), len(rank)),
                          piece.casefold()) for index, piece in enumerate(pieces))

        self._order = tuple(sorted(keys, key=sibling_order))
        self._positions = {key: i for i, key in enumerate(self._order)}
        for key in self.rows.keys() - keys:
            row = self.rows.pop(key)
            self.layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        self._pending = [key for key in self._order if key not in self.rows]
        present = (self.rows[key] for key in self._order if key in self.rows)
        for index, row in enumerate(present, 1):
            if self.layout.itemAt(index).widget() is not row:
                self.layout.insertWidget(index, row)

    def update_counts(self):
        for key, row in self.rows.items():
            text = str(self._counts.get(key, 0))
            if row.count.text() != text:
                row.set_count(text)
            expandable = key in self._children
            if row.arrow.isHidden() == expandable:
                row.set_expandable(expandable)

    @measure_load('facetten_orte')
    def add_rows(self):
        # New CheckRows must be created in the GUI thread. Yield between batches
        # so a large result page cannot build the entire place tree in one turn.
        batch = self._pending[:self.ROW_BATCH_SIZE]
        del self._pending[:self.ROW_BATCH_SIZE]
        for key in batch:
            caption = key.rsplit(PLACE_SEPARATOR, 1)[-1]
            row = CheckRow(caption, count=self._counts.get(key, 0),
                           level=key.count(PLACE_SEPARATOR), expandable=key in self._children)
            row.checkbox.clicked.connect(lambda _checked, node=key: self.toggle_selected(node))
            row.expanded.connect(lambda value, node=key: self.set_expanded(node, value))
            index = 1 + sum(other in self.rows for other in self._order[:self._positions[key]])
            self.layout.insertWidget(index, row)
            self.rows[key] = row
        self.sync_selection()
        self.update_rows()
        if self._pending:
            self._row_timer.start(12)

    def sync_selection(self):
        partial = set()
        for key in self.selected:
            parent = key.rpartition(PLACE_SEPARATOR)[0]
            while parent:
                partial.add(parent)
                parent = parent.rpartition(PLACE_SEPARATOR)[0]
        for key, row in self.rows.items():
            state = (Qt.CheckState.Checked if key in self.selected else Qt.CheckState.PartiallyChecked
                     if key in partial else Qt.CheckState.Unchecked)
            if row.checkbox.checkState() != state:
                with QSignalBlocker(row.checkbox):
                    row.checkbox.setCheckState(state)

    def toggle_selected(self, key):
        if key in self.selected:
            self.selected.remove(key)
        else:
            self.selected.add(key)
        self.sync_selection()
        self.changed.emit()

    def set_expanded(self, key, expanded):
        if expanded:
            self.expanded.add(key)
        else:
            self.expanded.discard(key)
        self.update_rows()

    def update_rows(self):
        searchable = len(self._order) > 8
        if self.search.isHidden() == searchable:
            if not searchable and self.search.text():
                with QSignalBlocker(self.search):
                    self.search.clear()
            self.search.setVisible(searchable)
        term = self.search.text().strip().casefold() if searchable else ''
        shown = None
        if term:
            # Treffer und ihre übergeordneten Orte, damit die Stufe erkennbar bleibt.
            shown = set()
            for key in self.rows:
                if term in key.rsplit(PLACE_SEPARATOR, 1)[-1].casefold():
                    node = key
                    while node:
                        shown.add(node)
                        node = node.rpartition(PLACE_SEPARATOR)[0]
        for key, row in self.rows.items():
            parent = key.rpartition(PLACE_SEPARATOR)[0]
            visible = True
            while parent:
                if parent in self._positions and parent not in self.expanded:
                    visible = False
                    break
                parent = parent.rpartition(PLACE_SEPARATOR)[0]
            expanded = key in self.expanded or shown is not None and key in shown
            if row.is_expanded() != expanded:
                with QSignalBlocker(row):
                    row.set_expanded(expanded)
            show = key in shown if shown is not None else visible
            if row.isHidden() == show:
                row.setVisible(show)
            row.set_match(term if show else '')
