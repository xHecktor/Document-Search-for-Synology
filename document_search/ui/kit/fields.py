"""Input fields for text, numbers, sizes, dates and choices."""
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (QAbstractSpinBox, QCheckBox, QComboBox, QDateEdit,
                               QDateTimeEdit, QDoubleSpinBox, QHBoxLayout, QLineEdit,
                               QSpinBox, QWidget)
from . import icons, tokens
from .style import refresh, styled
from .buttons import IconButton
from .texts import Hint


class KitTexts(QObject):
    pass


# ---------------------------------------------------------------- Inputs

def _spin_buttons(selector):
    # Without this rule Qt makes the input line 1 px wide with NoButtons plus a
    # stylesheet, and the value is invisible (there is a regression test).
    if selector not in ('QSpinBox', 'QDoubleSpinBox'):
        return ''
    return (f'{selector}::up-button,{selector}::down-button'
            '{width:0;border:0;subcontrol-origin:border;}')


def _input_sheet(selector, p, grouped=False):
    return _base_input_sheet(selector, p, grouped) + _spin_buttons(selector)


def _base_input_sheet(selector, p, grouped=False):
    if grouped:
        return (f'{selector}{{min-height:{tokens.HEIGHT_CONTROL - 2}px;max-height:{tokens.HEIGHT_CONTROL - 2}px;'
                f'padding:0 {tokens.SPACE_S}px;border:0;border-radius:0;background:{p.card};color:{p.text};'
                f'font-size:{tokens.FONT_BODY}px;selection-background-color:{p.selection};selection-color:{p.selection_text};}}'
                f'{selector}:focus{{background:{p.selection};}}'
                f'{selector}:disabled{{color:{p.muted};}}')
    return (f'{selector}{{min-height:{tokens.HEIGHT_CONTROL - 2}px;max-height:{tokens.HEIGHT_CONTROL - 2}px;'
            f'padding:0 {tokens.SPACE_M}px;border:1px solid {p.border};border-radius:{tokens.RADIUS}px;'
            f'background:{p.card};color:{p.text};font-size:{tokens.FONT_BODY}px;'
            f'selection-background-color:{p.selection};selection-color:{p.selection_text};}}'
            f'{selector}:focus{{border-color:{p.accent_line};}}'
            f'{selector}:disabled{{background:{p.background};color:{p.muted};}}')


class TextField(QLineEdit):
    """Input field of 28 px."""
    def __init__(self, text='', parent=None, *, placeholder='', width=None):
        super().__init__(text, parent)
        self.setPlaceholderText(placeholder)
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        if width:
            self.setFixedWidth(width)
        styled(self, 'text-field')

    def kit_style(self, p):
        return _input_sheet('QLineEdit', p, bool(self.property('kitGrouped')))


