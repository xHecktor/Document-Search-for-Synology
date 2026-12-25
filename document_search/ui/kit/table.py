"""Defaults of tables: one place for the look and the rule of column widths.

- no grid lines, a line below every row, rows and header 32 px
- alignment per column (``align``), the same for header and cells
- selection bar of 3 px on the left, group rows across all columns (``GROUP_ROLE``)
- state cells with a dot (``STATE_ROLE``, value from ``tokens.STATES``)
- column widths:
  * every table names its fill column (``fill=``), otherwise ``TypeError``
  * the other columns get the width of their content (header and longest
    value, at most ``tokens.COLUMN_CONTENT_MAX``), the fill column the rest
  * dragging an edge changes only this column; if the space does not
    suffice, the horizontal scroll bar appears
  * the fill column adapts only when the table changes its size; it grows
    with it but never gets narrower than its base width (dragged by the user
    or saved, otherwise the content or ``fill_min``); below that the
    horizontal scroll bar appears
  * double click on an edge: fit the column to its content
  * context menu of the header: "Reset column widths"
  * ``caps={column: px}``: own limit instead of ``COLUMN_CONTENT_MAX``
  * ``widths={column: px}``: fixed start width without measuring (cell
    widgets, action columns)
  * ``fill_min``: minimum width of the fill column; if the space does not
    suffice, the horizontal scroll bar appears. Other columns give up no
    space.
- ``ActionDelegate``: button in a cell without a cell widget
- ``ChipDelegate``: text with pills (and an optional title line) without cell widgets
- ``RadioDelegate``: radio button per row, exactly one checked (default)
- ``Tree``/``TreeWidget``: tree view with the same defaults
"""

from PySide6.QtCore import QEvent, QModelIndex, QObject, QPoint, QPointF, QRect, QRectF, QSettings, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QFont, QFontMetrics, QIcon, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QMenu, QStyle, QStyledItemDelegate,
                               QStyleOptionHeader, QStyleOptionViewItem, QTableView, QTableWidget, QTreeView, QTreeWidget)

from . import icons, tokens
from .style import styled


class KitTexts(QObject):
    pass

# Same value as theme.STATE_ROLE, so that existing models still fit.
STATE_ROLE = int(Qt.ItemDataRole.UserRole) + 181
GROUP_ROLE = int(Qt.ItemDataRole.UserRole) + 182
# Muted addition of a group row (count, "· Meaning 1"), normal instead of semi-bold.
GROUP_DETAIL_ROLE = int(Qt.ItemDataRole.UserRole) + 183
CHIPS_ROLE = int(Qt.ItemDataRole.UserRole) + 183  # Sequence of texts for ChipDelegate
TITLE_ROLE = int(Qt.ItemDataRole.UserRole) + 184  # bold title line above the text (ChipDelegate)

ALIGN = {
    'left': Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
    'right': Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
    'center': Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
}
CELL_PADDING = tokens.SPACE_M
SORT_ARROW = 10  # Space for the sort arrow in the column header
MEASURE_ROWS = 200


_SELECTED = QStyle.StateFlag.State_Selected.value
_HAS_FOCUS = QStyle.StateFlag.State_HasFocus.value
_HAS_CHECK = QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator.value
_ALIGN_RIGHT = Qt.AlignmentFlag.AlignRight.value
_ALIGN_HCENTER = Qt.AlignmentFlag.AlignHCenter.value
_ELIDE_RIGHT = Qt.TextElideMode.ElideRight
_ELIDE_MIDDLE = Qt.TextElideMode.ElideMiddle
_FRAME_ROLES = ('selection', 'background', 'card', 'selection_text', 'text', 'muted', 'divider', 'accent', *tokens.STATES)
_ELIDE_LIMIT = 4096
_NO_ALIGNMENT = Qt.AlignmentFlag(0)


