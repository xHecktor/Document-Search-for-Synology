"""Menus with check marks and rows with details."""
import functools
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QLabel, QMenu, QWidget)
from . import icons, tokens
from .style import refresh, styled
from .texts import StatusLine


# Characters without a glyph in Segoe UI: at the first use Windows looks for a substitute font, about
# 400 ms in the GUI thread. Never use them in visible text or a tooltip; the kit draws arrows itself.
FALLBACK_GLYPHS = '▾▸▴↳⋯✎⚠✓✕✖⌄'
MENU_MARK_SIZE = 9


def menu_mark(color):
    """Menu arrow as an embedded image (``chevron-down``) for rich-text links; no text character."""
    return _menu_mark(str(color))


@functools.lru_cache(maxsize=32)
def _menu_mark(color):
    import base64
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    icons.pixmap('chevron-down', color, size=MENU_MARK_SIZE).save(buffer, 'PNG')
    encoded = base64.b64encode(bytes(data)).decode('ascii')
    return (f'<img src="data:image/png;base64,{encoded}" width="{MENU_MARK_SIZE}" '
            f'height="{MENU_MARK_SIZE}" style="vertical-align:middle;">')


class _CheckAction(QAction):
    """Check box row for ``CheckMenu``: for Qt an ordinary entry (no native tick,
    no tick column, no style of its own), for Python checkable
    (``isCheckable``, ``isChecked``, ``setChecked``, ``check_toggled``).

    Reason: for checked entries Windows replaces the check box icon by a tick; a
    stylesheet per menu cost up to 1.8 s when creating it; an own proxy style
    led to an access violation on Windows when the menu opened."""
    check_toggled = Signal(bool)

    def __init__(self, text, parent, group=None):
        super().__init__(text, parent)
        self._on = False
        self.group = group  # Choice group (round, exactly one on) or None (check box)

    def isCheckable(self):
        return True

    def isChecked(self):
        return self._on

    def setChecked(self, on):
        on = bool(on)
        if on != self._on:
            self._on = on
            self.check_toggled.emit(on)