class NumberField(QSpinBox):
    """Number field of 90 px without arrows; mouse wheel only with focus.

    ``grouped=True`` shows thousands separators of the region (``QLocale``;
    ``10.000`` in Germany), for amounts such as results or MB; not for numbers
    such as ports or years."""
    def __init__(self, minimum=0, maximum=999999, value=0, parent=None, *, suffix='', grouped=False):
        super().__init__(parent)
        self.setGroupSeparatorShown(grouped)
        self.setRange(minimum, maximum)
        self.setValue(value)
        self.setSuffix(suffix)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setFixedSize(tokens.NUMBER_FIELD, tokens.HEIGHT_CONTROL)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        styled(self, 'number-field')

    def kit_style(self, p):
        return _input_sheet('QSpinBox', p, bool(self.property('kitGrouped')))

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class LimitField(NumberField):
    """Size limit in MB (90 px). ``unlimited=True`` allows the entry "unlimited"
    above the maximum (``limit()`` then returns ``None``). ``set_ceiling(mb)``
    limits the maximum from outside, e.g. to the value of another field
    (``cap_by``); a higher value is lowered."""
    limit_changed = Signal()

    def __init__(self, value=0, parent=None, *, maximum=100000, unlimited=False):
        self._maximum = maximum
        self._unlimited = unlimited
        self._ceiling = None
        super().__init__(0, maximum + (1 if unlimited else 0), 0, parent, grouped=True)
        self.set_limit(value)
        self.valueChanged.connect(lambda _value: self.limit_changed.emit())

    @staticmethod
    def unlimited_text():
        #: Size limit field without an upper limit; also typed by the user.
        return KitTexts.tr('unlimited')

    def _is_unlimited_value(self, value):
        return self._unlimited and self._ceiling is None and value > self._maximum

    def textFromValue(self, value):
        if self._is_unlimited_value(value):
            return self.unlimited_text()
        return f'{self.locale().toString(int(value))} MB'

    def _number(self, text):
        clean = text.strip().lower()
        if clean.endswith('mb'):
            clean = clean[:-2].strip()
        for separator in {self.locale().groupSeparator(), '.', ',', '\u00a0', '\u202f', ' '}:
            clean = clean.replace(separator, '')
        return clean

    def valueFromText(self, text):
        clean = self._number(text)
        if self._unlimited and clean and not clean[0].isdigit():
            return self._maximum + 1
        return int(clean or 0)

    def validate(self, text, position):
        from PySide6.QtGui import QValidator
        clean = self._number(text)
        if not clean:
            return QValidator.State.Intermediate, text, position
        if not clean[0].isdigit():
            word = self.unlimited_text().lower()
            if self._unlimited and self._ceiling is None and word.startswith(clean):
                state = QValidator.State.Acceptable if clean == word else QValidator.State.Intermediate
                return state, text, position
            return QValidator.State.Invalid, text, position
        if not clean.isdigit():
            return QValidator.State.Invalid, text, position
        state = QValidator.State.Acceptable if int(clean) <= min(self.maximum(), self._maximum) else QValidator.State.Intermediate
        return state, text, position

    def limit(self):
        """MB as ``int``; ``None`` for "unlimited"."""
        value = self.value()
        return None if self._is_unlimited_value(value) else value

    def set_limit(self, value):
        """``None`` sets "unlimited" (only with ``unlimited=True``)."""
        if value is None:
            if not self._unlimited:
                raise ValueError('This field has no unlimited value.')
            value = self._maximum + 1
        self.setValue(max(0, min(int(value), self.maximum())))

    def set_ceiling(self, ceiling):
        """Maximum from outside; ``None`` removes the limit."""
        self._ceiling = None if ceiling is None else max(0, int(ceiling))
        top = self._maximum + (1 if self._unlimited else 0)
        self.setMaximum(top if self._ceiling is None else min(self._ceiling, self._maximum))
        self.lineEdit().setText(self.textFromValue(self.value()))

    def cap_by(self, other):
        """This field never above ``other`` (the preview limit never above the one for opening)."""
        follow = lambda: self.set_ceiling(other.limit())
        other.limit_changed.connect(follow)
        follow()
        return self