class KitDelegate(QStyledItemDelegate):
    """Draws cells with the defaults; the content stays with the model.

    Palette, colours, line and ``kit_dividers`` hold for one image (new with
    every ``Paint`` of the viewport), shortened texts come from a cache per text,
    width and font; state and alignment bits are integers instead of combined
    enums.
    """

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._frame = None
        self._elided = {}
        viewport = view.viewport() if hasattr(view, 'viewport') else None
        if viewport is not None:
            viewport.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Paint:
            self._frame = None
        return False

    def frame(self):
        """Values that stay the same within one image."""
        frame = self._frame
        if frame is None:
            p = tokens.palette(self.view)
            colors = {role: p.color(role) for role in _FRAME_ROLES}
            dividers = vars(self.view).get('kit_dividers')
            if dividers is None:
                dividers = getattr(type(self.view), 'kit_dividers', True)
            frame = self._frame = (colors, QPen(colors['divider'], 1) if dividers else None)
        return frame

    def elided(self, metrics, font, text, mode, width):
        key = (text, mode, width, font.key())
        value = self._elided.get(key)
        if value is None:
            if len(self._elided) >= _ELIDE_LIMIT:
                self._elided.clear()
            value = self._elided[key] = metrics.elidedText(text, mode, width)
        return value

    def initStyleOption(self, option, index):
        # Without TextAlignmentRole Qt keeps the alignment. Remembering the empty
        # alignment saves the second query of the role.
        option.displayAlignment = _NO_ALIGNMENT
        super().initStyleOption(option, index)
        if not option.displayAlignment.value:
            option.displayAlignment = self.view.kit_alignment(index.column())
        state = option.state.value
        if state & _HAS_FOCUS:
            option.state = QStyle.StateFlag(state & ~_HAS_FOCUS)

    def paint(self, painter, option, index):
        colors, divider = self.frame()
        styled_option = QStyleOptionViewItem(option)
        self.initStyleOption(styled_option, index)
        rect = option.rect
        group = bool(index.data(GROUP_ROLE))
        selected = bool(option.state.value & _SELECTED)
        painter.save()
        painter.fillRect(rect, colors['selection' if selected else 'background' if group else 'card'])
        font = styled_option.font
        if group:
            font.setWeight(font.Weight.DemiBold)
            painter.setFont(font)
        text = styled_option.text
        state = index.data(STATE_ROLE)
        text_rect = rect.adjusted(CELL_PADDING, 0, -CELL_PADDING, 0)
        alignment = styled_option.displayAlignment
        stateful = state in tokens.STATES
        if stateful:
            dot = tokens.DOT_SIZE
            top = rect.center().y() - dot // 2 + 1
            # The dot stands directly before the text, also in right-aligned and centred columns.
            needed = painter.fontMetrics().horizontalAdvance(text) + dot + tokens.SPACE_S
            free = max(0, text_rect.width() - needed)
            horizontal = alignment.value
            shift = free if horizontal & _ALIGN_RIGHT else free // 2 if horizontal & _ALIGN_HCENTER else 0
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colors[state])
            painter.drawEllipse(text_rect.left() + shift, top, dot, dot)
            text_rect.setLeft(text_rect.left() + shift + dot + tokens.SPACE_S)
            if shift:
                alignment = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if not styled_option.icon.isNull():
            side = tokens.ICON_SIZE
            icon_rect = QRect(text_rect.left(), rect.center().y() - side // 2, side, side)
            styled_option.icon.paint(painter, icon_rect)
            text_rect.setLeft(text_rect.left() + side + tokens.SPACE_S)
        if styled_option.features.value & _HAS_CHECK:
            # The style still draws the check box.
            check = QStyleOptionViewItem(styled_option)
            check.text = ''
            check.icon = type(check.icon)()
            style = self.view.style()
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, check, painter, self.view)
            box = style.subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, check, self.view)
            text_rect.setLeft(max(text_rect.left(), box.right() + tokens.SPACE_S))
        if stateful:
            # The word of a state always has the state colour, also in selected rows and
            # whether or not the model sets a foreground colour.
            painter.setPen(colors[state])
        else:
            foreground = None if selected else index.data(Qt.ItemDataRole.ForegroundRole)
            if foreground is not None:
                painter.setPen(foreground.color() if hasattr(foreground, 'color') else foreground)
            else:
                painter.setPen(colors['selection_text' if selected else 'text'])
        detail = index.data(GROUP_DETAIL_ROLE) if group else None
        if text and detail:
            # Title semi-bold, addition normal and muted; if space is short, the title is shortened.
            normal = QFont(font)
            normal.setWeight(QFont.Weight.Normal)
            gap = tokens.SPACE_M
            detail_width = QFontMetrics(normal).horizontalAdvance(detail)
            title_width = max(0, text_rect.width() - detail_width - gap)
            title = self.elided(painter.fontMetrics(), painter.font(), text, _ELIDE_RIGHT, title_width)
            painter.drawText(text_rect.adjusted(0, 0, -(text_rect.width() - title_width), 0), alignment.value, title)
            used = min(title_width, painter.fontMetrics().horizontalAdvance(title))
            painter.setFont(normal)
            painter.setPen(colors['selection_text' if selected else 'muted'])
            painter.drawText(text_rect.adjusted(used + gap, 0, 0, 0), alignment.value,
                             self.elided(QFontMetrics(normal), normal, detail, _ELIDE_RIGHT, text_rect.width() - used - gap))
        elif text:
            elide = _ELIDE_MIDDLE if _looks_like_path(text) else _ELIDE_RIGHT
            painter.drawText(text_rect, alignment.value,
                             self.elided(painter.fontMetrics(), painter.font(), text, elide, text_rect.width()))
        if divider is not None:
            painter.setPen(divider)
            painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        if selected and self.view.visualRect(index).left() <= self.view.visualRect(index.siblingAtColumn(self.view.first_visible_column())).left():
            painter.fillRect(rect.left(), rect.top(), tokens.SELECTION_BAR, rect.height(), colors['accent'])
        painter.restore()

    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        hint.setWidth(self.content_width(index))
        hint.setHeight(getattr(self.view, 'kit_row_height', tokens.HEIGHT_ROW))
        return hint

    def content_width(self, index):
        """Width ``paint`` needs for this cell (same font, same spacing)."""
        from PySide6.QtGui import QFontMetrics
        self.view.ensurePolished()
        option = QStyleOptionViewItem()
        option.initFrom(self.view)
        option.font = self.view.font()
        self.initStyleOption(option, index)
        width = QFontMetrics(option.font).horizontalAdvance(option.text) + CELL_PADDING * 2
        if index.data(STATE_ROLE) in tokens.STATES:
            width += tokens.DOT_SIZE + tokens.SPACE_S
        if not option.icon.isNull():
            width += tokens.ICON_SIZE + tokens.SPACE_S
        if option.features & QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator:
            width += tokens.ICON_SIZE + tokens.SPACE_M
        return width + 2


def _looks_like_path(text):
    return bool(text) and (text[1:3] in (':\\', ':/') or text.startswith(('\\\\', '/')))


