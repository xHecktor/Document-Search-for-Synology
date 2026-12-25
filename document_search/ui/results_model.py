"""In-memory metadata cache; Qt only requests cells needed for display."""
import posixpath
from bisect import bisect_left, bisect_right
from .theme import LABEL_FALLBACK_COLOR
from .kit.table import GROUP_ROLE
from .icons import result_icon_spec, section_icon
from .result_paint_metrics import measure
from .result_load_metrics import measure_load

from PySide6.QtCore import QObject, Signal, QSize, QAbstractTableModel, QModelIndex, Qt, QAbstractProxyModel
from PySide6.QtGui import QFont, QIcon
from .. import i18n
from ..search.result_filters import is_recycle
from ..search.models import META_FIELDS
from .result_sections import section_visible
from ..storage_status import matches_availability
from .result_merging import append_merged_rows, photo_file_key
from .result_cell_formatting import ResultCellFormatting

PATH_ROLE = int(Qt.ItemDataRole.UserRole) + 2


from .results_filter_proxy import FilteredResultsProxy, ResultSortKeys, SORT_ROLE


SECTION_ROLE = PATH_ROLE + 1
SPELLING_SECTION = 'spellings_in_names'
CONTENT_SPELLING_SECTION = 'spellings_in_content'

class ResultsModelTexts(QObject):
    pass

RELEVANCE_COLUMNS = (-1, 5)
LABEL_COLORS_ROLE = SECTION_ROLE + 1
FILE_KIND_ROLE = LABEL_COLORS_ROLE + 1
DISPLAY_ROLE = Qt.ItemDataRole.DisplayRole
DECORATION_ROLE = Qt.ItemDataRole.DecorationRole
TOOLTIP_ROLE = Qt.ItemDataRole.ToolTipRole
HIT_ROLE = Qt.ItemDataRole.UserRole
CELL_ROLES = frozenset((DISPLAY_ROLE, DECORATION_ROLE, TOOLTIP_ROLE, SORT_ROLE))
RESULT_ROLES = CELL_ROLES | {HIT_ROLE, PATH_ROLE, LABEL_COLORS_ROLE, FILE_KIND_ROLE}
FLAT_HIT_FLAGS = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemNeverHasChildren
PROXY_ROLES = RESULT_ROLES | {Qt.ItemDataRole.FontRole, SECTION_ROLE, GROUP_ROLE}