class SizeField(QWidget):
    """File size with a selectable unit (KB, MB, GB; powers of ten as in the size
    column). Value in bytes, 0 = not given. Default unit MB. Signal ``changed``
    when value or unit change; the unit does not convert the value, it applies
    to the number entered."""
    UNITS = (('KB', 1000), ('MB', 1000 ** 2), ('GB', 1000 ** 3))
    changed = Signal()

    def __init__(self, parent=None, *, unit='MB', maximum_bytes=10 ** 15):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(tokens.SPACE_XS)
        self.amount = DecimalField(0, maximum_bytes / 1000, 0, decimals=2, width=tokens.NUMBER_FIELD)
        self.unit = Choice([(name, factor) for name, factor in self.UNITS])
        self.unit.setCurrentIndex(next(i for i, (name, _) in enumerate(self.UNITS) if name == unit))
        self.unit.setAccessibleName(KitTexts.tr('Unit'))
        row.addWidget(self.amount)
        row.addWidget(self.unit)
        row.addStretch(1)
        self._exact = None
        self._setting = False
        self.amount.valueChanged.connect(self._edited)
        self.unit.currentIndexChanged.connect(self._edited)

    def _edited(self, *_):
        if self._setting:
            return
        self._exact = None
        self.changed.emit()

    def bytes(self):
        """Value in bytes. After ``set_bytes`` exactly that value until the user
        changes number or unit (a lossless round trip, also if the display rounds to
        two decimals)."""
        if self._exact is not None:
            return self._exact
        return round(self.amount.value() * self.unit.currentData())

    def set_bytes(self, value):
        """Set the value without ``changed``. The largest unit is chosen in which the
        number is readable (0.01 to 9999) and exact with two decimals; for 0 the
        unit stays."""
        value = max(0, int(value or 0))
        factor = self.unit.currentData()

        def fits(f):
            amount = value / f
            return 0.01 <= amount < 10000 and round(amount, 2) * f == value
        if value:
            factor = next((f for _, f in reversed(self.UNITS) if fits(f)),
                          next((f for _, f in reversed(self.UNITS) if value / f >= 1), self.UNITS[0][1]))
        self._setting = True
        try:
            self.unit.setCurrentIndex(self.unit.findData(factor))
            self.amount.setValue(value / factor)
        finally:
            self._setting = False
        self._exact = value

    def text(self):
        """Readable text for summaries, e.g. "1.5 MB"."""
        return f'{self.amount.textFromValue(self.amount.value())} {self.unit.currentText()}' if self.bytes() else ''


