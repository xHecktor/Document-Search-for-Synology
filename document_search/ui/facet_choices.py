"""Facet checkboxes in the outer sidebar, with bounded construction of dynamic lists."""

from itertools import islice
from .theme import set_margins, set_enabled
from .kit import CheckRow, Link, TextField

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QSizePolicy, QWidget, QVBoxLayout


class FacetChoiceTexts(QObject):
    pass


def reserve_count_size(label):
    """Prevent new digits from triggering a layout pass for the entire sidebar."""
    metrics = label.fontMetrics()
    # On Windows the line spacing (the label's size hint) is one pixel below the font height.
    label.setFixedSize(metrics.horizontalAdvance('888888') + 2, max(label.sizeHint().height(), metrics.height()))


class FacetChoices(QWidget):
    changed = Signal()
    # "Use as search filter"; only where the meaning is equal.
    adopt_requested = Signal(str)

    # With more than SEARCH_THRESHOLD entries a search field appears at the top;
    # it only shortens the list.
    SEARCH_THRESHOLD = 8
    ROW_BATCH_SIZE = 6

    def __init__(self, parent=None, expandable=False, adoptable=None,show_toggles=True, *, tristate=False, append_rows=False, staged=False, decorate=None, search_label='', group_rows=False, label_captions=False):
        super().__init__(parent)
        self.show_toggles=show_toggles;self.numbers={}
        self.tristate = tristate
        # Group rows: semi-bold name through CheckRow(group=True).
        self.group_rows = group_rows
        self.rows = {}
        self.adoptable = adoptable or (lambda key: False)
        self.layout = QVBoxLayout(self)
        set_margins(self.layout, 'flat')
        self.layout.setSpacing(0)
        self.entries, self.checkboxes, self.bodies, self.toggles = {}, {}, {}, {}
        # Captions known when a row is built; an expandable row keeps its first caption in the
        # tooltip and the expand button, so it must never start with the internal key.
        self.row_labels = {}
        # Rows start with their label instead of their key (and so show no key as tooltip).
        self.label_captions = label_captions
        self.available = set()
        self.order = [] if append_rows else None
        self.expandable = expandable
        self.staged = staged
        self.decorate = decorate
        self._remaining = []
        self._spare_rows = []
        self._staged_values = None
        self._row_timer = QTimer(self)
        self._row_timer.setSingleShot(True)
        self._row_timer.timeout.connect(self.add_staged_rows)
        self.more = Link(FacetChoiceTexts.tr("Show more"))
        self._more_expanded=False
        self.hidden_count = 0
        self.more.isChecked=lambda:self._more_expanded
        self.more.click=self.more.clicked.emit
        self.more.setChecked=self.set_more_expanded
        self.more.clicked.connect(lambda:self.set_more_expanded(not self._more_expanded))
        self.layout.addWidget(self.more)
        self.more.hide()
        self.search = TextField()
        self.search.setClearButtonEnabled(True)
        self.search.setMaxLength(200)
        self.set_search_label(search_label)
        self.search.textChanged.connect(self.search_changed)
        self.layout.insertWidget(0, self.search)
        self.search.hide()

    def set_search_label(self, label):
        self.search_label = label
        #: %1 is the name of the list, e.g. "Owner".
        text = FacetChoiceTexts.tr('Search %1').replace('%1', label) if label else FacetChoiceTexts.tr('Search entries')
        self.search.setPlaceholderText(text)
        self.search.setAccessibleName(text)

    def search_term(self):
        return self.search.text().strip().casefold() if not self.search.isHidden() else ''

    def search_changed(self, *_):
        self.refresh_visibility()
        if self.has_pending_rows():
            self._row_timer.start(0)

    def matching_keys(self):
        term = self.search_term()
        return [key for key in self.entries if key in self.available
                and (not term or term in self.checkboxes[key].text().casefold())]

    def add(self, key):
        if key in self.entries:
            return
        if self._spare_rows:
            row, checkrow = self._spare_rows.pop()
            checkrow.set_match('')
        else:
            row, checkrow = self.create_row(key)
        checkbox = checkrow.checkbox
        checkbox._facet_key = key
        self.entries[key], self.rows[key] = row, checkrow
        self.checkboxes[key], self.numbers[key] = checkbox, checkrow.count
        self.layout.insertWidget(self.layout.count() - 1, row)

    def create_row(self, key):
        row = QWidget(self)
        layout = QVBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        caption = self.row_labels.get(key, key) if self.expandable or self.label_captions else key
        checkrow = CheckRow(str(caption), expandable=self.expandable and self.show_toggles,
                            tristate=self.tristate, group=self.group_rows)
        layout.addWidget(checkrow)
        checkbox = checkrow.checkbox
        checkbox.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        checkbox.checkStateChanged.connect(lambda state: self.check_state_changed(checkbox._facet_key, state))
        checkbox.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        checkbox.customContextMenuRequested.connect(
            lambda position: self.context_menu(checkbox._facet_key, checkbox, position))
        reserve_count_size(checkrow.count)
        if self.expandable:
            toggle = checkrow.arrow
            body = QWidget()
            body_layout = QVBoxLayout(body)
            body_layout.setContentsMargins(20, 0, 0, 0)
            body_layout.setSpacing(0)
            layout.addWidget(body)
            body.setVisible(not self.show_toggles)
            checkrow.expanded.connect(body.setVisible)
            checkrow.expanded.connect(lambda enabled: (toggle.setProperty('expanded', enabled), toggle.toggled.emit(enabled)))
            self.bodies[key], self.toggles[key] = body, toggle
        row.hide()
        return row, checkrow

    def recycle_rows(self):
        for key in tuple(self.entries):
            if key in self.available:
                continue
            row = self.entries.pop(key)
            checkrow = self.rows.pop(key)
            self.checkboxes.pop(key)
            self.numbers.pop(key)
            row.hide()
            self.layout.removeWidget(row)
            self._spare_rows.append((row, checkrow))
        if self.order is not None:
            self.order[:] = [key for key in self.order if key in self.entries]

    def check_state_changed(self, key, state):
        self.changed.emit()

    def set_more_expanded(self, expanded):
        self._more_expanded=bool(expanded)
        if self._more_expanded and self._remaining:
            self._row_timer.start(0)
        self.refresh_visibility()

    def adopt_action(self, key, menu):
        action = menu.addAction(FacetChoiceTexts.tr("Use as search filter"))
        set_enabled(action, bool(self.adoptable(key)),
                    FacetChoiceTexts.tr('This restriction cannot be used as a search filter reliably.'))
        action.setToolTip(
            FacetChoiceTexts.tr("The NAS then searches for this type itself, including results not loaded yet.")
        )
        action.triggered.connect(lambda: self.adopt_requested.emit(key))
        return action

    def context_menu(self, key, checkbox, position):
        from PySide6.QtWidgets import QMenu

        menu = QMenu(checkbox)
        self.adopt_action(key, menu)
        menu.exec(checkbox.mapToGlobal(position))
        menu.deleteLater()

    def reset_row_order(self):
        if self.order is not None:
            self.order.clear()

    def stage_rows(self, keys, counts, selected, labels, update_selection):
        """Entries to add now; the timer adds the others in batches."""
        self._row_timer.stop()
        if not self.expandable and update_selection:
            self.recycle_rows()
        visible, deferred = keys[:self.ROW_BATCH_SIZE], keys[self.ROW_BATCH_SIZE:]
        # Selected filters still need immediate checkboxes, e.g. after
        # selecting a whole file-type group. Cap that extra work too.
        selected_rows = [key for key in deferred if key in selected and key not in self.entries]
        required = set(visible) | set(selected_rows[:self.ROW_BATCH_SIZE])
        self._remaining = [key for key in deferred if key not in required and key not in self.entries]
        self._remaining.sort(key=lambda key: key not in selected)
        self._staged_values = counts, selected, labels, update_selection
        if self.has_pending_rows():
            self._row_timer.start(12)
        return tuple(key for key in keys if key in required)

    def sync(self, counts, selected=(), labels=None, order=None, *, update_selection=True):
        selected = set(selected)
        if labels:
            self.row_labels = dict(labels)
        keys = tuple(order or sorted(set(counts) | selected))
        self.available = (set(counts) | selected) & set(keys)
        if self.staged:
            keys = self.stage_rows(keys, counts, selected, labels, update_selection)
        for key in keys:
            self.add(key)
        if self.order is not None:
            new = [key for key in self.entries if key in self.available and key not in self.order]
            for key in new:
                self.layout.removeWidget(self.entries[key])
                self.layout.insertWidget(self.layout.count() - 1, self.entries[key])
            self.order.extend(new)
        for key in self.checkboxes:
            self.update_row(key, counts, selected, labels, update_selection=update_selection)
        self.refresh_visibility()

    def update_row(self, key, counts, selected, labels, *, update_selection=True):
        checkbox = self.checkboxes[key]
        label = labels.get(key, key) if labels else key
        if checkbox.text() != label:
            checkbox.setText(label)
            if self.staged and not self.expandable:
                checkbox.setToolTip(label)
        number = str(counts.get(key, 0))
        if self.numbers[key].text() != number:
            self.numbers[key].setText(number)
        if update_selection and checkbox.isChecked() != (key in selected):
            blocked = checkbox.blockSignals(True)
            checkbox.setChecked(key in selected)
            checkbox.blockSignals(blocked)
        if self.decorate is not None:
            self.decorate(key, checkbox)

    def pending_rows(self):
        if not self._remaining:
            return ()
        _, selected, labels, _ = self._staged_values
        term = self.search_term()
        if term:
            labels = labels or {}
            return (key for key in self._remaining if key in selected or term in labels.get(key, key).casefold())
        if self._more_expanded:
            return iter(self._remaining)
        return (key for key in self._remaining if key in selected)

    def has_pending_rows(self):
        return next(iter(self.pending_rows()), None) is not None

    def add_staged_rows(self):
        batch = tuple(islice(self.pending_rows(), self.ROW_BATCH_SIZE))
        if not batch:
            return
        counts, selected, labels, update_selection = self._staged_values
        added = set(batch)
        self._remaining = [key for key in self._remaining if key not in added]
        for key in batch:
            self.add(key)
            self.update_row(key, counts, selected, labels, update_selection=update_selection)
            if self.order is not None:
                self.order.append(key)
        self.refresh_visibility()
        if self.has_pending_rows():
            self._row_timer.start(12)

    def checked_values(self):
        checked = tuple(key for key, checkbox in self.checkboxes.items() if checkbox.checkState()==Qt.CheckState.Checked)
        if self._staged_values is None:
            return checked
        selected = self._staged_values[1]
        return (*checked, *(key for key in self._remaining if key in selected))

    def update_more_link(self, term, hidden):
        show_more = not term and (hidden > 0 or self.more.isChecked() and len(self.available) > 6)
        if self.more.isHidden() == show_more:
            self.more.setVisible(show_more)
        label = FacetChoiceTexts.tr("Show less") if self.more.isChecked() else FacetChoiceTexts.tr("%n more", "", hidden)
        if self.more.text() != label:
            self.more.setText(label)

    def refresh_visibility(self, *_):
        searchable = len(self.available) > self.SEARCH_THRESHOLD
        if self.search.isHidden() == searchable:
            if not searchable and self.search.text():
                blocked = self.search.blockSignals(True)
                self.search.clear()
                self.search.blockSignals(blocked)
            self.search.setVisible(searchable)
        term = self.search_term()
        visible = 0
        keys = self.entries if self.order is None else self.order
        if self.order is not None:
            for key, row in self.entries.items():
                if key not in self.available and not row.isHidden():
                    row.hide()
        for key in keys:
            row = self.entries[key]
            if term:
                show = key in self.available and term in self.checkboxes[key].text().casefold()
            else:
                show = key in self.available and (self.more.isChecked() or visible < 6 or self.checkboxes[key].isChecked())
            if row.isHidden() == show:
                row.setVisible(show)
            if show:
                visible += 1
            # Highlight search matches in the names of the visible entries.
            self.rows[key].set_match(term if show else '')
        hidden = 0 if term else len(self.available) - visible
        #: Entries behind "Show more"; checks read this instead of the link caption.
        self.hidden_count = hidden
        self.update_more_link(term, hidden)


class ExtensionSelection:
    def __init__(self, groups):
        self.groups = groups

    @property
    def checkboxes(self):
        return {
            key: widget
            for group in self.groups.values()
            for key, widget in group.checkboxes.items()
        }

    def checked_values(self):
        return tuple(key for group in self.groups.values() for key in group.checked_values())