class KitHeader(QHeaderView):
    """Header of 32 px, bold, aligned like the column.

    The header draws text and sort arrow itself: the arrow has its own space at
    the right edge, the text ends before it and is shortened with "…" if needed.
    Subclasses change text and alignment as usual in
    ``initStyleOptionForIndex``.
    """

    def __init__(self, view):
        super().__init__(Qt.Orientation.Horizontal, view)
        self.view = view
        self._suppress_label = True
        self.setFixedHeight(tokens.HEIGHT_ROW)
        self.setHighlightSections(False)
        self.setSectionsClickable(True)

    def initStyleOptionForIndex(self, option, logical):
        super().initStyleOptionForIndex(option, logical)
        option.textAlignment = self.view.kit_alignment(logical)
        if self._suppress_label:
            # The style draws background and edge, ``paint_label`` text and arrow.
            option.text = ''
            option.icon = QIcon()
            option.sortIndicator = option.SortIndicator.None_

    def label_option(self, rect, logical):
        option = QStyleOptionHeader()
        self.initStyleOption(option)
        option.rect = rect
        option.section = logical
        self._suppress_label = False
        try:
            self.initStyleOptionForIndex(option, logical)
        finally:
            self._suppress_label = True
        return option

    def sorted_section(self, logical):
        return self.isSortIndicatorShown() and self.sortIndicatorSection() == logical

    def label_font(self):
        font = QFont(self.font())
        font.setPixelSize(tokens.FONT_BODY)
        font.setWeight(QFont.Weight(tokens.WEIGHT_BOLD))
        return font

    def paintSection(self, painter, rect, logical):
        super().paintSection(painter, rect, logical)
        self.paint_label(painter, rect, logical)
        # Subtle line between the headings: half the header height, centred, not
        # after the last visible column.
        visual = self.visualIndex(logical)
        if not any(not self.isSectionHidden(self.logicalIndex(v)) for v in range(visual + 1, self.count())):
            return
        painter.save()
        painter.setPen(QPen(tokens.palette(self).color('border'), 1))
        inset = rect.height() // 4
        x = rect.right()
        painter.drawLine(x, rect.top() + inset, x, rect.bottom() - inset)
        painter.restore()

    def label_rects(self, rect, logical):
        """Text area and arrow area of a column (arrow area empty without sorting)."""
        content = rect.adjusted(CELL_PADDING, 0, -CELL_PADDING, 0)
        if not self.sorted_section(logical):
            return content, QRect()
        arrow = QRect(content.right() - SORT_ARROW + 1, rect.center().y() - SORT_ARROW // 2,
                      SORT_ARROW, SORT_ARROW)
        return content.adjusted(0, 0, -(SORT_ARROW + tokens.SPACE_XS), 0), arrow

    def paint_label(self, painter, rect, logical):
        option = self.label_option(rect, logical)
        text_rect, arrow = self.label_rects(rect, logical)
        p = tokens.palette(self)
        painter.save()
        if not option.icon.isNull() and text_rect.width() > tokens.ICON_SIZE:
            icon = QRect(text_rect.left(), rect.center().y() - tokens.ICON_SIZE // 2,
                         tokens.ICON_SIZE, tokens.ICON_SIZE)
            option.icon.paint(painter, icon)
            text_rect.setLeft(icon.right() + 1 + tokens.SPACE_S)
        if option.text and text_rect.width() > 0:
            font = self.label_font()
            painter.setFont(font)
            painter.setPen(p.color('text'))
            text = QFontMetrics(font).elidedText(option.text, Qt.TextElideMode.ElideRight, text_rect.width())
            painter.drawText(text_rect, int(option.textAlignment | Qt.AlignmentFlag.AlignVCenter), text)
        if not arrow.isNull():
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(p.color('muted'), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            box = QRectF(arrow).adjusted(1.5, 2.5, -1.5, -2.5)
            middle = box.center().x()
            if self.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder:
                points = (QPointF(box.left(), box.bottom()), QPointF(middle, box.top()), QPointF(box.right(), box.bottom()))
            else:
                points = (QPointF(box.left(), box.top()), QPointF(middle, box.bottom()), QPointF(box.right(), box.top()))
            painter.drawPolyline(points)
        painter.restore()

    def label_width(self, logical):
        """Space that text, icon and sort arrow need (for the column width)."""
        option = self.label_option(QRect(0, 0, 10000, self.height()), logical)
        width = QFontMetrics(self.label_font()).horizontalAdvance(option.text or '') + CELL_PADDING * 2
        if not option.icon.isNull():
            width += tokens.ICON_SIZE + tokens.SPACE_S
        if self.isSortIndicatorShown():
            width += SORT_ARROW + tokens.SPACE_XS
        return width


FILL_BASE_MAX = 420


class ColumnLayout(QObject):
    """Rule for the column widths of a table (see the module documentation)."""

    def __init__(self, view, fill, *, key=None, settings=None, content_max=tokens.COLUMN_CONTENT_MAX,
                 caps=None, widths=None, fill_min=None):
        super().__init__(view)
        self.view = view
        self.fill = fill
        self.caps = dict(caps or {})
        self.fixed = dict(widths or {})
        self.fill_min = fill_min
        self.key = f'tables/{key}' if key else None
        self.settings = settings
        self.content_max = content_max
        self.busy = False
        self.user_sized = False
        self.fill_base = None
        self.pending = False
        self.width = None
        # Rows at the last measurement (``fit``); below ``MEASURE_ROWS``
        # ``content_changed`` measures again.
        self.measured_rows = 0
        # Content width of the fill column; valid until the model changes. Without
        # the cache every change of size measures up to 200 rows through the delegate,
        # and dragging the splitter of the preview stutters.
        self._fill_content = None
        # Only dragging the header with the mouse counts as a width of the user.
        self._dragging = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._apply)
        header = view.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(tokens.HEIGHT_ROW)
        header.sectionResized.connect(self._resized)
        header.sectionHandleDoubleClicked.connect(self.fit_to_content)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._menu)
        view.viewport().installEventFilter(self)
        view.installEventFilter(self)
        header.viewport().installEventFilter(self)
        self.schedule()

    def _alive(self):
        """During teardown Qt can still send signals when Python is already cleaning up."""
        from shiboken6 import isValid
        view = self.__dict__.get('view')
        return view is not None and 'user_sized' in self.__dict__ and isValid(view)

    # Measuring
    def heading_width(self, column):
        model = self.view.model()
        header = self.view.horizontalHeader()
        if isinstance(header, KitHeader):
            return header.label_width(column) + tokens.SPACE_S
        heading = model.headerData(column, Qt.Orientation.Horizontal) if model is not None else ''
        bold = header.font()
        bold.setWeight(bold.Weight.DemiBold)
        return QFontMetrics(bold).horizontalAdvance(str(heading or '')) + CELL_PADDING * 2 + tokens.SPACE_S

    def content_width(self, column, *, limit=True):
        if limit and column in self.fixed:
            return self.fixed[column]
        view = self.view
        model = view.model()
        if model is None:
            return 0
        view.ensurePolished()
        header = view.horizontalHeader()
        header.ensurePolished()
        width = self.heading_width(column)
        delegate = view.itemDelegateForColumn(column) or view.itemDelegate()
        measure = getattr(delegate, 'content_width', None)
        for row in range(min(model.rowCount(), MEASURE_ROWS)):
            index = model.index(row, column)
            if index.data(GROUP_ROLE):
                continue
            if measure is not None:
                width = max(width, measure(index))
            else:
                option = QStyleOptionViewItem()
                option.initFrom(view)
                width = max(width, delegate.sizeHint(option, index).width())
        return min(width, self.caps.get(column, self.content_max)) if limit else width

    def available(self):
        return self.view.viewport().width()

    # Rules
    def fit(self):
        """Start widths: content for all but the fill column, which gets the rest."""
        model = self.view.model()
        self.measured_rows = model.rowCount() if model is not None else 0
        header = self.view.horizontalHeader()
        self.busy = True
        try:
            for column in range(header.count()):
                if column != self.fill and not header.isSectionHidden(column):
                    header.resizeSection(column, self.content_width(column))
            self._fill_rest()
        finally:
            self.busy = False

    def _fill_rest(self):
        header = self.view.horizontalHeader()
        if not 0 <= self.fill < header.count() or header.isSectionHidden(self.fill):
            return
        visible = [c for c in range(header.count()) if c != self.fill and not header.isSectionHidden(c)]
        others = sum(header.sectionSize(c) for c in visible)
        if self.fill_min is not None:
            minimum = max(header.minimumSectionSize(), self.fill_min)
            # No other column gives up space; if space is short, the horizontal scroll
            # bar appears. Otherwise paths would be cut in the middle.
        else:
            minimum = max(header.minimumSectionSize(), min(self.fill_content(), self.caps.get(self.fill, self.content_max),
                                                           self.content_max // 2))
        # Base width: dragged by the user or saved, otherwise the content up to
        # FILL_BASE_MAX. The fill column never shrinks below it; the horizontal
        # scroll bar appears instead, e.g. when the preview is made wider.
        base = self.fill_base or self.fill_content()
        minimum = max(minimum, base)
        self.busy = True
        try:
            header.resizeSection(self.fill, max(minimum, self.available() - others))
        finally:
            self.busy = False

    def fill_content(self):
        """Content width of the fill column up to ``FILL_BASE_MAX``, cached."""
        if self._fill_content is None:
            self._fill_content = min(self.content_width(self.fill, limit=False), FILL_BASE_MAX)
        return self._fill_content

    def content_changed(self, *args):
        """Rows or values changed: discard the content width of the fill column.

        As long as nobody has dragged a width and the last measurement saw fewer
        than ``MEASURE_ROWS`` rows, the other columns are measured again too
        (bundled, once per event loop). Tables filled only after opening would
        otherwise keep the width of the heading and cut their values. Large tables
        are fully measured after ``MEASURE_ROWS`` rows and do not jump while loading.
        """
        self._fill_content = None
        if self._alive() and not self.user_sized and not self.busy and self.measured_rows < MEASURE_ROWS:
            self.schedule()

    def schedule(self):
        self._fill_content = None
        if not self.pending:
            self.pending = True
            self._timer.start()

    @Slot()
    def _apply(self):
        if not self._alive():
            return
        self.pending = False
        if not self._restore():
            self.fit()
        self.width = self.available()

    def _restore(self):
        if self.key is None or self.user_sized:
            return self.user_sized
        saved = self._settings().value(self.key)
        if not saved:
            return False
        header = self.view.horizontalHeader()
        try:
            widths = [int(v) for v in saved]
        except (TypeError, ValueError):
            return False
        if len(widths) != header.count():
            return False
        default = header.defaultSectionSize()
        others = [w for c, w in enumerate(widths) if c != self.fill and w > 0]
        if others and all(w == default for w in others):
            # Up to 0.39.15 defaults of Qt were saved instead of widths of the user: discard them.
            self._settings().remove(self.key)
            return False
        self.busy = True
        try:
            for column, width in enumerate(widths):
                header.resizeSection(column, max(header.minimumSectionSize(), width))
        finally:
            self.busy = False
        self.user_sized = True
        if 0 <= self.fill < len(widths):
            # Take a saved width of the fill column as lower limit only up to
            # FILL_BASE_MAX: a fill column once saved in a wide window would otherwise
            # force a scroll bar forever.
            self.fill_base = min(widths[self.fill], max(FILL_BASE_MAX, self.fill_min or 0))
        self._fill_rest()
        return True

    FILTERED = frozenset((
        QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.Show,
        QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.Resize))

    def eventFilter(self, watched, event):
        # Look at the kind of event first: while Qt takes the table apart it still sends
        # Destroy and ChildRemoved, and any call into the half-gone table crashes.
        if event.type() not in self.FILTERED or not self._alive():
            return False
        view = self.view
        if watched.parent() is view.horizontalHeader():
            if event.type() == QEvent.Type.MouseButtonPress:
                self._dragging = True
            elif event.type() == QEvent.Type.MouseButtonRelease:
                self._dragging = False
            return False
        if watched is view and event.type() in (QEvent.Type.Show, QEvent.Type.FontChange, QEvent.Type.StyleChange):
            # The font of the stylesheet applies only after polishing.
            if not self.user_sized:
                self.schedule()
            return False
        if event.type() == QEvent.Type.Resize and watched is self.view.viewport():
            if self.width is None:
                self.schedule()
            elif event.size().width() != self.width:
                self.width = event.size().width()
                self._fill_rest()
        return False

    @Slot(int, int, int)
    def _resized(self, column, old, new):
        if not self._alive():
            return
        if self.busy:
            return
        if not self._dragging:
            # The width comes from Qt or the app (column shown or hidden, new model), not
            # from the user: do not save it. Otherwise the defaults of Qt (100 px) count
            # as widths of the user and are restored forever. The same holds for the fill
            # column.
            return
        # The user drags: only this column changes, nothing is balanced.
        self.user_sized = True
        if column == self.fill:
            self.fill_base = new
        self.save()

    @Slot(int)
    def fit_to_content(self, column):
        if not self._alive():
            return
        header = self.view.horizontalHeader()
        self.busy = True
        try:
            header.resizeSection(column, self.content_width(column, limit=False))
        finally:
            self.busy = False
        self.user_sized = True
        if column == self.fill:
            self.fill_base = header.sectionSize(column)
        self.save()

    @Slot()
    def structure_changed(self):
        """New columns or a new model: new start widths, widths of the user stay."""
        if not self._alive():
            return
        if not self.user_sized:
            self.schedule()

    @Slot()
    def reset(self):
        if not self._alive():
            return
        self.user_sized = False
        self.fill_base = None
        if self.key:
            self._settings().remove(self.key)
        self.fit()

    def _settings(self):
        if self.settings is None:
            from .style import layout_settings
            self.settings = layout_settings()
        return self.settings

    def save(self):
        if self.key:
            header = self.view.horizontalHeader()
            self._settings().setValue(self.key, [header.sectionSize(c) for c in range(header.count())])

    @Slot(QPoint)
    def _menu(self, position):
        menu = QMenu(self.view)
        menu.addAction(KitTexts.tr('Reset column widths'), self.reset)
        menu.exec(self.view.horizontalHeader().mapToGlobal(position))


class _TableMixin:
    def kit_alignment(self, column):
        return ALIGN[self._kit_align.get(column, 'left')]

    def first_visible_column(self):
        header = self.horizontalHeader()
        return header.logicalIndex(next((v for v in range(header.count()) if not header.isSectionHidden(header.logicalIndex(v))), 0))

    def kit_style(self, p):
        return (f'QTableView{{background:{p.card};color:{p.text};border:1px solid {p.border};border-radius:{tokens.RADIUS}px;'
                f'gridline-color:transparent;outline:0;font-size:{tokens.FONT_BODY}px;'
                f'selection-background-color:{p.selection};selection-color:{p.selection_text};}}'
                f'QHeaderView::section{{background:{p.background};color:{p.text};border:0;'
                f'border-bottom:1px solid {p.border};padding:0 {CELL_PADDING}px;font-weight:{tokens.WEIGHT_BOLD};'
                f'font-size:{tokens.FONT_BODY}px;}}'
                f'QTableCornerButton::section{{background:{p.background};border:0;}}')

    def group_rows(self, first, last):
        """Group rows between ``first`` and ``last`` (inclusive).

        If the model knows its group rows, it returns them through
        ``model.group_rows(first, last)``; then not every row is asked for
        ``GROUP_ROLE`` (large result lists).
        """
        model = self.model()
        if model is None or last < first:
            return ()
        known = getattr(model, 'group_rows', None)
        if callable(known):
            return known(first, last)
        return (row for row in range(first, last + 1) if model.index(row, 0).data(GROUP_ROLE))

    def update_group_spans(self, *args):
        model = self.model()
        if model is None:
            return
        self.clearSpans()
        columns = model.columnCount()
        for row in self.group_rows(0, model.rowCount() - 1):
            self.setSpan(row, 0, 1, columns)

    def add_group_spans(self, parent, first, last):
        # Appended rows: check only these. Qt moves existing spans itself when rows
        # are inserted; checking all of them took 17 s for 10,000 results.
        model = self.model()
        if model is None or (parent is not None and parent.isValid()):
            return
        columns = model.columnCount()
        for row in self.group_rows(first, last):
            self.setSpan(row, 0, 1, columns)

    def column_layout(self):
        return self._kit_columns


def configure(view, *, fill, align=None, key=None, settings=None, selection='rows', multi=False,
              caps=None, widths=None, fill_min=None):
    """Apply the defaults to a ``QTableView``/``QTableWidget``.

    ``fill``: fill column (required). ``align``: ``{column: 'left'|'right'|'center'}``.
    ``key``: saves the widths of the user below ``tables/<key>``.
    ``caps``, ``widths``, ``fill_min``: see the module documentation.
    """
    if fill is None:
        raise TypeError('Every table names its fill column explicitly (fill=)')
    view._kit_align = dict(align or {})
    for value in view._kit_align.values():
        if value not in ALIGN:
            raise ValueError(f'Unknown alignment: {value}')
    if not isinstance(view.horizontalHeader(), KitHeader):
        view.setHorizontalHeader(KitHeader(view))
    view.setShowGrid(False)
    view.setWordWrap(False)
    view.setAlternatingRowColors(False)
    view.verticalHeader().hide()
    view.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
    view.verticalHeader().setDefaultSectionSize(tokens.HEIGHT_ROW)
    view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows if selection == 'rows'
                              else QAbstractItemView.SelectionBehavior.SelectItems)
    view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if multi
                          else QAbstractItemView.SelectionMode.SingleSelection)
    view.setItemDelegate(KitDelegate(view))
    view._kit_columns = ColumnLayout(view, fill, key=key, settings=settings, caps=caps, widths=widths, fill_min=fill_min)
    # theme.apply_layouts leaves tables with their own rule alone: no
    # InteractiveColumns, no second handler for double click or context menu.
    view.setProperty('ownColumns', True)
    view._header_actions = True
    view.reset_column_widths = view._kit_columns.reset
    view.setProperty('fillColumn', fill)
    view.setProperty('kitTable', True)
    styled(view, 'table')
    return view