class Choice(QComboBox):
    """Drop-down list of 28 px; entries as text or ``(text, value)``."""
    def __init__(self, options=(), parent=None, *, editable=False, placeholder=''):
        super().__init__(parent)
        for option in options:
            text, value = option if isinstance(option, tuple) else (option, option)
            self.addItem(text, value)
        if editable:
            # Own input plus suggestions (e.g. the address of the NAS). New input is not
            # added to the list; ``currentText()`` reads it.
            self.setEditable(True)
            self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            self.lineEdit().setPlaceholderText(placeholder)
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        styled(self, 'choice')


    def set_option_enabled(self, value, enabled, note=''):
        """Lock or unlock an entry; when locked, ``note`` stands behind the text
        (e.g. ``'Z:'`` → ``'Z: in use (home, disconnected)'``) and in the tooltip.
        The current choice never jumps to a locked entry."""
        index = self.findData(value)
        if index < 0:
            raise ValueError(f'Unknown entry: {value!r}')
        item = self.model().item(index)
        base = item.data(Qt.ItemDataRole.UserRole + 1) or item.text()
        item.setData(base, Qt.ItemDataRole.UserRole + 1)
        item.setEnabled(bool(enabled))
        label = base if enabled or not note else f'{base} {note}'
        item.setText(label)
        item.setToolTip('' if enabled else note)
        if not enabled and self.currentIndex() == index:
            free = next((i for i in range(self.count()) if self.model().item(i).isEnabled()), -1)
            self.setCurrentIndex(free)
    def kit_style(self, p):
        return (_input_sheet('QComboBox', p)
                + f'QComboBox::drop-down{{border:0;width:{tokens.HEIGHT_CONTROL - 4}px;}}'
                f'QComboBox::down-arrow{{image:none;width:0;}}'
                f'QComboBox QLineEdit{{border:0;padding:0;background:transparent;color:{p.text};'
                f'selection-background-color:{p.selection};selection-color:{p.selection_text};}}'
                f'QComboBox QAbstractItemView{{background:{p.card};color:{p.text};border:1px solid {p.border};'
                f'selection-background-color:{p.selection};selection-color:{p.selection_text};}}')

    def paintEvent(self, event):
        super().paintEvent(event)
        # Own arrow as a line icon, so that light/dark is right.
        with QPainter(self) as painter:
            side = tokens.ICON_SIZE
            image = icons.pixmap('chevron-down', tokens.palette(self).muted if not self.isEnabled() else tokens.palette(self).text)
            painter.drawPixmap(self.width() - side - tokens.SPACE_S, (self.height() - side) // 2, image)

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class CheckBox(QCheckBox):
    """Check box with the text colour of the tokens.

    Long text wraps instead of deciding the minimum width of the window: minimum
    width about twelve characters, the height follows the width.
    ``wrap=False``: one line, "…" if space is short and the full text in the
    tooltip (rows of a fixed height, e.g. ``CheckRow``).
    """
    MIN_CHARS = 12

    def __init__(self, text='', parent=None, *, checked=False, wrap=True, emphasis=False):
        super().__init__(text, parent)
        self.wrap = wrap
        self.emphasis = bool(emphasis)
        self.match = ''
        self.setChecked(checked)
        policy = self.sizePolicy()
        policy.setHeightForWidth(wrap)
        self.setSizePolicy(policy)
        styled(self, 'check-box')

    def _text_left(self):
        from PySide6.QtWidgets import QStyle, QStyleOptionButton
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.rect = self.rect()
        return self.style().subElementRect(QStyle.SubElement.SE_CheckBoxContents, option, self).left()

    def _single_width(self):
        return super().sizeHint().width()

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        if not self.text():
            return hint
        short = self._text_left() + self.fontMetrics().horizontalAdvance('M') * self.MIN_CHARS
        hint.setWidth(min(hint.width(), short))
        return hint

    def hasHeightForWidth(self):
        return self.wrap and bool(self.text())

    def heightForWidth(self, width):
        single = super().sizeHint().height()
        if not self.wrap or width >= self._single_width():
            return single
        text_width = max(1, width - self._text_left())
        bound = self.fontMetrics().boundingRect(0, 0, text_width, 10000, Qt.TextFlag.TextWordWrap, self.text())
        return max(single, bound.height() + 4)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def set_emphasis(self, emphasis):
        """Semi-bold text, e.g. group rows of the result filters."""
        if bool(emphasis) != self.emphasis:
            self.emphasis = bool(emphasis)
            refresh(self)
            self.updateGeometry()

    def set_match(self, term):
        """Highlights ``term`` semi-bold in the text (search field of a group); empty
        highlights nothing. Only on one line (``wrap=False``)."""
        term = (term or '').strip()
        if term != self.match:
            self.match = term
            self.update()

    def _match_span(self):
        if not self.match or self.wrap:
            return None
        start = self.text().casefold().find(self.match.casefold())
        return (start, start + len(self.match)) if start >= 0 else None

    def _paint_match(self, painter, line, span):
        from PySide6.QtGui import QFontMetrics
        start, end = span
        text = self.text()
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        normal = QFont(painter.font())
        strong = QFont(normal)
        strong.setWeight(QFont.Weight.Bold if self.emphasis else QFont.Weight.DemiBold)
        x = line.left()
        for piece, chosen in ((text[:start], normal), (text[start:end], strong), (text[end:], normal)):
            if not piece:
                continue
            painter.setFont(chosen)
            painter.drawText(line.adjusted(x - line.left(), 0, 0, 0), flags, piece)
            x += QFontMetrics(chosen).horizontalAdvance(piece)
        painter.setFont(normal)

    def kit_style(self, p):
        weight = 600 if self.emphasis else 400
        return (f'QCheckBox{{color:{p.text};background:transparent;font-size:{tokens.FONT_BODY}px;font-weight:{weight};spacing:{tokens.SPACE_M}px;}}'
                f'QCheckBox:disabled{{color:{p.muted};}}'
                f'QCheckBox::indicator{{width:14px;height:14px;border:1px solid {p.muted};border-radius:2px;background:{p.card};}}'
                f'QCheckBox::indicator:checked{{background:{p.accent};border-color:{p.accent};}}'
                f'QCheckBox::indicator:indeterminate{{background:{p.card};border-color:{p.accent};}}'
                f'QCheckBox::indicator:focus{{border-color:{p.accent_line};}}'
                # Disabled: the state stays visible, but grey instead of accent.
                f'QCheckBox::indicator:disabled{{background:{p.background};border-color:{p.border};}}'
                f'QCheckBox::indicator:checked:disabled{{background:{p.border};border-color:{p.border};}}'
                f'QCheckBox::indicator:indeterminate:disabled{{background:{p.background};border-color:{p.border};}}')

    def paintEvent(self, event):
        from PySide6.QtWidgets import QStyle, QStyleOptionButton
        span = self._match_span()
        if self.text() and (self.width() < self._single_width() or span is not None):
            option = QStyleOptionButton()
            self.initStyleOption(option)
            option.text = ''
            painter = QPainter(self)
            indicator = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
            if self.wrap:
                indicator.moveTop(2 + (self.fontMetrics().lineSpacing() - indicator.height()) // 2)
            else:
                indicator.moveTop((self.height() - indicator.height()) // 2)
            option.rect = indicator
            self.style().drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorCheckBox, option, painter, self)
            painter.setPen(self.palette().color(self.foregroundRole()))
            text = self.rect().adjusted(self._text_left(), 2, 0, 0)
            if self.wrap:
                painter.drawText(text, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap), self.text())
            else:
                line = self.rect().adjusted(self._text_left(), 0, 0, 0)
                shown = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, line.width())
                if span is not None and shown == self.text():
                    painter.setFont(self.font())
                    self._paint_match(painter, line, span)
                else:
                    painter.drawText(line, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), shown)
            painter.end()
            box = indicator
        else:
            super().paintEvent(event)
            option = QStyleOptionButton()
            self.initStyleOption(option)
            box = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
        if self.checkState() == Qt.CheckState.PartiallyChecked:
            # Partial state (e.g. a filter whose results changed their status):
            # a filled square instead of the tick.
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(tokens.palette(self).color('accent' if self.isEnabled() else 'muted'))
                painter.drawRoundedRect(box.center().x() - 3, box.center().y() - 3, 8, 8, 1, 1)
        elif self.isChecked():
            with QPainter(self) as painter:
                p = tokens.palette(self)
                image = icons.pixmap('check', p.on_accent if self.isEnabled() else p.muted, size=12)
                painter.drawPixmap(box.center().x() - 5, box.center().y() - 5, image)