class ResultsProxy(QAbstractProxyModel):
    photoProjectionChanging = Signal()
    photoProjectionChanged = Signal()
    presentationChanged = Signal()
    """Presentation rows map directly to real hits; headers never enter the cache."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.inner = FilteredResultsProxy(self)
        self.sections = False
        # Spellings in filenames as the first section, only when sorted by relevance.
        self.spellings = False
        self.section_minimum = set()  # sections with "at least" in front of the number
        self.section_titles = {SPELLING_SECTION: ResultsModelTexts.tr("Spellings in filenames"), CONTENT_SPELLING_SECTION: ResultsModelTexts.tr("Spellings in content"), "universal": ResultsModelTexts.tr("Your files"), "drive": ResultsModelTexts.tr("Shared with me"),
                               "photos": ResultsModelTexts.tr("Photos"), "recycle_bin": ResultsModelTexts.tr("Recycle bin")}
        self.section_status = {}
        self.open_sections = None
        self.collapsed = set()
        self.labels = {}
        self.entries = []
        self._source_rows = None
        self.filtered_counts = {}
        self.header_sources = set()
        self.header_positions = ()
        self._source_inserting = False
        self._inserted_source_rows = []
        self._splitter_data_cache = None  # when missing, getattr on the QObject is slow (proxy_ms)
        self._changing_filter = False
        self.inner.modelReset.connect(self.inner_rebuild)
        self.inner.rowsInserted.connect(self.inserted)
        self.inner.rowsRemoved.connect(self.inner_rebuild)
        self.inner.layoutChanged.connect(self.inner_rebuild)
        for signal in (self.dataChanged, self.modelAboutToBeReset, self.rowsInserted, self.rowsRemoved,
                       self.columnsAboutToBeInserted, self.columnsAboutToBeRemoved, self.columnsAboutToBeMoved,
                       self.layoutChanged):
            signal.connect(self.clear_splitter_cache)

    @property
    def source_rows(self):
        """Presentation row of each source row; a sorted page arrives in many parts, so built only when asked for."""
        if self._source_rows is None:
            self._source_rows = {source: row for row, source in enumerate(self.entries) if type(source) is int}
        return self._source_rows

    def group_rows(self, first, last):
        """Positions of section headers for ``kit.Table`` (no per-row role query)."""
        positions = self.header_positions
        return positions[bisect_left(positions, first):bisect_right(positions, last)]

    @property
    def filters(self):
        return self.inner.filters

    @property
    def nas_predicate(self):
        return self.inner.nas_predicate

    def set_filters(self, value):
        self.update_filter(self.inner.set_filters, value)

    @measure_load('proxy_filter')
    def update_filter(self, update, value):
        # Qt reports disjoint changes as separate row ranges. Project once,
        # when the filtered model has its final contents.
        self._changing_filter = True
        try:
            update(value)
        finally:
            self._changing_filter = False
        self.rebuild()

    def stale_availability(self):
        from collections import Counter

        stale = Counter()
        if self.filters.availability != 'all':
            rows = self.sourceModel().rows
            for index in range(self.inner.rowCount()):
                row = self.inner.mapToSource(self.inner.index(index, 0)).row()
                if row in self.sourceModel().photo_primary:
                    continue
                hit, path = rows[row]
                if not matches_availability(self.filters.availability, hit, path):
                    stale.update(self.inner.availability_at_filter.get(row, ()))
        return stale

    def set_nas_predicate(self, value):
        self.update_filter(self.inner.set_nas_predicate, value)

    def set_spelling_choice(self, value):
        self.update_filter(self.inner.set_spelling_choice, value)

    def setSortRole(self, role):
        self.inner.setSortRole(role)

    def setSourceModel(self, model):
        previous = self.sourceModel()
        if previous is model:
            return
        if previous is not None:
            previous.modelAboutToBeReset.disconnect(self.inner.reset_availability)
            previous.rowsAboutToBeInserted.disconnect(self.begin_source_insert)
            previous.rowsInserted.disconnect(self.end_source_insert)
            previous.dataChanged.disconnect(self.source_data_changed)
            previous.photoPairsChanged.disconnect(self.project_photo_pairs)
        self._source = model
        self._fixed_hit_flags = isinstance(model, ResultsModel) and type(model).flags is QAbstractTableModel.flags
        self._result_data = model.row_data if isinstance(model, ResultsModel) else None
        super().setSourceModel(model)
        self.inner.reset_availability()
        if model is not None:
            model.modelAboutToBeReset.connect(self.inner.reset_availability)
            model.rowsAboutToBeInserted.connect(self.begin_source_insert)
        self.inner.setSourceModel(model)
        if model is not None:
            # The sorted proxy processes the source insertion first. It can
            # emit many separate ranges for a single appended page.
            model.rowsInserted.connect(self.end_source_insert)
            model.dataChanged.connect(self.source_data_changed)
            model.photoPairsChanged.connect(self.project_photo_pairs)
        self.rebuild()

    @measure_load('proxy_sort')
    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        if column < 0:
            if self.inner.sortColumn() < 0:
                return
            # Qt reverses the source order for sort(-1, DescendingOrder).
            # The header remembers the direction for the next chosen column.
            order = Qt.SortOrder.AscendingOrder
        self.inner.sort(column, order)

    def ordered_source_rows(self):
        return self.inner.sorted_source_rows(self.inner.source_order())

    def projection(self):
        source = self.sourceModel()
        indices = self.ordered_source_rows()
        if source and source.photo_primary:
            indices = [row for row in indices if row not in source.photo_primary]
        groups = {key: [] for key in self.section_titles}
        for row in indices:
            groups.setdefault(self.section_for(source.rows[row][0]), []).append(row)
        counts = {key: len(group) for key, group in groups.items()}
        if not self.grouped:
            return indices, counts
        entries = []
        for key in self.section_titles:
            group = groups[key]
            if self.shows_section(key, len(group)):
                entries.append(key)
                if key not in self.collapsed:
                    entries.extend(group)
        return entries, counts

    def inner_rebuild(self, *args):
        if not getattr(self.sourceModel(), 'merging_rows', False):
            self.rebuild()

    @measure_load('proxy_projection')
    def rebuild(self, *args):
        if self._source_inserting or self._changing_filter:
            return
        entries, self.filtered_counts = self.projection()
        if entries == self.entries:
            if entries:
                self.dataChanged.emit(self.index(0, 0), self.index(len(entries) - 1, self.columnCount() - 1))
            return
        if entries[:len(self.entries)] == self.entries and len(entries) > len(self.entries):
            self.insert_entries(len(self.entries), entries[len(self.entries):])
            return
        self.reset_projection(entries)
        self.presentationChanged.emit()

    @measure_load('proxy_reset')
    def reset_projection(self, entries):
        self.beginResetModel()
        self.entries = entries
        self.header_sources = {entry for entry in entries if isinstance(entry, str)}
        self.header_positions = tuple(row for row, entry in enumerate(entries) if isinstance(entry, str))
        self._source_rows = None
        self.endResetModel()

    def project_photo_pairs(self):
        self.photoProjectionChanging.emit()
        self.rebuild()
        self.photoProjectionChanged.emit()

    @property
    def spelling_grouped(self):
        """Section of its own only when sorted by relevance; otherwise one common list."""
        return self.spellings and self.inner.sortColumn() in RELEVANCE_COLUMNS

    @property
    def grouped(self):
        return self.sections or self.spelling_grouped

    def section_for(self, hit):
        if is_recycle(hit):
            return "recycle_bin"
        if hit.from_photos:
            return "photos"
        if hit.spelling and self.spelling_grouped:
            return CONTENT_SPELLING_SECTION if hit.spelling_source == 'content' else SPELLING_SECTION
        return hit.source

    def set_section_minimum(self, sections):
        if set(sections) != self.section_minimum:
            self.section_minimum = set(sections)
            for row in self.header_positions:
                self.dataChanged.emit(self.index(row, 0), self.index(row, 0))

    def set_spellings(self, present):
        """Results from the spelling variants search present (``True``) or not. When the sections appear
        only then, the proxy just inserts header rows (selection and scroll position stay)."""
        present = bool(present)
        if present == self.spellings:
            return
        before = self.grouped
        self.spellings = present
        if self.grouped and not before and self.insert_section_headers():
            self.presentationChanged.emit()
            return
        self.rebuild()

    def source_data_changed(self, top, bottom, roles):
        # A cached sort key may have changed without changing Qt's filter mapping.
        sorted_column = self.inner.sortColumn()
        if (getattr(self.sourceModel(), 'merging_rows', False) or (SECTION_ROLE in roles and self.grouped)
                or (self.inner.uses_sort_keys() and top.column() <= sorted_column <= bottom.column()
                    and (not roles or SORT_ROLE in roles))):
            self.rebuild()
            return
        for row in range(top.row(), bottom.row() + 1):
            position = self.source_rows.get(row)
            if position is not None:
                self.dataChanged.emit(self.index(position, top.column()),
                                      self.index(position, bottom.column()), roles)

    def begin_source_insert(self, parent, first, last):
        self._source_inserting = True
        self._inserted_source_rows.clear()

    def end_source_insert(self, parent, first, last):
        self._source_inserting = False
        self.insert_projected_rows(self._inserted_source_rows)
        self._inserted_source_rows.clear()

    def inserted(self, parent, first, last):
        if self._changing_filter or getattr(self.sourceModel(), 'merging_rows', False):
            return
        rows = [self.inner.mapToSource(self.inner.index(index, 0)).row() for index in range(first, last + 1)]
        if self._source_inserting:
            self._inserted_source_rows.extend(rows)
        else:
            self.insert_projected_rows(rows)

    @measure_load('proxy_insert')
    def insert_projected_rows(self, rows):
        if not rows:
            return
        groups = {}
        model = self.sourceModel()
        for row in rows:
            if row in model.photo_primary:
                continue
            section = self.section_for(model.rows[row][0])
            self.filtered_counts[section] = self.filtered_counts.get(section, 0) + 1
            groups.setdefault(section, []).append(row)
        if not self.grouped:
            self.insert_ordered(0, len(self.entries), rows)
            return
        for section in self.section_titles:
            group = groups.get(section)
            if not group:
                continue
            headers = dict(zip((self.entries[row] for row in self.header_positions), self.header_positions))
            following = list(self.section_titles)[list(self.section_titles).index(section) + 1:]
            end = next((headers[key] for key in following if key in headers), len(self.entries))
            header = headers.get(section)
            if header is None:
                if section in self.collapsed:
                    self.insert_entries(end, [section])
                else:
                    ordered = self.order_insertions(group)
                    self.insert_entries(end, [section, *ordered])
            elif section in self.collapsed:
                self.dataChanged.emit(self.index(header, 0), self.index(header, 0))
            else:
                self.insert_ordered(header + 1, end, group)

    def order_insertions(self, rows):
        if self.inner.uses_sort_keys():
            return self.inner.sorted_source_rows(sorted(rows))
        source = self.sourceModel()
        return sorted(rows, key=lambda row: self.inner.mapFromSource(source.index(row, 0)).row())

    def insert_ordered(self, first, end, rows):
        if self.inner.sortColumn() < 0 and (first == end or self.entries[end - 1] < min(rows)):
            self.insert_entries(end, sorted(rows))
            return
        # Locate each contiguous run against the existing group's order.
        runs = []
        for row in self.order_insertions(rows):
            left, right = first, end
            while left < right:
                mid = (left + right) // 2
                if self.inner.sorts_before(self.entries[mid], row):
                    left = mid + 1
                else:
                    right = mid
            if not runs or runs[-1][0] != left:
                runs.append((left, []))
            runs[-1][1].append(row)
        for position, group in reversed(runs):
            self.insert_entries(position, group)

    def insert_entries(self, first, entries):
        self.beginInsertRows(QModelIndex(), first, first + len(entries) - 1)
        self.entries[first:first] = entries
        self._source_rows = None
        headers = [(row, entry) for row, entry in enumerate(entries, first) if isinstance(entry, str)]
        self.header_sources.update(entry for _, entry in headers)
        self.header_positions = tuple(sorted(
            [row if row < first else row + len(entries) for row in self.header_positions]
            + [row for row, _ in headers]))
        self.endInsertRows()

    @property
    def visible_hits(self):
        """Hits remaining after filters, independent of collapsed sections."""
        return sum(self.filtered_counts.values())

    def shows_section(self, key, count):
        if self.open_sections is None:
            return section_visible(count, self.section_status.get(key))
        return bool(count) or key in self.open_sections

    @measure_load('sections')
    def update_section_headers(self, changed):
        """Insert, remove or repaint single headers; the rows between them stay."""
        headers = {self.entries[row]: row for row in self.header_positions}
        sections = tuple(self.section_titles)
        shift = 0
        for index, key in enumerate(sections):
            row = headers.get(key)
            if row is not None:
                row += shift
            wanted = self.shows_section(key, self.filtered_counts.get(key, 0))
            if wanted and row is None:
                following = sections[index + 1:]
                end = next((headers[section] + shift for section in following if section in headers), len(self.entries))
                self.insert_entries(end, [key])
                shift += 1
            elif not wanted and row is not None:
                self.remove_section_header(key, row)
                shift -= 1
            elif row is not None and key in changed:
                self.dataChanged.emit(self.index(row, 0), self.index(row, 0), [Qt.ItemDataRole.DisplayRole,
                    Qt.ItemDataRole.DecorationRole, Qt.ItemDataRole.ForegroundRole, Qt.ItemDataRole.BackgroundRole])

    def set_sections(self, enabled, statuses=None, *, titles=None, open_sections=None):
        previous_statuses = self.section_status
        changed_titles = {key for key, title in (titles or {}).items() if self.section_titles[key] != title}
        if changed_titles:
            self.section_titles.update(titles)
        if statuses is not None:
            self.section_status = dict(statuses)
            self.open_sections = None if open_sections is None else frozenset(open_sections)
        if self.sections != enabled:
            self.sections = enabled
            if enabled and self.insert_section_headers():
                self.presentationChanged.emit()
                return
            self.rebuild()
            return
        if not enabled:
            return
        self.update_section_headers(changed_titles | {
            key for key in self.section_titles if previous_statuses.get(key) != self.section_status.get(key)})

    def insert_section_headers(self):
        source = self.sourceModel()
        ordered_sections = tuple(self.section_titles)
        counts = [self.filtered_counts.get(key, 0) for key in ordered_sections]
        offset = 0
        for key, count in zip(ordered_sections, counts):
            if count and (key in self.collapsed or any(
                    self.section_for(source.rows[row][0]) != key for row in self.entries[offset:offset + count])):
                return False
            offset += count
        if offset != len(self.entries):
            return False
        offset = 0
        for key, count in zip(ordered_sections, counts):
            if self.shows_section(key, count):
                self.insert_entries(offset, [key])
                offset += 1
            offset += count
        return True

    def remove_section_header(self, key, row):
        self.beginRemoveRows(QModelIndex(), row, row)
        del self.entries[row]
        self.header_sources.remove(key)
        self.header_positions = tuple(pos - (pos > row) for pos in self.header_positions if pos != row)
        self._source_rows = None
        self.endRemoveRows()

    def toggle_section(self, index):
        source = index.data(SECTION_ROLE)
        if source:
            self.collapsed.symmetric_difference_update({source})
            self.rebuild()

    def index(self, row, column, parent=QModelIndex()):
        return self.createIndex(row, column) if not parent.isValid() and 0 <= row < len(self.entries) and 0 <= column < self.columnCount() else QModelIndex()

    def parent(self, index):
        return QModelIndex()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    def columnCount(self, parent=QModelIndex()):
        return self.sourceModel().columnCount() if self.sourceModel() and not parent.isValid() else 0

    def mapToSource(self, index):
        if index.isValid() and 0 <= index.row() < len(self.entries) and type(self.entries[index.row()]) is int:
            return self.sourceModel().index(self.entries[index.row()], index.column())
        return QModelIndex()

    def mapFromSource(self, index):
        row = self.source_rows.get(index.row()) if index.isValid() else None
        return QModelIndex() if row is None else self.index(row, index.column())

    def flags(self, index):
        row = index.row()
        if not 0 <= row < len(self.entries) or index.model() is not self:
            return Qt.ItemFlag.NoItemFlags
        if isinstance(self.entries[row], str):
            return Qt.ItemFlag.ItemIsEnabled
        if self._fixed_hit_flags:
            # Result rows have the same flags in every column, including during paint.
            return FLAT_HIT_FLAGS
        return self._source.flags(self.mapToSource(index))

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Vertical:
            if role == Qt.ItemDataRole.DisplayRole and 0 <= section < len(self.entries):
                # Presentation headers are not hits. Count only visible hit rows,
                # including after sorting or collapsing either source section.
                if isinstance(self.entries[section], str):
                    return ""
                return section + 1 - sum(row < section for row in self.header_positions)
            return None
        return self.sourceModel().headerData(section, orientation, role) if self.sourceModel() else None

    def begin_splitter_cache(self):
        self._splitter_data_cache={}
        self._splitter_region_revision = i18n.region_revision

    def end_splitter_cache(self):
        self._splitter_data_cache=None

    def clear_splitter_cache(self,*args):
        if self._splitter_data_cache is not None:self._splitter_data_cache.clear()

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role not in PROXY_ROLES or not index.isValid() or index.model() is not self:
            return None
        return self.paint_role_data(index, role)

    @measure('proxy_ms')
    def paint_role_data(self, index, role):
        cache=self._splitter_data_cache
        if cache is None:return self.cell_data(index,role)
        if self._splitter_region_revision != i18n.region_revision:
            cache.clear()
            self._splitter_region_revision = i18n.region_revision
        key=(index.row(),index.column(),role)
        if key not in cache:cache[key]=self.cell_data(index,role)
        return cache[key]

    def is_hit_row(self, row):
        return self._result_data is not None and 0 <= row < len(self.entries) and type(self.entries[row]) is int

    def cell_data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row, column = index.row(), index.column()
        if not 0 <= row < len(self.entries) or column < 0:
            return None
        source = self.entries[row]
        if type(source) is int:
            if self._result_data is not None:
                return self._result_data(source, column, role) if role in RESULT_ROLES else None
            return self._source.data(self._source.index(source, column), role)
        if column >= self.columnCount():
            return None
        if role == GROUP_ROLE:
            return True
        if role == SECTION_ROLE:
            return source
        if role == Qt.ItemDataRole.DisplayRole and column == 0:
            title = self.section_titles[source]
            if source in (SPELLING_SECTION, CONTENT_SPELLING_SECTION):  # section row with a number
                return title + "    " + (ResultsModelTexts.tr("at least %1") if source in self.section_minimum else '%1').replace('%1', str(self.filtered_counts.get(source, 0)))
            if source in self.collapsed:title += f" ({self.filtered_counts.get(source, 0)})"
            return title + "    " + self.section_status.get(source, "")
        if role == Qt.ItemDataRole.DecorationRole and column == 0:
            # Arrow as an icon of the cell instead of "▸"/"▾" (fallback font on Windows).
            return section_icon('chevron-right' if source in self.collapsed else 'chevron-down')
        if role == Qt.ItemDataRole.FontRole:
            font = QFont()
            font.setBold(True)
            return font
        if role == Qt.ItemDataRole.ToolTipRole:
            return None


class ResultsModel(ResultCellFormatting, QAbstractTableModel):
    photoPairsChanged = Signal()
    BASE_COLUMNS = ('filename', 'type', 'location', 'size', 'modified', 'relevance', 'route', 'source', 'created', 'owner', 'author')
    EXTRA_FIELDS = tuple(field for field, key in META_FIELDS.items()
                         if key not in {"Created", "Owner", "Author"})
    COLUMNS = BASE_COLUMNS + EXTRA_FIELDS + ("variant", "account")
    VARIANT_COLUMN = COLUMNS.index("variant")
    ACCOUNT_COLUMN = COLUMNS.index("account")
    variant_names = {}
    NUMERIC = {"Year", "Duration (seconds)", "ISO", "Aperture", "Exposure time",
                   "Width", "Height", "Audio sample rate",
                   "Rating", "Audio bitrate", "Video bitrate"}
    PHOTO = {"Camera", "Camera model", "ISO", "Aperture", "Exposure time",
                 "Width", "Height"}
    MEDIA = {"Album", "Year", "Genre", "Duration (seconds)", "Composer",
                 "Audio sample rate", "Audio bitrate", "Video bitrate", "Codec"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []
        self._headers = self.headers()
        self.merging_rows = False
        self.merged_rows = ()
        self.row_positions = {}
        self.photo_file_positions = {}
        self.photo_primary = {}
        self.photo_companions = {}
        self.pair_photos = True
        self.icon_cache = {}
        self._cell_values = {}
        self._cell_region_revision = i18n.region_revision
        self._file_specs = {}
        self._labels = {}
        self._label_colors = {}
        self.accounts = ()
        self.sort_keys = ResultSortKeys(self)
        self._rows_by_name = {}
        self.dataChanged.connect(self.invalidate_cells)
        self.modelAboutToBeReset.connect(self.clear_cell_values)
        self.rowsAboutToBeInserted.connect(self.invalidate_shifted_rows)
        self.rowsAboutToBeRemoved.connect(self.invalidate_shifted_rows)
        self.rowsAboutToBeMoved.connect(self.clear_cell_values)
        self.columnsAboutToBeInserted.connect(self.clear_cell_values)
        self.columnsAboutToBeRemoved.connect(self.clear_cell_values)
        self.columnsAboutToBeMoved.connect(self.clear_cell_values)
        self._common_folders = {}
        self._names_with_multiple_folders = set()

    @property
    def logical_count(self):
        return len(self.rows) - len(self.photo_primary)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return (
                self._headers[section]
                if orientation == Qt.Orientation.Horizontal
                else section + 1
            )

    @measure_load('model_reset')
    def clear(self):
        self.beginResetModel()
        self.rows.clear()
        self.row_positions.clear()
        self.photo_file_positions.clear()
        self.photo_primary.clear()
        self.photo_companions.clear()
        self._rows_by_name.clear()
        self._common_folders.clear()
        self._names_with_multiple_folders.clear()
        self.sort_keys.clear()
        self.endResetModel()

    def append(self, results):
        self.append_rows(zip(results.page.hits, results.paths), merge_variants=True)

    def append_rows(self, rows, *, merge_variants=False):
        append_merged_rows(self, rows, merge_variants=merge_variants)

    def update_photo_pairs(self):
        from .result_merging import update_photo_pairs
        update_photo_pairs(self)

    @measure_load('model_insert')
    def insert_rows(self, rows):
        if not rows:
            return
        start = len(self.rows)
        memory = getattr(self, 'memory', None)
        if memory is not None:
            memory.add_rows(rows)  # estimated memory of all sources
        self.beginInsertRows(QModelIndex(), start, start + len(rows) - 1)
        self.rows.extend(rows)
        changed_names = set()
        for row, (hit, _) in enumerate(rows, start):
            self.row_positions[hit.result_key] = row
            if (photo_key := photo_file_key(hit)) is not None:
                self.photo_file_positions[photo_key] = row
            parent = posixpath.dirname(hit.share_path).rstrip('/') + '/'
            previous = self._common_folders.get(hit.name, parent)
            if previous != parent:
                self._names_with_multiple_folders.add(hit.name)
                changed_names.add(hit.name)
            self._rows_by_name.setdefault(hit.name, []).append(row)
            if previous.startswith('/') == parent.startswith('/'):
                self._common_folders[hit.name] = posixpath.commonpath([previous, parent]).rstrip('/') + '/'
            else:
                self._common_folders[hit.name] = ''
        for name in changed_names:
            for row in self._rows_by_name[name]:
                if row < start:
                    self._cell_values.get(row, {}).pop((2, DISPLAY_ROLE), None)
        # Warm the first viewport. Later pages and hidden cells can fill the
        # same cache on demand, without holding up insertion and its layout.
        for row in range(start, min(len(self.rows), 64)):
            self.prepare_cells(row)
        self.sort_keys.inserted(start)
        self.endInsertRows()

    @property
    def labels(self):
        return self._labels

    @labels.setter
    def labels(self, catalog):
        self._labels = catalog
        self._label_colors.clear()

    def clear_cell_values(self, *_):
        self._cell_values.clear()
        self._file_specs.clear()
        self._label_colors.clear()

    def invalidate_shifted_rows(self, parent, first, last):
        # Appending leaves earlier row numbers stable. A change at any other
        # position can shift every cache entry from that point onward.
        if first < len(self.rows):
            self.clear_cell_values()

    def invalidate_cells(self, top, bottom, *_):
        # A merged page announces the range around its changed rows; the rows between them keep their values.
        for row in self.merged_rows if self.merging_rows else range(top.row(), bottom.row() + 1):
            self._cell_values.pop(row, None)
            self._file_specs.pop(row, None)
            self._label_colors.pop(row, None)
            if 0 <= row < len(self.rows):
                self.sort_keys.changed(row)

    def invalidate_photo_cells(self, rows):
        for row in rows:
            self._cell_values.pop(row, None)

    def prepare_cells(self, row):
        hit, path = self.rows[row]
        self._file_specs[row] = result_icon_spec(hit, path)
        self._cell_values[row] = {
            (column, DISPLAY_ROLE): self.format_role(row, hit, path, column, DISPLAY_ROLE)
            for column in range(8)
        }

    def file_spec(self, row):
        spec = self._file_specs.get(row)
        if spec is None:
            spec = self._file_specs[row] = result_icon_spec(*self.rows[row])
        return spec

    def file_icon(self, row, *, merged=False):
        widget = self.parent()
        if widget is None:
            return None
        badge = self.file_spec(row)[1]
        dpr = widget.devicePixelRatioF()
        # The badge uses an immutable SVG with a fixed logical size.
        key = (badge, dpr)
        if key not in self.icon_cache:
            from .storage_icons import status_icon
            self.icon_cache[key] = QIcon(status_icon(badge).pixmap(QSize(16, 16), dpr)) if badge else QIcon()
        return self.icon_cache[key]

    def data(self, index, role=DISPLAY_ROLE):
        if role not in RESULT_ROLES or not index.isValid():
            return None
        return self.row_data(index.row(), index.column(), role)

    @measure("cell_ms")
    def row_data(self, row, column, role):
        if not 0 <= row < len(self.rows) or not 0 <= column < len(self.COLUMNS):
            return None
        if self._cell_region_revision != i18n.region_revision:
            self._cell_values.clear()
            self._cell_region_revision = i18n.region_revision
        if role == DISPLAY_ROLE and column < self.VARIANT_COLUMN:
            cells = self._cell_values.get(row)
            if cells is not None:
                value = cells.get((column, role))
                if value is not None:
                    return value
        if role == FILE_KIND_ROLE:
            return self.file_spec(row)[0]
        if role == LABEL_COLORS_ROLE and column == 0:
            return self.label_colors(row)
        if role == HIT_ROLE:
            return self.rows[row][0]
        if role == PATH_ROLE:
            return self.rows[row][1]
        if role not in CELL_ROLES:
            return None
        if role == DECORATION_ROLE and column != self.ACCOUNT_COLUMN:
            return self.file_icon(row) if column == 0 else None
        hit, path = self.rows[row]
        # These values also depend on dictionaries updated by the search or
        # account controller without emitting a row change.
        if column == self.ACCOUNT_COLUMN:
            return self.account_value(hit, role)
        if column == self.VARIANT_COLUMN and role in (DISPLAY_ROLE, SORT_ROLE):
            return ', '.join((ResultsModelTexts.tr("Search word") if variant == 0 else self.variant_names.get(variant, hit.variant_text))
                             for variant in sorted(set(hit.variant_matches or (hit.variant_index,))))
        key = (column, role)
        cells = self._cell_values.get(row)
        if cells is None:
            cells = self._cell_values[row] = {}
        if key not in cells:
            cells[key] = self.format_role(row, hit, path, column, role)
        return cells[key]

    def label_colors(self, row):
        labels = self.rows[row][0].labels
        if not labels:
            return ()
        if row not in self._label_colors:
            self._label_colors[row] = tuple(self._labels.get(key, {}).get("color", LABEL_FALLBACK_COLOR)
                                            for key in labels[:8])
        return self._label_colors[row]