class CheckMenu(QMenu):
    """Menu with check boxes that stays open while checking.

    ``add_check(text, key, checked=False, note='')`` adds a check box row; a
    click or space toggles it without closing the menu. Enter or a double click
    on a check box row chooses only this one (all others off) and closes. On
    closing, ``committed(dict)`` sends the state ``{key: bool}``, but only if it
    changed since opening. Ordinary actions (``addAction``) close as usual::

        menu = CheckMenu()
        menu.addSection('Search for "invocie"')
        menu.add_check('invocie', 'typed', checked=True, note='typed')
        menu.add_caption('Receipt, bill')   # group of meanings, not selectable
        menu.committed.connect(apply)
    """
    committed = Signal(dict)
    choice_changed = Signal(str, object)
    choice_confirmed = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._checks = {}
        self._opened = {}
        self.aboutToShow.connect(self._remember)
        self.aboutToHide.connect(self._finish)
        # Check boxes as icons (_paint_box); for Qt the rows are not checkable, so
        # that Windows draws no tick of its own (_CheckAction).

    def add_check(self, text, key, *, checked=False, note=''):
        action = _CheckAction(f'{text}\t{note}' if note else text, self)
        self.addAction(action)
        action.setChecked(bool(checked))
        action.setData(key)
        action.check_toggled.connect(lambda _on, item=action: self._paint_box(item))
        action.enabledChanged.connect(lambda _on, item=action: self._paint_box(item))
        self._checks[key] = action
        self._paint_box(action)
        return action

    def add_choice(self, text, key, group, *, checked=False, note=''):
        """Round choice button: exactly one per ``group`` is on. A click, space or
        enter chooses it; a click does not switch a chosen button off. Click and
        space keep the menu open and send ``choice_changed(group, key)`` at once;
        enter chooses and closes. A click, space or enter on the button already
        chosen sends ``choice_confirmed(group, key)`` (confirmed on purpose, e.g. a
        preselected "as typed")."""
        action = _CheckAction(f'{text}\t{note}' if note else text, self, group)
        self.addAction(action)
        action.setData(key)
        action.check_toggled.connect(lambda on, item=action: self._choice_toggled(item, on))
        action.enabledChanged.connect(lambda _on, item=action: self._paint_box(item))
        self._checks[key] = action
        if checked:
            action.setChecked(True)
        self._paint_box(action)
        return action

    def choice(self, group):
        """Key of the chosen button of the group or ``None``."""
        for key, action in self._checks.items():
            if action.group == group and action.isChecked():
                return key
        return None

    def _choice_toggled(self, action, on):
        if on:
            for other in self._checks.values():
                if other is not action and other.group == action.group and other.isChecked():
                    other.setChecked(False)
        self._paint_box(action)
        if on:
            self.choice_changed.emit(action.group, action.data())

    def _select(self, action):
        if action.group is None:
            action.setChecked(not action.isChecked())
        elif not action.isChecked():
            action.setChecked(True)
        else:
            self.choice_confirmed.emit(action.group, action.data())

    def set_tail(self, anchor, fill):
        """Replace everything after ``anchor``, also while the menu is open (e.g.
        similar terms after another choice of the meaning): removes the entries that
        follow, calls ``fill(menu)`` and adapts the size. Check boxes after it count anew."""
        actions = self.actions()
        position = actions.index(anchor)
        if self.activeAction() in actions[position + 1:]:
            self.setActiveAction(anchor)
        for item in actions[position + 1:]:
            self.removeAction(item)
            key = item.data() if isinstance(item, _CheckAction) else None
            if key is not None and self._checks.get(key) is item:
                del self._checks[key]
                self._opened.pop(key, None)
            item.deleteLater()
        fill(self)
        self._fit_entries()

    def _fit_entries(self):
        """Size and place of the open menu after a change of its entries. ``adjustSize`` would
        stop at two thirds of the screen and cut off wide or long menus."""
        size = self.sizeHint()
        screen = self.screen().availableGeometry()
        self.resize(size.boundedTo(screen.size()))
        if self.isVisible():
            corner = self.geometry()
            self.move(max(screen.left(), min(self.x(), screen.right() + 1 - corner.width())),
                      max(screen.top(), min(self.y(), screen.bottom() + 1 - corner.height())))

    def _paint_box(self, action):
        """Check box as an icon, drawn by the kit: Windows 11 draws
        ``PE_IndicatorCheckBox`` into an image without an area, and a checked box
        then appears as a tick without the box."""
        from PySide6.QtCore import QPointF, QRectF
        from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap, QPolygonF
        size = 14
        ratio = self.devicePixelRatioF() or 1.0
        pixmap = QPixmap(int(size * ratio), int(size * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        p = tokens.palette(self)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        box = QRectF(0.5, 0.5, size - 1, size - 1)
        # Disabled entries grey instead of accent (as ``CheckBox``).
        accent = p.color('accent') if action.isEnabled() else p.color('border')
        mark = p.color('on_accent') if action.isEnabled() else p.color('muted')
        if getattr(action, 'group', None) is not None:
            painter.setPen(QPen(accent if action.isChecked() else p.color('muted'), 1))
            painter.setBrush(p.color('card'))
            painter.drawEllipse(box)
            if action.isChecked():
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent if action.isEnabled() else p.color('muted'))
                painter.drawEllipse(QRectF(4, 4, size - 8, size - 8))
        elif action.isChecked():
            painter.setPen(QPen(accent, 1))
            painter.setBrush(accent)
            painter.drawRoundedRect(box, 2.5, 2.5)
            pen = QPen(mark, 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPolyline(QPolygonF([QPointF(3.4, 7.3), QPointF(5.9, 9.8), QPointF(10.6, 4.4)]))
        else:
            painter.setPen(QPen(p.color('muted'), 1))
            painter.setBrush(p.color('card'))
            painter.drawRoundedRect(box, 2.5, 2.5)
        painter.end()
        action.setIcon(QIcon(pixmap))
        action.setIconVisibleInMenu(True)

    def addSection(self, text):
        """Heading of a section, visible in every style (Windows shows
        ``QMenu.addSection`` only as a line): a line (except at the very top) and a
        semi-bold heading, not selectable."""
        if self.actions():
            self.addSeparator()
        return self.add_caption(text, heading=True)

    def add_caption(self, text, *, heading=False):
        """Small grey subheading within a section (e.g. a group of meanings), not
        selectable, skipped by the keyboard."""
        from PySide6.QtWidgets import QWidgetAction
        label = QLabel(text)
        label.setContentsMargins(tokens.SPACE_L + tokens.SPACE_S, tokens.SPACE_XS, tokens.SPACE_M, 0)
        styled(label, 'menu-heading' if heading else 'menu-caption')
        if heading:
            label.kit_style = lambda p: (f'QLabel{{color:{p.text};font-size:{tokens.FONT_SMALL}px;'
                                         f'font-weight:{tokens.WEIGHT_BOLD};background:transparent;}}')
        else:
            label.kit_style = lambda p: f'QLabel{{color:{p.muted};font-size:{tokens.FONT_SMALL}px;background:transparent;}}'
        refresh(label)
        action = QWidgetAction(self)
        action.setDefaultWidget(label)
        action.setEnabled(False)
        self.addAction(action)
        return action

    def add_more(self, text, fill):
        """Entry "More …" that keeps the menu open: a click or enter calls
        ``fill(menu)``; new entries (``add_caption``/``add_check``) appear in its
        place, the entry itself disappears."""
        action = self.addAction(text)
        action.setData(('more', fill))
        return action

    def _expand(self, action):
        _kind, fill = action.data()
        position = self.actions().index(action)
        following = self.actions()[position + 1:]
        for item in following:
            self.removeAction(item)
        self.removeAction(action)
        fill(self)
        for item in following:
            self.addAction(item)
        self._fit_entries()

    def _more_at(self, action):
        data = action.data() if action is not None else None
        return isinstance(data, tuple) and len(data) == 2 and data[0] == 'more'

    def state(self):
        return {key: action.isChecked() for key, action in self._checks.items()}

    def set_state(self, values):
        for key, value in values.items():
            if key in self._checks:
                self._checks[key].setChecked(bool(value))

    def only(self, key):
        """Only this check box on (the others off), choice buttons stay; closes."""
        self.set_state({name: name == key for name, action in self._checks.items() if action.group is None})
        self.close()

    def _remember(self):
        self._opened = self.state()

    def _finish(self):
        current = self.state()
        if current != self._opened:
            self._opened = current
            self.committed.emit(current)

    def _check_at(self, position):
        action = self.actionAt(position)
        return action if action is not None and action.isCheckable() and action.isEnabled() else None

    def mouseReleaseEvent(self, event):
        more = self.actionAt(event.position().toPoint())
        if self._more_at(more):
            self._expand(more)
            event.accept()
            return
        action = self._check_at(event.position().toPoint())
        if action is None:
            return super().mouseReleaseEvent(event)
        self._select(action)
        event.accept()

    def mouseDoubleClickEvent(self, event):
        action = self._check_at(event.position().toPoint())
        if action is None:
            return super().mouseDoubleClickEvent(event)
        if action.group is not None:
            self._select(action)
            self.close()
        else:
            self.only(action.data())
        event.accept()

    def keyPressEvent(self, event):
        action = self.activeAction()
        if self._more_at(action) and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self._expand(action)
            event.accept()
            return
        if action is not None and action.isCheckable() and action.isEnabled():
            if event.key() == Qt.Key.Key_Space:
                self._select(action)
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if action.group is not None:
                    self._select(action)
                    self.close()
                else:
                    self.only(action.data())
                event.accept()
                return
        super().keyPressEvent(event)


def menu_row(menu, widget, *, width=None):
    """Information row (``StatusLine``, ``Hint`` …) as a menu entry with a fixed minimum width.

    A ``QMenu`` follows the reported widths; wrapping texts report too little and
    the detail of a ``StatusLine`` would be shortened. The row gets
    ``MENU_INFO_WIDTH`` and margins like menu entries, the detail of a
    ``StatusLine`` stays complete, wrapping text wraps only at this width.
    Returns the ``QWidgetAction``.
    """
    from PySide6.QtWidgets import QVBoxLayout, QWidgetAction
    width = tokens.MENU_INFO_WIDTH if width is None else width
    inner = width - 2 * tokens.SPACE_M
    box = QWidget(menu)
    layout = QVBoxLayout(box)
    layout.setContentsMargins(tokens.SPACE_M, tokens.SPACE_XS, tokens.SPACE_M, tokens.SPACE_XS)
    layout.setSpacing(0)
    widget.setParent(box)
    layout.addWidget(widget)
    if isinstance(widget, StatusLine):
        detail = widget.detail
        detail.setMinimumWidth(detail.fontMetrics().horizontalAdvance(detail.text()) + tokens.SPACE_S
                               if detail.text() else 0)
    # Only the given text itself wraps at the width of the row; image or icon
    # fields (QLabel with pixmap, e.g. the account dot) and parts of a combined
    # row keep their natural width.
    if isinstance(widget, QLabel) and widget.wordWrap() and widget.pixmap().isNull() and widget.text():
        widget.setFixedWidth(inner)
        height = widget.heightForWidth(inner)
        if height > 0:
            widget.setMinimumHeight(height)
    box.setMinimumWidth(width)
    box.adjustSize()
    action = QWidgetAction(menu)
    action.setDefaultWidget(box)
    menu.addAction(action)
    return action