class CheckRow(QWidget):
    """Row of a list of choices (result filters): check box with text and icon,
    counter on the right, space for the expand arrow.

    Every row is exactly ``HEIGHT_CONTROL`` high, with or without an arrow; the
    space for the arrow always stays free, so that the counters line up.
    ``level`` indents rows by ``INDENT`` px per level. Signals:
    ``toggled(bool)`` of the check box, ``expanded(bool)`` of the arrow::

        row = CheckRow('Documents', count=409, expandable=True)
        row.toggled.connect(apply)
        row.expanded.connect(body.setVisible)

    ``group=True`` (or ``set_group``) makes the name semi-bold for group rows;
    ``set_match(term)`` highlights a match in the name.
    """
    toggled = Signal(bool)
    expanded = Signal(bool)
    INDENT = 20

    def __init__(self, text, parent=None, *, count=None, icon=None, expandable=False, level=0, tristate=False,
                 group=False):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(self.INDENT * level, 0, 0, 0)
        row.setSpacing(tokens.SPACE_S)
        self.checkbox = CheckBox(text, self, wrap=False, emphasis=group)
        self.checkbox.setToolTip(text)
        self.checkbox.setTristate(bool(tristate))
        if icon is not None:
            self.checkbox.setIcon(icon)
        self.checkbox.toggled.connect(self.toggled)
        self.count = Hint('', self)
        self.count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.arrow = IconButton('chevron-right', KitTexts.tr('Expand %1').replace('%1', text), self)
        self.arrow.clicked.connect(lambda: self.set_expanded(not self._expanded))
        row.addWidget(self.checkbox, 1)
        row.addWidget(self.count)
        row.addWidget(self.arrow)
        self._expanded = False
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        self.set_count(count)
        self.set_expandable(expandable)

    def set_count(self, count):
        self.count.setText('' if count is None else str(count))

    def set_group(self, group):
        """Group row (name semi-bold), e.g. "People" below "Photos"."""
        self.checkbox.set_emphasis(group)

    def set_match(self, term):
        """Match in the name semi-bold (search field of the group)."""
        self.checkbox.set_match(term)

    def set_expandable(self, expandable):
        # The space stays reserved, so that the counters of all rows line up.
        policy = self.arrow.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.arrow.setSizePolicy(policy)
        self.arrow.setVisible(bool(expandable))

    def is_expanded(self):
        return self._expanded

    def set_expanded(self, expanded):
        expanded = bool(expanded)
        if expanded == self._expanded:
            return
        self._expanded = expanded
        self.arrow.set_icon('chevron-down' if expanded else 'chevron-right')
        self.expanded.emit(expanded)

    def isChecked(self):
        return self.checkbox.isChecked()

    def setChecked(self, checked):
        self.checkbox.setChecked(checked)