def _watch_model(view):
    model = view.model()
    if model is None or getattr(view, '_kit_watched_model', None) is model:
        return
    view._kit_watched_model = model
    for signal in (model.modelReset, model.layoutChanged, model.rowsRemoved):
        signal.connect(view.update_group_spans)
    model.rowsInserted.connect(view.add_group_spans)
    for signal in (model.modelReset, model.columnsInserted, model.columnsRemoved):
        signal.connect(view._kit_columns.structure_changed)
    for signal in (model.rowsInserted, model.rowsRemoved, model.dataChanged, model.layoutChanged):
        signal.connect(view._kit_columns.content_changed)
    view.update_group_spans()


class Table(_TableMixin, QTableView):
    """``QTableView`` with defaults. ``fill`` is required."""

    def __init__(self, parent=None, *, fill, align=None, key=None, settings=None, selection='rows', multi=False,
                 caps=None, widths=None, fill_min=None):
        QTableView.__init__(self, parent)
        configure(self, fill=fill, align=align, key=key, settings=settings, selection=selection, multi=multi,
                  caps=caps, widths=widths, fill_min=fill_min)

    def setModel(self, model):
        super().setModel(model)
        _watch_model(self)
        self._kit_columns.schedule()


class TableWidget(_TableMixin, QTableWidget):
    """``QTableWidget`` with defaults. ``fill`` is required."""

    def __init__(self, rows=0, columns=0, parent=None, *, fill, align=None, key=None, settings=None,
                 selection='rows', multi=False, caps=None, widths=None, fill_min=None):
        QTableWidget.__init__(self, rows, columns, parent)
        configure(self, fill=fill, align=align, key=key, settings=settings, selection=selection, multi=multi,
                  caps=caps, widths=widths, fill_min=fill_min)
        _watch_model(self)

    def set_group_row(self, row, text, detail=''):
        """Group row across all columns; ``detail`` stands muted behind the title."""
        from PySide6.QtWidgets import QTableWidgetItem
        item = QTableWidgetItem(text)
        item.setData(GROUP_ROLE, True)
        if detail:
            item.setData(GROUP_DETAIL_ROLE, detail)
            tip = f'{text}   {detail}'
            item.setToolTip(tip)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.setItem(row, 0, item)
        self.setSpan(row, 0, 1, max(1, self.columnCount()))
        return item



