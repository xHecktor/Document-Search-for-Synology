"""Gefilterte und sortierte Treffer (innerer Proxy von ``ResultsProxy``)."""
from PySide6.QtCore import QSortFilterProxyModel, Qt, Slot

from ..search.result_filters import ResultFilters
from ..storage_status import matches_availability

SORT_ROLE = int(Qt.ItemDataRole.UserRole) + 1


class ResultSortKeys:
    """Sort keys of the rows in source coordinates, in sync with inserts and updates.

    Only the column a proxy sorts by is kept: every further one would be computed again for each loaded page."""
    #: The keys of these columns depend on nothing but the row itself; each change of a row is announced.
    LASTING = frozenset(range(6))

    def __init__(self, model):
        self.model = model
        self.columns = {}
        self.users = {}
        self.rows = None  # the list of the model the keys belong to

    def for_column(self, column):
        """Keys for one more user of ``column``; ``release`` ends the use."""
        self.users[column] = self.users.get(column, 0) + 1
        keys = self.columns.get(column)
        rows = self.model.rows
        if keys is not None and column in self.LASTING and self.rows is rows and len(keys) == len(rows):
            return keys
        self.rows = rows
        keys = self.columns.setdefault(column, [])
        keys[:] = [self.key(row, column) for row in range(len(self.model.rows))]
        return keys

    def release(self, column):
        users = self.users.get(column, 0) - 1
        if users > 0:
            self.users[column] = users
        else:
            self.users.pop(column, None)
            self.columns.pop(column, None)

    def inserted(self, start):
        for column, keys in self.columns.items():
            keys.extend(self.key(row, column) for row in range(start, len(self.model.rows)))

    def changed(self, row):
        for column, keys in self.columns.items():
            keys[row] = self.key(row, column)

    def clear(self):
        for keys in self.columns.values():
            keys.clear()

    def key(self, row, column):
        hit, path = self.model.rows[row]
        value = (self.model.format_cell(hit, path, column, True) if column < 7
                 else self.model.row_data(row, column, SORT_ROLE))
        # QString's default comparison uses UTF-16 code units.
        if isinstance(value, str):
            value = value.encode('utf-16-be', 'surrogatepass')
        return hit.variant_index, value


CONTENT_PREFIX = 'inhalt:'


def spelling_key(hit):
    """Schlüssel im Trefferfilter „Schreibweise“: '' = wie gesucht, Schreibweise aus S-d oder
    ``inhalt:<Art>`` (Abnahme S-e, Punkt 7)."""
    if hit.spelling and hit.spelling_source == 'inhalt':
        return CONTENT_PREFIX + hit.spelling
    return hit.spelling


class FilteredResultsProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.filters = ResultFilters()
        # NAS conditions applied locally to a completely loaded set (fast path).
        self.nas_predicate = None
        self.excluded_variants=set()
        # Abnahme S-d, Punkt 7: Haken im Trefferfilter „Schreibweise im Dateinamen“
        # ('' = „wie gesucht“); leer = alles.
        self.spelling_choice = frozenset()
        self.availability_at_filter = {}
        self._keys = None
        self._keys_used = None  # (ResultSortKeys, column) behind ``_keys``
        self._descending = False
        self._column = -1

    def prepare_keys(self, model, column, role):
        previous, self._keys_used, self._keys = self._keys_used, None, None
        if (model is not None and 0 <= column < model.columnCount() and role == SORT_ROLE
                and hasattr(model, 'sort_keys')):
            self._keys = model.sort_keys.for_column(column)
            self._keys_used = model.sort_keys, column
        if previous is not None:
            previous[0].release(previous[1])  # after ``for_column``: the same column keeps its keys

    def setSourceModel(self, model):
        self.prepare_keys(model, self.sortColumn(), self.sortRole())
        super().setSourceModel(model)

    def setSortRole(self, role):
        if role == self.sortRole():
            return
        column, order = self.sortColumn(), self.sortOrder()
        super().setSortRole(role)
        if column >= 0:
            self._column = -1
            self.sort(column, order)

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        if column == self.sortColumn() and order == self.sortOrder():
            return
        self.prepare_keys(self.sourceModel(), column, self.sortRole())
        self._descending = order == Qt.SortOrder.DescendingOrder
        self._column = column
        if self._keys is None:
            if column == super().sortColumn() == -1:
                self.layoutChanged.emit()
            else:
                super().sort(column, order)
        else:
            # Keep Qt's filter mapping in source order. The outer proxy projects
            # the cached keys using Python's native sort once per changed order.
            if super().sortColumn() >= 0:
                super().sort(-1, Qt.SortOrder.AscendingOrder)
            else:
                self.layoutChanged.emit()

    def sortColumn(self):
        return self._column

    def sortOrder(self):
        return Qt.SortOrder.DescendingOrder if self._descending else Qt.SortOrder.AscendingOrder

    def source_order(self):
        """Source rows that pass the filters, in the order of this proxy."""
        source = self.sourceModel()
        count = self.rowCount()
        if source is not None and super().sortColumn() < 0 and count == source.rowCount():
            return list(range(count))  # nothing filtered or sorted by Qt: no lookup per row
        return [self.mapToSource(self.index(row, 0)).row() for row in range(count)]

    def sorted_source_rows(self, rows):
        keys = self._keys
        if keys is not None:
            rows.sort(key=lambda row: keys[row][1], reverse=self._descending)
            rows.sort(key=lambda row: keys[row][0])
        return rows

    def sorts_before(self, left, right):
        keys = self._keys
        if keys is None:
            source = self.sourceModel()
            return self.mapFromSource(source.index(left, 0)).row() < self.mapFromSource(source.index(right, 0)).row()
        first_variant, first = keys[left]
        second_variant, second = keys[right]
        if first_variant != second_variant:
            return first_variant < second_variant
        if first == second:
            return left < right
        return first > second if self._descending else first < second

    def uses_sort_keys(self):
        return self._keys is not None

    def set_spelling_choice(self, choice):
        choice = frozenset(choice)
        if choice == self.spelling_choice:
            return
        self.beginFilterChange()
        self.spelling_choice = choice
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    def set_nas_predicate(self, predicate):
        self.beginFilterChange()
        self.nas_predicate = predicate
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    def set_filters(self, filters):
        self.beginFilterChange()
        self.filters = filters
        self.reset_availability()
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    @Slot()
    def reset_availability(self):
        self.availability_at_filter.clear()

    def lessThan(self, left, right):
        first=self.sourceModel().rows[left.row()][0].variant_index
        second=self.sourceModel().rows[right.row()][0].variant_index
        if first!=second:
            return first<second if self.sortOrder()==Qt.SortOrder.AscendingOrder else first>second
        return super().lessThan(left,right)

    def filterAcceptsRow(self, row, parent):
        hit, path = self.sourceModel().rows[row]
        if hit.source=="universal" and set(hit.variant_matches or (hit.variant_index,))<=self.excluded_variants:return False
        if self.spelling_choice and spelling_key(hit) not in self.spelling_choice:
            return False
        if self.nas_predicate is not None and not self.nas_predicate(hit):
            return False
        selection = self.filters.availability
        if selection == 'all':
            return self.filters.matches(hit, path)
        selected = selection if isinstance(selection, tuple) else (selection,)
        matching = self.availability_at_filter.get(row)
        if matching is None:
            matching = tuple(key for key in selected if matches_availability(key, hit, path))
            self.availability_at_filter[row] = matching
        return self.filters.matches(hit, path, availability_matches=bool(matching))