class DecimalField(QDoubleSpinBox):
    """Decimal number of 28 px; full precision inside, shown without needless zeros."""
    def __init__(self, minimum=0.0, maximum=1e18, value=0.0, parent=None, *, decimals=3, suffix='', width=None):
        super().__init__(parent)
        self.setDecimals(decimals)
        self.setRange(minimum, maximum)
        self.setValue(value)
        self.setSuffix(suffix)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        if width:
            self.setFixedWidth(width)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        styled(self, 'decimal-field')

    def textFromValue(self, value):
        text = self.locale().toString(float(value), 'f', self.decimals())
        point = self.locale().decimalPoint()
        if point in text:
            text = text.rstrip('0').rstrip(point)
        return text

    def kit_style(self, p):
        return _input_sheet('QDoubleSpinBox', p, bool(self.property('kitGrouped')))

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class _CalendarField:
    """Common parts of date and date with time: calendar, own arrow."""
    def _setup(self, display_format):
        self.setCalendarPopup(True)
        self.setDisplayFormat(display_format)
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _sheet(self, selector, p):
        return (_input_sheet(selector, p)
                + f'{selector}::drop-down{{border:0;width:{tokens.HEIGHT_CONTROL - 4}px;}}'
                f'{selector}::down-arrow{{image:none;width:0;}}')

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            side = tokens.ICON_SIZE
            p = tokens.palette(self)
            image = icons.pixmap('calendar', p.text if self.isEnabled() else p.muted)
            painter.drawPixmap(self.width() - side - tokens.SPACE_S, (self.height() - side) // 2, image)

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class DateField(_CalendarField, QDateEdit):
    """Date of 28 px, shown as ``dd.MM.yyyy``, calendar on a click."""
    def __init__(self, parent=None, *, display_format='dd.MM.yyyy'):
        QDateEdit.__init__(self, parent)
        self._setup(display_format)
        styled(self, 'date-field')

    def kit_style(self, p):
        return self._sheet('QDateEdit', p)


class DateTimeField(_CalendarField, QDateTimeEdit):
    """Date with time of 28 px, shown as ``dd.MM.yyyy HH:mm:ss``."""
    def __init__(self, parent=None, *, display_format='dd.MM.yyyy HH:mm:ss'):
        QDateTimeEdit.__init__(self, parent)
        self._setup(display_format)
        styled(self, 'date-time-field')

    def kit_style(self, p):
        return self._sheet('QDateTimeEdit', p)