class ActionDelegate(KitDelegate):
    """Button in a table cell, without a cell widget.

    ``label`` is a text or a function ``index -> text`` (empty: no button) or
    ``index -> (text, kind)``. Kind per cell: ``'action'`` (button),
    ``'danger'`` (button with warning text), ``'plain'`` (muted text only, no
    button, not clickable, e.g. "Managed externally").
    A click or space/enter on the cell sends ``triggered(index)``.
    ``danger=True`` colours the text like ``Button(danger=True)``. The column
    needs no measurement: ``widths={column: ActionDelegate.width_for(view, text)}``.
    """
    triggered = Signal(QModelIndex)

    def __init__(self, view, label, *, danger=False):
        super().__init__(view)
        self.label = label
        self.danger = danger
        self.pressed = None
        view.installEventFilter(self)

    def cell(self, index):
        value = self.label(index) if callable(self.label) else self.label
        if isinstance(value, tuple):
            text, kind = value
        else:
            text, kind = value, 'danger' if self.danger else 'action'
        if kind not in ('action', 'danger', 'plain'):
            raise ValueError(f'Unknown kind: {kind}')
        return str(text or ''), kind

    def text(self, index):
        return self.cell(index)[0]

    def clickable(self, index):
        text, kind = self.cell(index)
        return bool(text) and kind != 'plain' and bool(index.flags() & Qt.ItemFlag.ItemIsEnabled)

    def button_rect(self, rect, index):
        width = min(rect.width() - 2 * tokens.SPACE_S, self.width_for(self.view, self.text(index)) - 2 * tokens.SPACE_S)
        height = tokens.HEIGHT_CONTROL - 4
        return QRect(rect.center().x() - width // 2, rect.center().y() - height // 2 + 1, width, height)

    @staticmethod
    def width_for(view, text):
        return view.fontMetrics().horizontalAdvance(text) + 2 * tokens.SPACE_L + 2 * tokens.SPACE_S + 2

    def paint(self, painter, option, index):
        p = tokens.palette(self.view)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        painter.fillRect(option.rect, p.color('selection' if selected else 'card'))
        painter.setPen(QPen(p.color('divider'), 1))
        painter.drawLine(option.rect.left(), option.rect.bottom(), option.rect.right(), option.rect.bottom())
        text, kind = self.cell(index)
        if text and kind == 'plain':
            painter.setPen(p.color('muted'))
            painter.drawText(option.rect.adjusted(CELL_PADDING, 0, -CELL_PADDING, 0),
                             int(Qt.AlignmentFlag.AlignCenter), text)
        elif text:
            box = self.button_rect(option.rect, index)
            enabled = bool(index.flags() & Qt.ItemFlag.ItemIsEnabled)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(p.color('accent_line' if self.pressed == index else 'border'), 1))
            painter.setBrush(p.color('selection' if self.pressed == index else 'card'))
            painter.drawRoundedRect(box.adjusted(0, 0, -1, -1), tokens.RADIUS, tokens.RADIUS)
            painter.setPen(p.color('muted' if not enabled else 'danger' if kind == 'danger' else 'text'))
            painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter), text)
        painter.restore()

    def content_width(self, index):
        return self.width_for(self.view, self.text(index))

    def editorEvent(self, event, model, option, index):
        if not self.clickable(index):
            return False
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and self.button_rect(option.rect, index).contains(event.position().toPoint()):
            self.pressed = QModelIndex(index)
            self.view.viewport().update(option.rect)
            return True
        if kind == QEvent.Type.MouseButtonRelease and self.pressed is not None:
            hit = self.pressed == index and self.button_rect(option.rect, index).contains(event.position().toPoint())
            self.pressed = None
            self.view.viewport().update(option.rect)
            if hit:
                self.triggered.emit(QModelIndex(index))
            return True
        return False

    def eventFilter(self, watched, event):
        view = self.__dict__.get('view')
        if view is None or watched is not view:
            return super().eventFilter(watched, event)
        if event.type() == QEvent.Type.KeyPress and event.key() in (
                Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            current = self.view.currentIndex()
            if current.isValid() and self.view.itemDelegateForColumn(current.column()) is self and self.clickable(current):
                self.triggered.emit(QModelIndex(current))
                return True
        return False


class _TreeMixin:
    """Tree with defaults: rows of 32 px, no lines, line icons as arrows."""

    def _kit_setup(self, selection):
        self.setUniformRowHeights(True)
        self.setIndentation(tokens.ICON_SIZE + tokens.SPACE_M)
        self.setRootIsDecorated(True)
        self.setAlternatingRowColors(False)
        self.setAnimated(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if selection == 'multi'
                              else QAbstractItemView.SelectionMode.SingleSelection)
        self.header().setStretchLastSection(True)
        self.setProperty('ownColumns', True)
        self._header_actions = True
        self.setProperty('kitTable', True)
        styled(self, 'tree')

    def kit_style(self, p):
        return (f'QTreeView{{background:{p.card};color:{p.text};border:1px solid {p.border};border-radius:{tokens.RADIUS}px;'
                f'outline:0;font-size:{tokens.FONT_BODY}px;show-decoration-selected:1;'
                f'selection-background-color:{p.selection};selection-color:{p.selection_text};}}'
                f'QTreeView::item{{min-height:{tokens.HEIGHT_ROW - 2}px;border-bottom:1px solid {p.divider};padding:0 {tokens.SPACE_S}px;}}'
                f'QTreeView::item:selected{{background:{p.selection};color:{p.selection_text};}}'
                f'QTreeView::branch{{background:{p.card};border-bottom:1px solid {p.divider};image:none;}}'
                f'QTreeView::branch:selected{{background:{p.selection};}}'
                f'QHeaderView::section{{background:{p.background};color:{p.text};border:0;'
                f'border-bottom:1px solid {p.border};padding:0 {CELL_PADDING}px;font-weight:{tokens.WEIGHT_BOLD};'
                f'min-height:{tokens.HEIGHT_ROW - 1}px;}}')

    # Interface for KitDelegate (state dot through STATE_ROLE, selection bar):
    #   tree.setItemDelegateForColumn(1, KitDelegate(tree))
    def kit_alignment(self, column):
        return ALIGN['left']

    def first_visible_column(self):
        header = self.header()
        return header.logicalIndex(next((v for v in range(header.count()) if not header.isSectionHidden(header.logicalIndex(v))), 0))

    def horizontalHeader(self):
        return self.header()

    def drawBranches(self, painter, rect, index):
        super().drawBranches(painter, rect, index)
        model = self.model()
        if model is None or not (model.hasChildren(index) or (hasattr(model, 'canFetchMore') and model.canFetchMore(index))):
            return
        side = tokens.ICON_SIZE
        name = 'chevron-down' if self.isExpanded(index) else 'chevron-right'
        image = icons.pixmap(name, tokens.palette(self).muted)
        painter.drawPixmap(rect.right() - side - tokens.SPACE_XS, rect.center().y() - side // 2, image)


class Tree(_TreeMixin, QTreeView):
    """``QTreeView`` with defaults (``selection='single'|'multi'``)."""

    def __init__(self, parent=None, *, selection='single'):
        QTreeView.__init__(self, parent)
        self._kit_setup(selection)


class TreeWidget(_TreeMixin, QTreeWidget):
    """``QTreeWidget`` with defaults; entries through ``QTreeWidgetItem`` as usual."""

    def __init__(self, parent=None, *, selection='single'):
        QTreeWidget.__init__(self, parent)
        self._kit_setup(selection)



def _row_background(painter, p, option, index, view):
    selected = bool(option.state & QStyle.StateFlag.State_Selected)
    painter.fillRect(option.rect, p.color('selection' if selected else 'background' if index.data(GROUP_ROLE) else 'card'))
    painter.setPen(QPen(p.color('divider'), 1))
    painter.drawLine(option.rect.left(), option.rect.bottom(), option.rect.right(), option.rect.bottom())
    if selected and hasattr(view, 'first_visible_column') and index.column() == view.first_visible_column():
        painter.fillRect(option.rect.left(), option.rect.top(), tokens.SELECTION_BAR, option.rect.height(), p.color('accent'))
    return selected


class ChipDelegate(KitDelegate):
    """Text with pills in a cell, drawn instead of cell widgets.

    ``DisplayRole``: text; ``CHIPS_ROLE``: sequence of pill texts behind the
    text, per pill also ``(text, 'warning')`` for the attention colour (e.g.
    "probably", "from the name"); ``TITLE_ROLE`` (optional): a bold line above,
    then the row has two lines:
    ``view.verticalHeader().setDefaultSectionSize(ChipDelegate.TWO_LINES)``.
    Cell widgets cover the lines and stay behind when rows are grouped; this
    component does not.
    """
    TWO_LINES = tokens.HEIGHT_ROW + 20

    def chip_width(self, text):
        metrics = self._chip_metrics()
        return metrics.horizontalAdvance(text) + 2 * tokens.SPACE_M + 2

    def _chip_metrics(self):
        from PySide6.QtGui import QFontMetrics
        font = self.view.font()
        font.setPixelSize(tokens.FONT_SMALL)
        return QFontMetrics(font)

    def paint(self, painter, option, index):
        p = tokens.palette(self.view)
        painter.save()
        selected = _row_background(painter, p, option, index, self.view)
        rect = option.rect.adjusted(CELL_PADDING, 0, -CELL_PADDING, 0)
        title = index.data(TITLE_ROLE)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or '')
        chips = [chip if isinstance(chip, tuple) else (str(chip), 'default') for chip in (index.data(CHIPS_ROLE) or ())]
        chips = [(str(text), tone) for text, tone in chips]
        metrics = painter.fontMetrics()
        if title:
            bold = painter.font()
            bold.setWeight(bold.Weight.DemiBold)
            painter.setFont(bold)
            painter.setPen(p.color('selection_text' if selected else 'text'))
            top = QRect(rect.left(), rect.top() + tokens.SPACE_S, rect.width(), metrics.height())
            painter.drawText(top, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                             painter.fontMetrics().elidedText(str(title), Qt.TextElideMode.ElideRight, rect.width()))
            painter.setFont(self.view.font())
            line = QRect(rect.left(), top.bottom() + tokens.SPACE_XS, rect.width(), tokens.HEIGHT_CHIP)
        else:
            line = QRect(rect.left(), rect.center().y() - tokens.HEIGHT_CHIP // 2, rect.width(), tokens.HEIGHT_CHIP)
        x = line.left()
        if text:
            room = line.width() - sum(self.chip_width(c) + tokens.SPACE_XS for c, _ in chips)
            shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(metrics.horizontalAdvance('…'), room - tokens.SPACE_S))
            painter.setPen(p.color('selection_text' if selected else 'text'))
            painter.drawText(QRect(x, line.top(), line.width(), line.height()),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), shown)
            x += metrics.horizontalAdvance(shown) + tokens.SPACE_S
        small = self._chip_metrics()
        font = self.view.font()
        font.setPixelSize(tokens.FONT_SMALL)
        painter.setFont(font)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for chip, tone in chips:
            width = self.chip_width(chip)
            if x + width > line.right():
                width = max(0, line.right() - x)
                if width < 2 * tokens.SPACE_M + small.horizontalAdvance('…'):
                    break
            box = QRect(x, line.top(), width, tokens.HEIGHT_CHIP)
            warning = tone == 'warning'
            painter.setPen(QPen(p.color('warning' if warning else 'chip_border'), 1))
            painter.setBrush(p.color('banner_warning' if warning else 'chip'))
            painter.drawRoundedRect(QRectF(box).adjusted(.5, .5, -.5, -.5), tokens.CHIP_RADIUS, tokens.CHIP_RADIUS)
            painter.setPen(p.color('warning' if warning else 'chip_text'))
            painter.drawText(box.adjusted(tokens.SPACE_M, 0, -tokens.SPACE_M, 0), int(Qt.AlignmentFlag.AlignCenter),
                             small.elidedText(chip, Qt.TextElideMode.ElideRight, box.width() - 2 * tokens.SPACE_M))
            x += width + tokens.SPACE_XS
        painter.restore()

    def content_width(self, index):
        metrics = self.view.fontMetrics()
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or '')
        chips = sum(self.chip_width(str(c)) + tokens.SPACE_XS for c in (index.data(CHIPS_ROLE) or ()))
        return 2 * CELL_PADDING + metrics.horizontalAdvance(text) + tokens.SPACE_S + chips

    def sizeHint(self, option, index):
        height = self.TWO_LINES if index.data(TITLE_ROLE) else tokens.HEIGHT_ROW
        return QSize(self.content_width(index), height)


class RadioDelegate(KitDelegate):
    """Radio button per row in one column; exactly one is checked.

    State in the model through ``CheckStateRole`` (``Checked`` = chosen). A click
    or space chooses the row, sets all other rows of the column to
    ``Unchecked`` and sends ``chosen(index)``. Text for screen readers: ``label``.
    """
    chosen = Signal(QModelIndex)

    def __init__(self, view, *, label='Standard'):
        super().__init__(view)
        self.label = label
        view.installEventFilter(self)

    def indicator(self, rect):
        side = tokens.ICON_SIZE
        return QRect(rect.center().x() - side // 2, rect.center().y() - side // 2 + 1, side, side)

    def paint(self, painter, option, index):
        p = tokens.palette(self.view)
        painter.save()
        _row_background(painter, p, option, index, self.view)
        box = QRectF(self.indicator(option.rect)).adjusted(1.5, 1.5, -1.5, -1.5)
        checked = index.data(Qt.ItemDataRole.CheckStateRole) in (Qt.CheckState.Checked, Qt.CheckState.Checked.value, 2)
        enabled = bool(index.flags() & Qt.ItemFlag.ItemIsEnabled)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(p.color('accent' if checked and enabled else 'border' if enabled else 'divider'), 1.5))
        painter.setBrush(p.color('card'))
        painter.drawEllipse(box)
        if checked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(p.color('accent' if enabled else 'muted'))
            painter.drawEllipse(box.adjusted(3.5, 3.5, -3.5, -3.5))
        painter.restore()

    def content_width(self, index):
        return tokens.ICON_SIZE + 2 * CELL_PADDING

    def choose(self, index):
        model = index.model()
        if model is None or not (index.flags() & Qt.ItemFlag.ItemIsEnabled):
            return
        for row in range(model.rowCount(index.parent())):
            other = model.index(row, index.column(), index.parent())
            model.setData(other, Qt.CheckState.Checked if row == index.row() else Qt.CheckState.Unchecked,
                          Qt.ItemDataRole.CheckStateRole)
        self.chosen.emit(QModelIndex(index))

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.Type.MouseButtonRelease and self.indicator(option.rect).adjusted(-6, -6, 6, 6).contains(
                event.position().toPoint()):
            self.choose(index)
            return True
        return event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) and \
            self.indicator(option.rect).adjusted(-6, -6, 6, 6).contains(event.position().toPoint())

    def eventFilter(self, watched, event):
        view = self.__dict__.get('view')
        if view is None or watched is not view:
            return super().eventFilter(watched, event)
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space:
            current = view.currentIndex()
            if current.isValid() and view.itemDelegateForColumn(current.column()) is self:
                self.choose(current)
                return True
        return False
