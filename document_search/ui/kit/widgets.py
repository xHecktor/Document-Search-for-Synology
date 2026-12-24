"""Single controls: buttons, states, chips, paths, texts."""

import functools

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt, Signal
from PySide6.QtGui import QAction, QFont, QGuiApplication, QIcon, QKeySequence, QPainter
from PySide6.QtWidgets import (QAbstractSpinBox, QButtonGroup, QCheckBox, QComboBox, QDateEdit,
                               QDateTimeEdit, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QPushButton, QSizePolicy, QSpinBox, QToolButton, QWidget)

from . import icons, tokens
from .style import control_sheet, font, refresh, styled


class KitTexts(QObject):
    pass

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



# ---------------------------------------------------------------- Texts

class Heading(QLabel):
    """Page title 18 px or subheading 13 px bold."""
    def __init__(self, text='', parent=None, *, level=1):
        super().__init__(text, parent)
        self.level = level
        font(self, tokens.FONT_TITLE if level == 1 else tokens.FONT_BODY, bold=True)
        styled(self, 'heading')

    def kit_style(self, p):
        return f'QLabel{{color:{p.text};background:transparent;}}'


class Hint(QLabel):
    """Explanatory text of 12 px, wrapping; muted or with a tone.

    ``tone``: ``'muted'`` (default), ``'warning'``, ``'error'``, ``'info'``,
    ``'ready'`` (green, a successful correction such as "Bracket added");
    colour from the palette. ``set_tone()`` changes it at runtime. Replaces
    ``QLabel[uiRole="muted"|"reason"|"warning"|"error"|"info"]``,
    ``#mutedHint`` and ``#slowHelpRow``.
    """
    TONES = ('muted', 'warning', 'error', 'info', 'ready')

    def __init__(self, text='', parent=None, *, wrap=True, tone='muted'):
        super().__init__(text, parent)
        self.tone = self._checked(tone)
        self.setWordWrap(wrap)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        font(self, tokens.FONT_SMALL)
        styled(self, 'hint')

    def _checked(self, tone):
        if tone not in self.TONES:
            raise ValueError(f'Unknown tone: {tone}')
        return tone

    def set_tone(self, tone):
        tone = self._checked(tone)
        if tone != self.tone:
            self.tone = tone
            refresh(self)

    def kit_style(self, p):
        return f'QLabel{{color:{getattr(p, self.tone)};background:transparent;}}'


# ---------------------------------------------------------------- Buttons

class Button(QPushButton):
    """Primary (``primary=True``) or secondary button, 28 px high.

    ``danger=True``: secondary button with warning text for deleting/removing; never a primary button.
    """
    def __init__(self, text='', parent=None, *, primary=False, icon=None, danger=False):
        if primary and danger:
            raise ValueError('A destructive button is never the primary button')
        super().__init__(text, parent)
        self.primary = primary
        self.danger = danger
        self.attention = False
        self.icon_name = icon
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        self.setIconSize(QSize(tokens.ICON_SIZE, tokens.ICON_SIZE))
        styled(self, 'button')

    def set_primary(self, primary):
        self.primary = bool(primary)
        if not self.primary:
            self.attention = False
        styled(self, 'button')

    def set_attention(self, attention):
        """Emphasise the primary button in the attention colour (e.g. "Update search").

        Only for ``primary=True``; replaces ``QPushButton#searchButton[dirty="true"]``.
        """
        if attention and not self.primary:
            raise ValueError('Only a primary button can be highlighted')
        if bool(attention) != self.attention:
            self.attention = bool(attention)
            refresh(self)

    def is_attention(self):
        return self.attention

    def kit_style(self, p):
        return control_sheet('QPushButton', p, primary=self.primary, attention=self.attention,
                             extra=f'color:{p.danger};' if self.danger else '')

    def kit_refresh(self):
        if self.icon_name:
            self.setIcon(icons.icon(self.icon_name, self, on_accent=self.primary,
                                    role='danger' if self.danger else 'text'))


class Link(QLabel):
    """Text link (underlined, accent colour); signal ``clicked``.

    For jumps to another place of the app ("Programs and updates"), not for
    actions; actions are a ``Button``.
    """
    clicked = Signal()

    def __init__(self, text='', parent=None):
        super().__init__(parent)
        self._text = text
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(text)
        self.linkActivated.connect(lambda _href: self.clicked.emit())
        styled(self, 'link')

    def text_value(self):
        return self._text

    def setText(self, text):
        self._text = text
        self.setAccessibleName(text)
        self.kit_refresh()

    def kit_style(self, p):
        return f'QLabel{{background:transparent;font-size:{tokens.FONT_BODY}px;}}'

    def kit_refresh(self):
        from html import escape
        p = tokens.palette(self)
        color = p.accent_line if self.isEnabled() else p.muted
        markup = f'<a href="#" style="color:{color};text-decoration:underline;">{escape(self._text)}</a>'
        QLabel.setText(self, markup)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.isEnabled():
            self.clicked.emit()
            return
        super().keyPressEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            self.kit_refresh()



class ChoiceLink(Link):
    """Word with a menu of choices: bold, italic, dotted underline, with an arrow.

    A click, space or enter opens ``menu`` below the word; ``menu_requested``
    comes first (to fill it when needed). For suggestions about a word, not for
    jumps (``Link``) or actions (``Button``).

    ``strong=False`` (or ``set_strong``): normal instead of bold and italic,
    e.g. a corrected or offered word. ``set_extra('+2')`` adds a small mark
    (number of terms searched in addition), empty removes it.
    """
    menu_requested = Signal()

    def __init__(self, text='', parent=None, menu=None, *, strong=True):
        self._strong = bool(strong)
        self._extra = ''
        super().__init__(text, parent)
        self.menu = menu
        self.clicked.connect(self.open_menu)

    def set_strong(self, strong):
        self._strong = bool(strong)
        self.kit_refresh()

    def set_extra(self, extra):
        self._extra = extra or ''
        self.setAccessibleName(f'{self._text} {self._extra}'.strip())
        self.kit_refresh()

    def set_menu(self, menu):
        self.menu = menu

    def open_menu(self):
        self.menu_requested.emit()
        if self.menu is not None and not self.menu.isEmpty():
            self.menu.popup(self.mapToGlobal(self.rect().bottomLeft()))

    def kit_refresh(self):
        from html import escape
        p = tokens.palette(self)
        color = p.accent_line if self.isEnabled() else p.muted
        strong = getattr(self, '_strong', True)
        weight = tokens.WEIGHT_BOLD if strong else 400
        style = 'italic' if strong else 'normal'
        extra = getattr(self, '_extra', '')
        badge = (f'<span style="font-style:normal;font-weight:{tokens.WEIGHT_BOLD};font-size:{tokens.FONT_SMALL - 1}px;'
                 f'color:{p.text};background:{p.selection};">&nbsp;{escape(extra)}&nbsp;</span>') if extra else ''
        markup = (f'<a href="#" style="color:{color};font-weight:{weight};font-style:{style};'
                  f'text-decoration:none;border-bottom:1px dotted {color};">{escape(self._text)}</a>{badge}'
                  f'<a href="#" style="color:{color};text-decoration:none;"><span style="font-style:normal;'
                  f'font-weight:normal;">&nbsp;{menu_mark(color)}</span></a>')
        QLabel.setText(self, markup)

class IconButton(QToolButton):
    """Icon button 28 × 28 with a line icon of 16 px. The label is required."""
    def __init__(self, icon, label, parent=None, *, checkable=False, size=tokens.HEIGHT_CONTROL):
        if not label:
            raise ValueError('IconButton needs a label (tooltip and accessible name)')
        super().__init__(parent)
        self.icon_name = icon
        self.setToolTip(label)
        self.setAccessibleName(label)
        self.setCheckable(checkable)
        self.setAutoRaise(True)
        self.setFixedSize(size, size)
        self.setIconSize(QSize(tokens.ICON_SIZE, tokens.ICON_SIZE))
        # A mouse click gives no focus: otherwise a button that was switched off
        # stays visibly shaded and looks switched on.
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.toggled.connect(lambda _checked: self.kit_refresh())
        styled(self, 'icon-button')

    def set_icon(self, name):
        self.icon_name = name
        self.kit_refresh()

    def kit_style(self, p):
        if self.property('kitGrouped'):
            return (f'QToolButton{{border:1px solid transparent;border-radius:0;background:transparent;padding:0;}}'
                    f'QToolButton:hover{{background:{p.background};}}'
                    f'QToolButton:focus{{border-color:{p.accent_line};}}'
                    f'QToolButton:checked{{background:{p.accent};}}'
                    # A disabled button never shows "on": that would be a full accent area
                    # with an invisible icon.
                    f'QToolButton:checked:disabled{{background:{p.background};}}'
                    f'QToolButton::menu-indicator{{image:none;width:0;}}')
        return (f'QToolButton{{border:1px solid transparent;border-radius:{tokens.RADIUS}px;background:transparent;padding:0;}}'
                f'QToolButton:hover{{background:{p.background};border-color:{p.border};}}'
                f'QToolButton:focus{{border-color:{p.accent_line};}}'
                f'QToolButton:checked{{background:{p.selection};border-color:{p.accent_line};}}'
                f'QToolButton:checked:disabled{{background:transparent;border-color:transparent;}}'
                f'QToolButton::menu-indicator{{image:none;width:0;}}')

    def kit_refresh(self):
        grouped_on = bool(self.property('kitGrouped')) and self.isChecked() and self.isEnabled()
        self.setIcon(icons.icon(self.icon_name, self, on_accent=grouped_on))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            self.kit_refresh()


class SegmentedGroup(QWidget):
    """Connected buttons; exactly one is active and filled.

    Options as text or ``(text, value)``. Interface as ``QComboBox``
    (``currentIndex``, ``currentData``, ``findData`` …), so that windows can use
    it without changing their logic.

    Icon segments: ``icons={value: (icon name, label)}``. A segment without text
    is 28 px wide; the label becomes tooltip and text for screen readers. In the
    active segment the icon changes to ``on_accent``.
    """
    currentIndexChanged = Signal(int)

    def __init__(self, options, parent=None, *, icons=None, compact=False):
        super().__init__(parent)
        self.icon_names = dict(icons or {})
        self.compact = compact
        self.options = tuple(options)
        if len(self.options) < 2:
            raise ValueError('SegmentedGroup needs at least two options')
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.buttons = []
        self.index = -1
        last = len(self.options) - 1
        for index, option in enumerate(self.options):
            button = QPushButton(self.itemText(index), self)
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setFixedHeight(tokens.HEIGHT_CONTROL)
            button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            button.setProperty('segment', 'only' if last == 0 else 'first' if index == 0 else 'last' if index == last else 'middle')
            self.group.addButton(button, index)
            row.addWidget(button)
            self.buttons.append(button)
            symbol = self.icon_names.get(self.itemData(index))
            if symbol:
                button.setIconSize(QSize(tokens.ICON_SIZE, tokens.ICON_SIZE))
                button.setToolTip(symbol[1])
                button.setAccessibleName(symbol[1])
                if not button.text():
                    button.setProperty('iconOnly', True)
                    button.setFixedWidth(tokens.HEIGHT_CONTROL)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.group.idClicked.connect(self.setCurrentIndex)
        styled(self, 'segmented')
        self._fit_widths()
        self.setCurrentIndex(0)

    def kit_refresh(self):
        for index, button in enumerate(self.buttons):
            symbol = self.icon_names.get(self.itemData(index))
            if symbol:
                button.setIcon(icons.icon(symbol[0], self, on_accent=index == self.index))

    def setItemText(self, index, text):
        """Change the label; the width follows the new text."""
        option = self.options[index]
        options = list(self.options)
        options[index] = (text, option[1]) if isinstance(option, tuple) else text
        if not isinstance(option, tuple):
            # The value stays the old text, so that findData still matches.
            options[index] = (text, option)
        self.options = tuple(options)
        button = self.buttons[index]
        button.setText(text)
        self._fit_widths()
        button.adjustSize()
        button.updateGeometry()
        self.updateGeometry()

    def padding(self):
        return tokens.SPACE_M if self.compact else tokens.SPACE_L

    def _fit_widths(self):
        # The active segment is bold; take the width of the bold font, otherwise it is cut off.
        from PySide6.QtGui import QFontMetrics
        bold = QFont(self.font())
        bold.setPixelSize(tokens.FONT_BODY)
        bold.setWeight(QFont.Weight.DemiBold if tokens.WEIGHT_BOLD == 600 else QFont.Weight.Bold)
        metrics = QFontMetrics(bold)
        for button in self.buttons:
            if button.property('iconOnly'):
                continue
            extra = tokens.ICON_SIZE + tokens.SPACE_XS if not button.icon().isNull() else 0
            button.setMinimumWidth(metrics.horizontalAdvance(button.text()) + 2 * self.padding() + extra + 2)

    def kit_style(self, p):
        r = tokens.RADIUS
        return (
            f'QPushButton{{min-height:{tokens.HEIGHT_CONTROL - 2}px;max-height:{tokens.HEIGHT_CONTROL - 2}px;padding:0 {self.padding()}px;'
            f'border:1px solid {p.border};border-radius:0;background:{p.card};color:{p.text};font-size:{tokens.FONT_BODY}px;}}'
            f'QPushButton[segment="middle"],QPushButton[segment="last"]{{border-left:0;}}'
            f'QPushButton[segment="first"]{{border-top-left-radius:{r}px;border-bottom-left-radius:{r}px;}}'
            f'QPushButton[segment="last"]{{border-top-right-radius:{r}px;border-bottom-right-radius:{r}px;}}'
            f'QPushButton:hover{{background:{p.background};}}'
            f'QPushButton:focus{{border-color:{p.accent_line};}}'
            f'QPushButton:checked{{background:{p.accent};border-color:{p.accent};color:{p.on_accent};font-weight:{tokens.WEIGHT_BOLD};}}'
            f'QPushButton:disabled{{color:{p.muted};background:{p.background};}}'
            f'QPushButton:checked:disabled{{background:{p.border};color:{p.muted};}}'
            f'QPushButton[iconOnly="true"]{{padding:0;}}'
        )

    def setCurrentIndex(self, index):
        if not 0 <= index < len(self.buttons) or index == self.index:
            return
        self.index = index
        self.buttons[index].setChecked(True)
        self.kit_refresh()
        self.currentIndexChanged.emit(index)

    def currentIndex(self):
        return self.index

    def currentData(self):
        return self.itemData(self.index)

    def itemData(self, index):
        option = self.options[index]
        return option[1] if isinstance(option, tuple) else option

    def itemText(self, index):
        option = self.options[index]
        return option[0] if isinstance(option, tuple) else option

    def findData(self, value):
        return next((i for i in range(len(self.options)) if self.itemData(i) == value), -1)

    def count(self):
        return len(self.options)


# ---------------------------------------------------------------- State

class StatusDot(QWidget):
    """Coloured dot of 8 px; colour from the state (``tokens.STATES``)."""
    def __init__(self, state='neutral', parent=None):
        super().__init__(parent)
        self.state = 'neutral'
        self.setFixedSize(tokens.DOT_SIZE + 2, tokens.DOT_SIZE + 2)
        self.set_state(state)
        styled(self, 'status-dot')

    def set_state(self, state):
        if state not in tokens.STATES:
            raise ValueError(f'Unknown state: {state}')
        self.state = state
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tokens.color(self, self.state))
            painter.drawEllipse(1, 1, tokens.DOT_SIZE, tokens.DOT_SIZE)


class ElidedLabel(QLabel):
    """Label of one line that ends with "…" if space is short; the full text as
    tooltip. For additions next to a state and in headers.

    ``tone`` (as in ``Hint``: ``'muted'``, ``'warning'``, ``'error'``, ``'info'``)
    colours the text, e.g. muted for the state on the right of the footer;
    without ``tone`` the normal font. ``set_tone()`` changes it."""

    def __init__(self, text='', parent=None, *, tone=None):
        super().__init__(text, parent)
        self.setProperty('elide', True)
        self.setMinimumWidth(0)
        self.setToolTip(text)
        self.tone = None
        if tone is not None:
            self.set_tone(tone)

    def set_tone(self, tone):
        if tone is not None and tone not in Hint.TONES:
            raise ValueError(f'Unknown tone: {tone}')
        if tone == self.tone:
            return
        self.tone = tone
        if tone is None:
            self.setStyleSheet('')
        else:
            styled(self, 'elided-label')

    def kit_style(self, p):
        if self.tone is None:
            return ''
        return f'QLabel{{color:{getattr(p, self.tone)};background:transparent;}}'

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(min(hint.width(), self.fontMetrics().horizontalAdvance('…') * 3))
        return hint

    def sizeHint(self):
        """Natural width with slack: at this width the text never ends with "…"."""
        hint = super().sizeHint()
        advance = self._metrics().horizontalAdvance(self.text())
        margins = self.contentsMargins()
        need = int(advance + self._reserve(advance) + 0.999) + 1 + margins.left() + margins.right()
        hint.setWidth(max(hint.width(), need))
        return hint

    def setText(self, text):
        if text == self.text() and text == self.toolTip():
            return
        super().setText(text)
        self.setToolTip(text)

    def _metrics(self):
        from PySide6.QtGui import QFontMetricsF
        return QFontMetricsF(self.font(), self)

    def _reserve(self, advance):
        """Slack against differences between measuring and drawing: on Windows with scaling the drawn
        text can be wider than measured, and the "…" fell out on the right."""
        return 1 + advance * 0.02

    def is_elided(self):
        advance = self._metrics().horizontalAdvance(self.text())
        return advance > self.contentsRect().width() - self._reserve(advance)

    def shown_text(self):
        """Visible text: complete or shortened with "…" at the end."""
        if not self.is_elided():
            return self.text()
        return self._elided_prefix(self.contentsRect().width()) + self.MORE

    MORE = '…'

    def _elided_prefix(self, width):
        metrics = self._metrics()
        dots = metrics.horizontalAdvance(self.MORE)
        room = max(0.0, width - dots - self._reserve(width))
        text = self.text()
        shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, room + dots)
        return shown[:-1] if shown.endswith(self.MORE) and shown != text else ''

    def paintEvent(self, event):
        if not self.is_elided():
            return super().paintEvent(event)
        # The "…" always stands right-aligned at the edge; the text before it is cut there. So it stays
        # visible even if the drawing is wider than the measurement.
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        rect = self.contentsRect()
        dots = int(self._metrics().horizontalAdvance(self.MORE) + 0.999)
        vertical = int(Qt.AlignmentFlag.AlignVCenter)
        painter.save()
        painter.setClipRect(rect.adjusted(0, 0, -dots, 0))
        painter.drawText(rect, int(Qt.AlignmentFlag.AlignLeft) | vertical, self._elided_prefix(rect.width()))
        painter.restore()
        painter.drawText(rect, int(Qt.AlignmentFlag.AlignRight) | vertical, self.MORE)
        painter.end()


class StatusLine(QWidget):
    """Coloured dot, state word bold, detail muted ("Signed in" · "as Erika")."""
    def __init__(self, state='neutral', word='', detail='', parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(tokens.SPACE_M)
        self.dot = StatusDot(state, self)
        self.word = QLabel(self)
        font(self.word, bold=True)
        self.word.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail = ElidedLabel(parent=self)
        self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.detail.setMinimumWidth(0)
        row.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.word, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.detail, 1, Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.detail_tone = None
        self.set_state(state, word, detail)
        styled(self, 'status-line')

    def kit_style(self, p):
        return f'QLabel{{background:transparent;color:{p.text};font-size:{tokens.FONT_BODY}px;}}'

    def set_state(self, state, word, detail=''):
        self.state = state
        self.dot.set_state(state)
        self.word.setText(word)
        self.detail.setText(detail)
        self.detail.setToolTip(detail)
        self.detail.setVisible(bool(detail))
        name = f'{word}, {detail}' if detail else word
        self.setAccessibleName(name)
        self.kit_refresh()

    def set_detail_tone(self, tone=None):
        """Detail in the colour of a state (``'ready'``, ``'warning'``, ``'error'`` …) instead of muted.

        The detail is plain text (``ElidedLabel``); never set the colour through HTML.
        """
        self.detail_tone = tone
        self.kit_refresh()

    def kit_refresh(self):
        color = tokens.color(self, self.detail_tone).name() if self.detail_tone else tokens.palette(self).muted
        self.detail.setStyleSheet(f'color:{color};')

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(hint.width(), max(hint.height(), tokens.HEIGHT_CONTROL))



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
        self.adjustSize()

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
        self.adjustSize()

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

class Chip(QWidget):
    """Pill of 20 px, optionally with a remove icon (not a text character)."""
    clicked = Signal()
    removed = Signal()

    TONES = ('default', 'warning')

    def __init__(self, text, parent=None, *, removable=True, selected=False, tone='default'):
        super().__init__(parent)
        if tone not in self.TONES:
            raise ValueError(f'tone must be one of {self.TONES}')
        self.selected = selected
        self.tone = tone
        row = QHBoxLayout(self)
        row.setContentsMargins(tokens.SPACE_M, 0, tokens.SPACE_XS if removable else tokens.SPACE_M, 0)
        row.setSpacing(tokens.SPACE_XS)
        self.label = QLabel(text, self)
        font(self.label, tokens.FONT_SMALL)
        row.addWidget(self.label)
        self.remove_button = None
        if removable:
            self.remove_button = IconButton('close', KitTexts.tr('Remove %1').replace('%1', text), self,
                                            size=tokens.HEIGHT_CHIP - 4)
            self.remove_button.setIconSize(QSize(12, 12))
            self.remove_button.clicked.connect(self.removed)
            row.addWidget(self.remove_button)
        self.setFixedHeight(tokens.HEIGHT_CHIP)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAccessibleName(text)
        styled(self, 'chip')

    def text(self):
        return self.label.text()

    def set_selected(self, selected):
        self.selected = bool(selected)
        styled(self, 'chip')

    def set_tone(self, tone):
        if tone not in self.TONES:
            raise ValueError(f'tone must be one of {self.TONES}')
        self.tone = tone
        styled(self, 'chip')

    def kit_style(self, p):
        if self.selected:
            fill, edge, text = p.accent, p.accent, p.on_accent
        elif self.tone == 'warning':
            fill, edge, text = p.banner_warning, p.warning, p.warning
        else:
            fill, edge, text = p.chip, p.chip_border, p.chip_text
        return (f'Chip{{background:{fill};border:1px solid {edge};border-radius:{tokens.CHIP_RADIUS}px;}}'
                f'QLabel{{color:{text};background:transparent;}}'
                f'QToolButton{{border:0;background:transparent;border-radius:{tokens.RADIUS}px;}}'
                f'QToolButton:hover{{background:{p.chip_border};}}')

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


# ---------------------------------------------------------------- Paths

def wrap_path(value, metrics, width):
    """Lines wrapped after ``\\ / _``, space and hyphen; pieces that are too long are split hard."""
    pieces, current = [], ''
    for ch in str(value):
        current += ch
        if ch in '\\/_ -':
            pieces.append(current)
            current = ''
    if current:
        pieces.append(current)
    lines, line = [], ''
    width = max(1, width)
    for piece in pieces:
        if metrics.horizontalAdvance(line + piece) <= width:
            line += piece
            continue
        if line:
            lines.append(line)
            line = ''
        while metrics.horizontalAdvance(piece) > width and len(piece) > 1:
            cut = len(piece)
            while cut > 1 and metrics.horizontalAdvance(piece[:cut]) > width:
                cut -= 1
            lines.append(piece[:cut])
            piece = piece[cut:]
        line = piece
    if line or not lines:
        lines.append(line)
    return lines


def middle_path(value, metrics, width):
    """Drive/first folder and filename stay, the middle is shortened."""
    value = str(value)
    if metrics.horizontalAdvance(value) <= width:
        return value
    separator = '\\' if '\\' in value else '/'
    parts = value.split(separator)
    if len(parts) >= 4:
        candidate = separator.join([*parts[:2], '…', *parts[-2:]])
        if metrics.horizontalAdvance(candidate) <= width:
            return candidate
        value = candidate
    return metrics.elidedText(value, Qt.TextElideMode.ElideMiddle, max(0, width))


class PathLabel(QLabel):
    """Path, shortened in the middle with a tooltip (``wrap=False``) or wrapped completely at ``\\ / _``.

    The text can be selected; copying always gives the unchanged path.
    """
    def __init__(self, path='', parent=None, *, wrap=False):
        super().__init__(parent)
        self.wrap = wrap
        self.full_path = ''
        self.setWordWrap(False)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.setMinimumWidth(40)
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(wrap)
        self.setSizePolicy(policy)
        styled(self, 'path')
        self.set_path(path)

    def kit_style(self, p):
        return f'QLabel{{color:{p.text};background:transparent;}}'

    def set_path(self, path):
        self.full_path = str(path)
        self.setToolTip(self.full_path)
        self.setAccessibleName(self.full_path)
        self._layout_text()

    setText = set_path

    def path(self):
        return self.full_path

    def displayed_text(self):
        return super().text()

    def _available(self, width=None):
        margins = self.contentsMargins()
        width = self.width() if width is None else width
        return max(40, width - margins.left() - margins.right())

    def _layout_text(self):
        if self.wrap:
            QLabel.setText(self, '\n'.join(wrap_path(self.full_path, self.fontMetrics(), self._available())))
        else:
            QLabel.setText(self, middle_path(self.full_path, self.fontMetrics(), self._available()))

    def hasHeightForWidth(self):
        return self.wrap

    def heightForWidth(self, width):
        if not self.wrap:
            return super().heightForWidth(width)
        lines = len(wrap_path(self.full_path, self.fontMetrics(), self._available(width)))
        margins = self.contentsMargins()
        return lines * self.fontMetrics().lineSpacing() + margins.top() + margins.bottom()

    def sizeHint(self):
        hint = super().sizeHint()
        if self.wrap:
            hint.setHeight(self.heightForWidth(max(self.width(), 200)))
        return hint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_text()
        if self.wrap:
            # Layouts sometimes ask heightForWidth with the width of the cell instead of
            # the limited width of the widget; the actual width decides.
            needed = self.heightForWidth(self.width())
            if self.minimumHeight() != needed:
                self.setMinimumHeight(needed)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._layout_text()

    def copy_selection(self):
        text = self.selectedText().replace('\n', '').replace(' ', '') if self.hasSelectedText() else ''
        if not text or (not self.wrap and '…' in text):
            text = self.full_path
        QGuiApplication.clipboard().setText(text)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selection()
            event.accept()
            return
        super().keyPressEvent(event)

    def _menu(self, position):
        menu = QMenu(self)
        menu.addAction(KitTexts.tr('Copy path'), lambda: QGuiApplication.clipboard().setText(self.full_path))
        if self.hasSelectedText():
            menu.addAction(KitTexts.tr('Copy selection'), self.copy_selection)
        menu.exec(self.mapToGlobal(position))


class ExampleBox(QWidget):
    """Shaded example line, e.g. "Example: invoice.pdf → invoice_OCR.pdf"."""
    def __init__(self, text='', parent=None, *, prefix=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(tokens.SPACE_M, 0, tokens.SPACE_M, 0)
        row.setSpacing(tokens.SPACE_S)
        self.prefix = QLabel(KitTexts.tr('Example:') if prefix is None else prefix, self)
        self.value = PathLabel('', self)
        font(self.value, bold=True)
        row.addWidget(self.prefix)
        row.addWidget(self.value, 1)
        self.setFixedHeight(tokens.HEIGHT_ROW)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        styled(self, 'example')
        self.set_text(text)

    def set_text(self, text):
        self.value.set_path(text)
        name = f'{self.prefix.text()} {text}'
        self.setAccessibleName(name)

    def text(self):
        return self.value.path()

    def kit_style(self, p):
        return (f'ExampleBox{{background:{p.example};border:1px solid {p.border};border-radius:{tokens.RADIUS}px;}}'
                f'QLabel{{background:transparent;color:{p.text};}}')

    def kit_refresh(self):
        self.prefix.setStyleSheet(f'color:{tokens.palette(self).muted};')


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


class InfoMark(QWidget):
    """Information icon of 14 px, muted, shows its tooltip while hovering. For
    labels whose explanation does not fit on one line."""
    SIZE = 14

    def __init__(self, tooltip, parent=None):
        super().__init__(parent)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setFixedSize(self.SIZE, self.SIZE)
        styled(self, 'info-mark')

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.drawPixmap(0, 0, icons.pixmap('info', tokens.palette(self).muted, size=self.SIZE))

    def kit_refresh(self):
        self.update()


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


class Swatch(QWidget):
    """Colour field for colours from data (e.g. Synology labels).

    Invalid colours show ``label_fallback``. No stylesheet needed.
    """
    def __init__(self, color='', parent=None, *, size=12):
        super().__init__(parent)
        self.value = color
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_color(self, color):
        self.value = color
        self.update()

    def color(self):
        from PySide6.QtGui import QColor
        value = QColor(str(self.value or ''))
        return value if value.isValid() else tokens.color(self, 'label_fallback')

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.color())
            painter.drawRoundedRect(self.rect(), tokens.RADIUS, tokens.RADIUS)


class ToolGroup(QFrame):
    """Connected group of mixed controls in one frame, 28 px.

    For toolbars: ``IconButton``, ``NumberField``, ``DecimalField``,
    ``TextField`` and texts share a frame; lines stand between the parts. A
    ``str`` is a muted label without a line before it (``1 of 2``); a ``QLabel``
    is a counter with a line, centred, at least 44 px (``2 / 6``). Example::

        ToolGroup([IconButton('chevron-left', 'Previous page'), page_field,
                   'of 2', IconButton('chevron-right', 'Next page')])
    """
    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.row = QHBoxLayout(self)
        # The 1 px frame of the stylesheet already indents the content.
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(0)
        self.items = []
        for item in items:
            self.add(item)
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        styled(self, 'tool-group')

    def add(self, item):
        label = isinstance(item, str)
        if label:
            item = QLabel(item, self)
            item.setProperty('toolLabel', True)
            item.setContentsMargins(0, 0, tokens.SPACE_S, 0)
        elif isinstance(item, QLabel):
            item.setProperty('toolCounter', True)
            item.setAlignment(Qt.AlignmentFlag.AlignCenter)
            item.setMinimumWidth(44)
            item.setContentsMargins(tokens.SPACE_S, 0, tokens.SPACE_S, 0)
        if self.items and not label:
            line = QFrame(self)
            line.setProperty('toolDivider', True)
            line.setFixedWidth(1)
            self.row.addWidget(line)
        item.setProperty('kitGrouped', True)
        if not label:
            item.setFixedHeight(tokens.HEIGHT_CONTROL - 2)
            if isinstance(item, QAbstractSpinBox):
                item.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if isinstance(item, QToolButton):
                item.setFixedWidth(tokens.HEIGHT_CONTROL - 2)
        self.row.addWidget(item)
        self.items.append(item)
        from .style import refresh
        refresh(item)
        return item

    def kit_style(self, p):
        return (f'QFrame[kit="tool-group"]{{border:1px solid {p.border};border-radius:{tokens.RADIUS}px;background:{p.card};}}'
                f'QFrame[toolDivider="true"]{{background:{p.border};border:0;}}'
                f'QLabel[toolLabel="true"]{{color:{p.muted};background:transparent;font-size:{tokens.FONT_BODY}px;}}'
                f'QLabel[toolCounter="true"]{{color:{p.text};background:transparent;font-size:{tokens.FONT_BODY}px;}}')


class MenuButton(QPushButton):
    """Secondary button with a menu: text and an arrow drawn by the kit.

    The arrow never belongs into the text. ``primary=True`` for a primary button
    with a menu.
    """
    def __init__(self, text='', menu=None, parent=None, *, primary=False):
        if any(ch in text for ch in ('\u25be', '\u25bc')):
            raise ValueError('Do not put an arrow in the text; MenuButton draws it')
        super().__init__(text, parent)
        self.primary = primary
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setAutoDefault(False)
        self.setAccessibleName(text)
        if menu is not None:
            self.setMenu(menu)
        styled(self, 'menu-button')

    def setText(self, text):
        if any(ch in text for ch in ('\u25be', '\u25bc')):
            raise ValueError('Do not put an arrow in the text; MenuButton draws it')
        super().setText(text)
        self.setAccessibleName(text)
        self.updateGeometry()

    def sizeHint(self):
        self.ensurePolished()
        # +SPACE_S slack: font of the stylesheet and anti-aliasing, otherwise the text ends with "…".
        width = (tokens.SPACE_L + self.fontMetrics().horizontalAdvance(self.text())
                 + 2 * tokens.SPACE_S + tokens.ICON_SIZE + tokens.SPACE_M)
        return QSize(width, tokens.HEIGHT_CONTROL)

    def minimumSizeHint(self):
        return self.sizeHint()

    def kit_style(self, p):
        return control_sheet('QPushButton', p, primary=self.primary) + 'QPushButton::menu-indicator{image:none;width:0;}'

    def paintEvent(self, event):
        from PySide6.QtWidgets import QStyleOptionButton, QStyle
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ''
        option.icon = QIcon()
        option.features &= ~QStyleOptionButton.ButtonFeature.HasMenu
        with QPainter(self) as painter:
            self.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, self)
            p = tokens.palette(self)
            role = 'on_accent' if self.primary else ('text' if self.isEnabled() else 'muted')
            painter.setPen(p.color(role))
            right = tokens.ICON_SIZE + tokens.SPACE_M + tokens.SPACE_S
            x = tokens.SPACE_L
            painter.drawText(x, 0, self.width() - x - right, self.height(),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                             self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width() - x - right))
            image = icons.pixmap('chevron-down', p.on_accent if self.primary else p.muted)
            painter.drawPixmap(self.width() - tokens.ICON_SIZE - tokens.SPACE_M, (self.height() - tokens.ICON_SIZE) // 2, image)


class SplitButton(QFrame):
    """Split button: icon and text run the default action, the arrow opens a
    menu with all ways.

    Signal ``triggered`` on a click on the main part. ``set_main_enabled(False,
    reason)`` disables only the main part; the arrow stays usable as long as the
    menu holds other ways. ``set_compact(True)`` shows only the icon, the text
    stays tooltip and text for screen readers. The caller provides the menu (the
    same source as the context menu)::

        open_button = SplitButton('open-external', 'Open', menu)
        open_button.triggered.connect(open_default)

    ``primary=True``: main action of the pane in the accent colour (e.g. "Check
    PDFs" with "Check thoroughly" in the menu).
    """
    triggered = Signal()

    def __init__(self, icon, text, menu=None, parent=None, *, primary=False):
        if not text:
            raise ValueError('SplitButton needs a text')
        super().__init__(parent)
        self.primary = bool(primary)
        self.icon_name = icon
        self._text = text
        self._compact = False
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.main = QToolButton(self)
        self.main.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.main.setIconSize(QSize(tokens.ICON_SIZE, tokens.ICON_SIZE))
        self.main.setFixedHeight(tokens.HEIGHT_CONTROL - 2)
        self.main.setProperty('splitPart', 'main')
        self.main.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.main.clicked.connect(self.triggered)
        self.line = QFrame(self)
        self.line.setProperty('toolDivider', True)
        self.line.setFixedWidth(1)
        self.arrow = QToolButton(self)
        self.arrow.setFixedSize(tokens.HEIGHT_CONTROL - 2, tokens.HEIGHT_CONTROL - 2)
        self.arrow.setIconSize(QSize(tokens.ICON_SIZE, tokens.ICON_SIZE))
        self.arrow.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.arrow.setProperty('splitPart', 'arrow')
        self.arrow.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        row.addWidget(self.main)
        row.addWidget(self.line)
        row.addWidget(self.arrow)
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._reason = ''
        if menu is not None:
            self.setMenu(menu)
        self.set_text(text)
        styled(self, 'split-button')

    # -- Interface
    def text(self):
        return self._text

    def set_text(self, text):
        if not text:
            raise ValueError('SplitButton needs a text')
        self._text = text
        self.main.setText('' if self._compact else text)
        self.main.setAccessibleName(text)
        more = KitTexts.tr('More options: %1').replace('%1', text)
        self.arrow.setAccessibleName(more)
        self.arrow.setToolTip(more)
        self._tooltip()
        self.updateGeometry()

    def set_icon(self, name):
        self.icon_name = name
        self.kit_refresh()

    def setMenu(self, menu):
        self.arrow.setMenu(menu)

    def menu(self):
        return self.arrow.menu()

    def set_compact(self, compact):
        self._compact = bool(compact)
        self.main.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly if compact
                                     else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        if compact:
            self.main.setFixedWidth(tokens.HEIGHT_CONTROL - 2)
        else:
            self.main.setMinimumWidth(0)
            self.main.setMaximumWidth(16777215)
        self.set_text(self._text)

    def is_compact(self):
        return self._compact

    def set_main_enabled(self, enabled, reason=''):
        self.main.setEnabled(bool(enabled))
        self._reason = '' if enabled else reason
        self._tooltip()
        self.kit_refresh()

    def _tooltip(self):
        tip = self._text if not self._reason else f'{self._text}: {self._reason}'
        self.main.setToolTip(tip if (self._compact or self._reason) else '')

    # -- Style
    def kit_style(self, p):
        if self.primary:
            return (f'QFrame[kit="split-button"]{{border:1px solid {p.accent};border-radius:{tokens.RADIUS}px;background:{p.accent};}}'
                    f'QFrame[toolDivider="true"]{{background:{p.on_accent};border:0;}}'
                    f'QToolButton{{border:1px solid transparent;border-radius:0;background:transparent;color:{p.on_accent};'
                    f'font-size:{tokens.FONT_BODY}px;font-weight:{tokens.WEIGHT_BOLD};}}'
                    f'QToolButton[splitPart="main"]{{padding:0 {tokens.SPACE_M}px 0 {tokens.SPACE_S}px;}}'
                    f'QToolButton[splitPart="arrow"]{{padding:0;}}'
                    f'QToolButton:hover{{background:{p.accent_line};}}'
                    f'QToolButton:pressed{{background:{p.accent_line};}}'
                    f'QToolButton:focus{{border-color:{p.on_accent};}}'
                    f'QToolButton:disabled{{color:{p.border};font-weight:normal;}}'
                    f'QToolButton::menu-indicator{{image:none;width:0;}}')
        return (f'QFrame[kit="split-button"]{{border:1px solid {p.border};border-radius:{tokens.RADIUS}px;background:{p.card};}}'
                f'QFrame[toolDivider="true"]{{background:{p.border};border:0;}}'
                f'QToolButton{{border:1px solid transparent;border-radius:0;background:transparent;color:{p.text};'
                f'font-size:{tokens.FONT_BODY}px;}}'
                f'QToolButton[splitPart="main"]{{padding:0 {tokens.SPACE_M}px 0 {tokens.SPACE_S}px;}}'
                f'QToolButton[splitPart="arrow"]{{padding:0;}}'
                f'QToolButton:hover{{background:{p.background};}}'
                f'QToolButton:pressed{{background:{p.selection};}}'
                f'QToolButton:focus{{border-color:{p.accent_line};}}'
                f'QToolButton:disabled{{color:{p.muted};}}'
                f'QToolButton::menu-indicator{{image:none;width:0;}}')

    def kit_refresh(self):
        p = tokens.palette(self)
        on = p.on_accent if self.primary else p.text
        self.main.setIcon(QIcon(icons.pixmap(self.icon_name, on if self.main.isEnabled() else p.muted)))
        self.arrow.setIcon(QIcon(icons.pixmap('chevron-down', on if self.arrow.isEnabled() else p.muted)))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.EnabledChange, QEvent.Type.PaletteChange):
            self.kit_refresh()

    def showEvent(self, event):
        self.kit_refresh()
        super().showEvent(event)


class StatusButton(QPushButton):
    """Button with state dot, word and arrow for a menu (dot, "Connected", arrow).

    ``set_status(state, text)`` changes the colour of the dot (``tokens.STATES``)
    and the word; ``setMenu`` as in ``QPushButton``. Secondary button, 28 px.
    """
    def __init__(self, state='neutral', text='', parent=None):
        super().__init__(text, parent)
        self.state = 'neutral'
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        styled(self, 'status-button')
        self.set_status(state, text)

    def set_status(self, state, text=None):
        if state not in tokens.STATES:
            raise ValueError(f'Unknown state: {state}')
        self.state = state
        if text is not None:
            self.setText(text)
            self.setAccessibleName(text)
        self.update()
        self.updateGeometry()

    def sizeHint(self):
        width = (tokens.SPACE_L + tokens.DOT_SIZE + tokens.SPACE_S + self.fontMetrics().horizontalAdvance(self.text())
                 + tokens.SPACE_S + tokens.ICON_SIZE + tokens.SPACE_M + 4)
        return QSize(width, tokens.HEIGHT_CONTROL)

    def minimumSizeHint(self):
        return self.sizeHint()

    def kit_style(self, p):
        return control_sheet('QPushButton', p) + 'QPushButton::menu-indicator{image:none;width:0;}'

    def paintEvent(self, event):
        from PySide6.QtWidgets import QStyleOptionButton, QStyle
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ''
        option.icon = QIcon()
        option.features &= ~QStyleOptionButton.ButtonFeature.HasMenu
        with QPainter(self) as painter:
            self.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            p = tokens.palette(self)
            x = tokens.SPACE_L
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tokens.color(self, self.state))
            painter.drawEllipse(x, (self.height() - tokens.DOT_SIZE) // 2, tokens.DOT_SIZE, tokens.DOT_SIZE)
            x += tokens.DOT_SIZE + tokens.SPACE_S
            painter.setPen(p.color('text' if self.isEnabled() else 'muted'))
            right = tokens.ICON_SIZE + tokens.SPACE_M + tokens.SPACE_S
            painter.drawText(x, 0, self.width() - x - right, self.height(),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                             self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width() - x - right))
            image = icons.pixmap('chevron-down', p.muted)
            painter.drawPixmap(self.width() - tokens.ICON_SIZE - tokens.SPACE_M, (self.height() - tokens.ICON_SIZE) // 2, image)


class AccountTag(QFrame):
    """Fixed, clearly visible account display without a choice (dialogs): dot in
    the account colour, "name · NAS", tinted area, as high as controls.

    ``set_account(name, color, nas='')``. For a choice use ``Choice`` with
    ``icons.account_dot``, in the status bar ``AccountButton``.
    """
    def __init__(self, name='', color='blau', nas='', parent=None):
        super().__init__(parent)
        self.account, self.name, self.nas = 'grau', '', ''
        row = QHBoxLayout(self)
        row.setContentsMargins(tokens.SPACE_M, 0, tokens.SPACE_M, 0)
        row.setSpacing(tokens.SPACE_S)
        self.dot = QLabel(self)
        self.label = QLabel(self)
        row.addWidget(self.dot)
        row.addWidget(self.label)
        self.setFixedHeight(tokens.HEIGHT_CONTROL + 2)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        styled(self, 'account-tag')
        self.set_account(name, color, nas)

    def text(self):
        return self.label.text()

    def set_account(self, name, color, nas=''):
        self.account = color if color in tokens.ACCOUNT_COLOR_KEYS else 'grau'
        self.name, self.nas = name, nas
        self.label.setText(name + (f' · {nas}' if nas else ''))
        self.setAccessibleName(KitTexts.tr('Account %1 on %2').replace('%1', name).replace('%2', nas) if nas
                               else KitTexts.tr('Account %1').replace('%1', name))
        self.kit_refresh()

    def kit_style(self, p):
        return (f'AccountTag{{background:{p.selection};border:1px solid {p.border};border-radius:4px;}}'
                f'QLabel{{background:transparent;color:{p.text};font-weight:{tokens.WEIGHT_BOLD};}}')

    def kit_refresh(self):
        self.dot.setPixmap(icons.account_dot(self.account, self).pixmap(tokens.DOT_SIZE + 4, tokens.DOT_SIZE + 4))


class AccountButton(StatusButton):
    """Account display for status bar and header: dot in the account colour, name, arrow.

    ``set_account(name, color)`` with a key from ``tokens.ACCOUNT_COLORS``;
    ``set_status(state)`` shows a second, small state dot behind the name as long
    as the state is not ``ready`` (signed out, error). Menu as in
    ``StatusButton`` through ``setMenu`` (change account, sign in).
    """
    def __init__(self, name='', color='blau', state='ready', parent=None):
        self.account = color
        super().__init__(state, name, parent)
        self.set_account(name, color)

    def set_account(self, name, color):
        self.account = color if color in tokens.ACCOUNT_COLOR_KEYS else 'grau'
        self.setText(name)
        self.setAccessibleName(KitTexts.tr('Account %1').replace('%1', name))
        self.update()
        self.updateGeometry()

    def set_status(self, state, text=None):
        # The text is the account name; ``text`` is not taken over here.
        if state not in tokens.STATES:
            raise ValueError(f'Unknown state: {state}')
        self.state = state
        self.update()
        self.updateGeometry()

    def _extra(self):
        return 0 if self.state == 'ready' else tokens.SPACE_S + tokens.DOT_SIZE

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(hint.width() + self._extra(), hint.height())

    def paintEvent(self, event):
        from PySide6.QtWidgets import QStyleOptionButton, QStyle
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ''
        option.icon = QIcon()
        option.features &= ~QStyleOptionButton.ButtonFeature.HasMenu
        with QPainter(self) as painter:
            self.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            p = tokens.palette(self)
            x = tokens.SPACE_L
            middle = (self.height() - tokens.DOT_SIZE) // 2
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tokens.account_color(self, self.account))
            painter.drawEllipse(x, middle, tokens.DOT_SIZE, tokens.DOT_SIZE)
            x += tokens.DOT_SIZE + tokens.SPACE_S
            right = tokens.ICON_SIZE + tokens.SPACE_M + tokens.SPACE_S + self._extra()
            text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width() - x - right)
            painter.setPen(p.color('text' if self.isEnabled() else 'muted'))
            painter.drawText(x, 0, self.width() - x - right, self.height(),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
            if self._extra():
                dot = x + self.fontMetrics().horizontalAdvance(text) + tokens.SPACE_S
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(tokens.color(self, self.state))
                painter.drawEllipse(dot, middle, tokens.DOT_SIZE, tokens.DOT_SIZE)
            image = icons.pixmap('chevron-down', p.muted)
            painter.drawPixmap(self.width() - tokens.ICON_SIZE - tokens.SPACE_M, (self.height() - tokens.ICON_SIZE) // 2, image)


class ColorChoice(QWidget):
    """Choice of an account colour: round fields next to each other, one chosen.

    Values are keys from ``tokens.ACCOUNT_COLORS`` (``value()``,
    ``set_value(key)``, signal ``changed(str)``). Arrow keys move, space chooses;
    tooltip and name of each field tell the colour. ``taken`` shows colours of
    other accounts muted, but they can still be chosen.
    """
    changed = Signal(str)
    SIZE = 22

    def __init__(self, value='blau', parent=None, *, taken=()):
        super().__init__(parent)
        self.keys = tokens.ACCOUNT_COLOR_KEYS
        self._value = value if value in self.keys else self.keys[0]
        self._focus = self.keys.index(self._value)
        self.taken = set(taken)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(KitTexts.tr('Account color'))
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    def value(self):
        return self._value

    def set_value(self, key):
        if key not in self.keys or key == self._value:
            return
        self._value = key
        self._focus = self.keys.index(key)
        self.setAccessibleDescription(tokens.account_color_name(key))
        self.update()
        self.changed.emit(key)

    def set_taken(self, keys):
        self.taken = set(keys)
        self.update()

    def _step(self):
        return self.SIZE + tokens.SPACE_S

    def sizeHint(self):
        return QSize(len(self.keys) * self._step() - tokens.SPACE_S + 4, tokens.HEIGHT_CONTROL)

    def minimumSizeHint(self):
        return self.sizeHint()

    def _rect(self, index):
        from PySide6.QtCore import QRect
        return QRect(2 + index * self._step(), (self.height() - self.SIZE) // 2, self.SIZE, self.SIZE)

    def _index_at(self, pos):
        for index in range(len(self.keys)):
            if self._rect(index).contains(pos):
                return index
        return None

    def mousePressEvent(self, event):
        index = self._index_at(event.position().toPoint())
        if index is not None:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.set_value(self.keys[index])

    def mouseMoveEvent(self, event):
        index = self._index_at(event.position().toPoint())
        self.setToolTip(tokens.account_color_name(self.keys[index]) if index is not None else '')

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Up):
            self._focus = (self._focus - 1) % len(self.keys)
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Down):
            self._focus = (self._focus + 1) % len(self.keys)
        elif key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.set_value(self.keys[self._focus])
            return
        else:
            super().keyPressEvent(event)
            return
        self.setAccessibleDescription(tokens.account_color_name(self.keys[self._focus]))
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            p = tokens.palette(self)
            from PySide6.QtGui import QPen
            for index, key in enumerate(self.keys):
                rect = self._rect(index)
                color = tokens.account_color(self, key)
                if key in self.taken and key != self._value:
                    color.setAlpha(110)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawEllipse(rect.adjusted(3, 3, -3, -3))
                if key == self._value:
                    painter.setPen(QPen(p.color('text'), 2))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(rect.adjusted(1, 1, -1, -1))
                if self.hasFocus() and index == self._focus:
                    painter.setPen(QPen(p.color('accent_line'), 1, Qt.PenStyle.DashLine))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRoundedRect(rect.adjusted(-1, -1, 1, 1), tokens.RADIUS, tokens.RADIUS)


class Rating(QWidget):
    """Rating in stars (Synology Photos ``rating`` 0 to 5), to show or to choose.

    ``Rating(value, editable=False)``; ``value()``, ``set_value(n)``, signal
    ``changed(int)``. Filled stars in ``warning``, empty ones as outline in
    ``muted``; drawn, not text characters. When editable: a click sets, a click
    on the chosen star sets 0, the mouse shows a preview, arrow keys and digits 0
    to 5 work. Name for assistive tools: "Rating: n of 5".
    """
    changed = Signal(int)
    STAR = 14
    GAP = 2

    def __init__(self, value=0, parent=None, *, editable=False, maximum=5):
        super().__init__(parent)
        self.maximum = int(maximum)
        self._value = max(0, min(self.maximum, int(value or 0)))
        self._hover = None
        self.editable = bool(editable)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if self.editable else Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(self.editable)
        self.setFixedHeight(tokens.HEIGHT_CONTROL if self.editable else tokens.HEIGHT_CHIP)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._describe()

    def value(self):
        return self._value

    def set_value(self, value):
        value = max(0, min(self.maximum, int(value or 0)))
        if value == self._value:
            return
        self._value = value
        self._describe()
        self.update()
        self.changed.emit(value)

    def _describe(self):
        value, maximum = str(self._value), str(self.maximum)
        self.setAccessibleName(KitTexts.tr('Rating: %1 of %2').replace('%1', value).replace('%2', maximum))
        self.setToolTip(KitTexts.tr('%1 of %2 stars').replace('%1', value).replace('%2', maximum) if self._value
                        else KitTexts.tr('No rating'))

    def sizeHint(self):
        return QSize(self.maximum * (self.STAR + self.GAP) - self.GAP + 4, self.height() or tokens.HEIGHT_CHIP)

    def minimumSizeHint(self):
        return self.sizeHint()

    def _star_at(self, x):
        index = int((x - 2) // (self.STAR + self.GAP))
        return index + 1 if 0 <= index < self.maximum else None

    def mouseMoveEvent(self, event):
        if self.editable:
            self._hover = self._star_at(event.position().x())
            self.update()

    def leaveEvent(self, event):
        self._hover = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if not self.editable or event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        star = self._star_at(event.position().x())
        if star is not None:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.set_value(0 if star == self._value else star)

    def keyPressEvent(self, event):
        if not self.editable:
            return super().keyPressEvent(event)
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Down):
            self.set_value(self._value - 1)
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Up):
            self.set_value(self._value + 1)
        elif Qt.Key.Key_0 <= key <= Qt.Key.Key_9 and key - Qt.Key.Key_0 <= self.maximum:
            self.set_value(key - Qt.Key.Key_0)
        else:
            super().keyPressEvent(event)

    @staticmethod
    def star_path(rect):
        """Star with five points in a rectangle (also for delegates)."""
        import math
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPainterPath
        cx, cy = rect.center().x(), rect.center().y() + rect.height() * 0.05
        outer = rect.width() / 2
        inner = outer * 0.45
        path = QPainterPath()
        for i in range(10):
            radius = outer if i % 2 == 0 else inner
            angle = -math.pi / 2 + i * math.pi / 5
            point = QPointF(cx + radius * math.cos(angle), cy + radius * math.sin(angle))
            if i == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        path.closeSubpath()
        return path

    def paintEvent(self, event):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPen
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            p = tokens.palette(self)
            shown = self._hover if self._hover is not None else self._value
            top = (self.height() - self.STAR) / 2
            for index in range(self.maximum):
                rect = QRectF(2 + index * (self.STAR + self.GAP), top, self.STAR, self.STAR)
                if index < shown:
                    painter.setPen(QPen(p.color('warning'), 1))
                    painter.setBrush(p.color('warning'))
                else:
                    painter.setPen(QPen(p.color('muted'), 1))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(self.star_path(rect))
            if self.hasFocus():
                painter.setPen(QPen(p.color('accent_line'), 1, Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), tokens.RADIUS, tokens.RADIUS)


# ---------------------------------------------------------------- Search field and line of words

WORD_PATTERN = r'"[^"]*"|[^\s()]+'
WORD_SEPARATORS = ' \t,;()'


def _wavy(painter, left, right, base, color):
    """Wavy line as in spell checking (amplitude 1.5 px, period 4 px)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPainterPath, QPen
    if right - left < 2:
        return
    path = QPainterPath(QPointF(left, base))
    x, up = left, True
    while x < right:
        x2 = min(x + 2, right)
        path.lineTo(QPointF(x2, base - 1.5 if up else base + 0.5))
        x, up = x2, not up
    pen = QPen(color)
    pen.setWidthF(1.2)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(pen)
    painter.drawPath(path)
    painter.restore()


class SearchField(TextField):
    """Search field with marks per word.

    ``set_marks([(start, end), …])`` underlines words with a wavy line in the
    warning colour (a typing error that needs a choice). A mark holds only as
    long as the text at its place is unchanged; after that it is no longer drawn.

    ``word_finished(start, end, text)`` comes as soon as a word is finished:
    after a separator (space, comma, bracket …) for the word before it, and for
    the word at the cursor after ``PAUSE_MS`` without input. Only once per word
    and text until the word changes or the text at its place is replaced (also
    through ``setText``/``clear``); ``reset_words()`` forgets all reported words.
    ``word_at(position)`` returns ``(start, end)`` of the word at a position
    (phrases in quotation marks as one word).

    ``word_menu_provider(start, end)`` (optional) returns a menu for a right
    click on a word, e.g. ``CheckMenu``; the field adds the usual edit entries
    below it. Without a menu only the edit menu appears.
    ``extend_context_menu(menu)`` lets subclasses add their own entries to the
    edit menu.

    More kinds of marks, independent of ``set_marks``:
    ``set_highlights(kind, ranges)`` with ``kind`` from ``HIGHLIGHT_KINDS``:
    ``error`` (wavy line in the error colour: faulty part of an expression),
    ``pair`` (characters shaded: pair of brackets or quotation marks at the
    cursor), ``operator`` (shaded in the main colour and underlined: old
    spelling of an operator), ``placeholder`` (muted shading, dashed frame:
    placeholder such as ``Word1``). An empty list clears the kind. As with
    ``set_marks`` every mark holds only while the text at its place is unchanged.
    ``highlights(kind)`` returns the valid ranges, ``highlight_at(point)`` the
    kinds at a point. Ranges count characters of the Python text (as
    ``set_marks``), not UTF-16 units.
    Kind ``function``: name of a function such as ``OR`` bold in the colour
    ``warning``. Qt itself sets the text bold; cursor, selection and click match
    the wider font.

    Floating box at the cursor: lies above the content below the field and
    changes no layout. ``set_hint(html, anchor=None)`` shows a hint (rich text,
    e.g. ``OR(word1; <b>[word2]</b>; …)``) at the text position ``anchor``
    (default: cursor); an empty text hides it. ``set_completions(names, start,
    end, suffix='')`` shows a list for the started word ``start:end``; ↑ ↓ choose,
    enter, tab or a click put ``name + suffix`` in the place of the word (as an
    edit, Ctrl+Z works) and send ``completion_chosen(name)``; an empty list hides
    it. The list holds only while the word at its place is the same. Esc closes
    the box until the text changes. It appears only while the field has the focus
    (``popup_needs_focus = False`` shows it without, e.g. in the gallery) and
    comes back with the focus.
    ``refresh_popup()`` finds the position again when an ancestor moves (e.g.
    scrolling) and the field itself gets no event. ``popup_state()`` returns
    visibility, hint as plain text, list, chosen entry and position in the window
    for the test run.

    Inserted placeholders: ``mark_inserted(start, end)`` remembers an inserted
    placeholder (e.g. "Term"); it moves with changes before and after it and is
    dropped as soon as somebody types in it or directly next to it.
    ``inserted_spans()``, ``clear_inserted()``, signal ``inserted_changed``. The
    app sets the look (``placeholder``, ``error``).
    """
    HIGHLIGHT_KINDS = ('error', 'pair', 'operator', 'placeholder', 'function')
    POPUP_ROWS = 8
    popup_needs_focus = True
    completion_chosen = Signal(str)
    inserted_changed = Signal()
    word_finished = Signal(int, int, str)
    word_replaced = Signal(int, int, str, str)
    replacement_reverted = Signal(int, int, str)
    PAUSE_MS = 600

    @staticmethod
    def changed_tip(typed):
        #: %1 is the word as the user typed it before the automatic correction.
        return KitTexts.tr('typed: “%1” · Ctrl+Z or click: undo').replace('%1', typed)

    def __init__(self, text='', parent=None, *, placeholder='', width=None):
        from PySide6.QtCore import QTimer
        super().__init__(text, parent, placeholder=placeholder, width=width)
        self._marks = ()
        self._highlights = {}
        self._changed = ()
        self._last_replace = None
        self._replacing = False
        self._finished = {}
        self.word_menu_provider = None
        self._formats = None
        self._inserted, self._inserted_text = (), ''
        self._popup = None
        self._hint, self._hint_anchor = '', None
        self._completions, self._completion_span, self._completion_suffix = (), None, ''
        self._completion_index = 0
        self._popup_dismissed = False
        self._popup_suspended = False
        self._watched = ()
        self._pause = QTimer(self)
        self._pause.setSingleShot(True)
        self._pause.setInterval(self.PAUSE_MS)
        self._pause.timeout.connect(self._pause_over)
        self.textEdited.connect(self._edited)
        self.textChanged.connect(self._prune)
        self.setProperty('kit', 'search-field')

    # Words ---------------------------------------------------------------
    def words(self):
        import re
        return [(m.start(), m.end()) for m in re.finditer(WORD_PATTERN, self.text())]

    def word_at(self, position):
        for start, end in self.words():
            if start <= position <= end:
                return start, end
        return None

    def _prune(self, text):
        self._finished = {key: value for key, value in self._finished.items() if text[key[0]:key[1]] == value}
        self._track_inserted(text)
        self._apply_formats()
        self._popup_dismissed = False
        if self._completions and self.word_at(self._completion_span[0]) != self._completion_span[:2]:
            self._completions, self._completion_span = (), None
        self._update_popup()
        # Dots hold only while their word stands unchanged; once changed they stay away, also if the same
        # word is typed again at the same place.
        kept = tuple(mark for mark in self._changed
                     if text[mark[0]:mark[1]] == mark[2] and self.word_at(mark[0]) == (mark[0], mark[1]))
        if kept != self._changed:
            self._changed = kept
            self.update()

    # Inserted placeholders --------------------------------------------
    def mark_inserted(self, start, end):
        """Remember ``start:end`` (Python characters) as an inserted placeholder (e.g. "Term" from
        "Add alternative"). It holds while it stands unchanged at its place: changes before or after
        move it, a change in it or directly next to it drops it."""
        start, end = int(start), int(end)
        text = self.text()
        if not 0 <= start < end <= len(text):
            return
        self._inserted_text = text
        kept = tuple(item for item in self._inserted if item[1] <= start or item[0] >= end)
        self._inserted = tuple(sorted((*kept, (start, end, text[start:end]))))
        self.inserted_changed.emit()

    def inserted_spans(self):
        """Inserted placeholders that stand unchanged at their place, as ``[(start, end), …]``."""
        text = self.text()
        return [(start, end) for start, end, word in self._inserted if text[start:end] == word]

    def clear_inserted(self):
        if self._inserted:
            self._inserted = ()
            self.inserted_changed.emit()

    def _track_inserted(self, text):
        old, self._inserted_text = self._inserted_text, text
        if not self._inserted or old == text:
            return
        prefix, limit = 0, min(len(old), len(text))
        while prefix < limit and old[prefix] == text[prefix]:
            prefix += 1
        suffix = 0
        while suffix < limit - prefix and old[len(old) - 1 - suffix] == text[len(text) - 1 - suffix]:
            suffix += 1
        old_end, delta = len(old) - suffix, len(text) - len(old)
        kept = []
        for start, end, word in self._inserted:
            if end < prefix:
                kept.append((start, end, word))
            elif start > old_end:
                kept.append((start + delta, end + delta, word))
        kept = tuple(item for item in kept if text[item[0]:item[1]] == item[2])
        if kept != self._inserted:
            self._inserted = kept
            self.inserted_changed.emit()

    def reset_words(self):
        """Forget which words were already reported; the field then reports all of them again."""
        self._finished = {}

    def _emit_finished(self, start, end):
        word = self.text()[start:end]
        if not word or self._finished.get((start, end)) == word:
            return
        self._finished[(start, end)] = word
        self.word_finished.emit(start, end, word)

    def _edited(self, text):
        if self._replacing:
            return
        position = self.cursorPosition()
        if position and text[position - 1:position] in WORD_SEPARATORS:
            span = self.word_at(position - 1) or self.word_at(max(0, position - 2))
            if span is not None and span[1] <= position - 1:
                self._emit_finished(*span)
        self._pause.start()

    def _pause_over(self):
        span = self.word_at(self.cursorPosition())
        if span is not None:
            self._emit_finished(*span)

    def finish_all(self):
        """Report all words as finished (e.g. on enter or when a search is loaded)."""
        self._pause.stop()
        for span in self.words():
            self._emit_finished(*span)

    # Marks --------------------------------------------------------------
    def set_marks(self, ranges):
        self._gui_thread('set_marks')
        text = self.text()
        self._marks = tuple((int(start), int(end), text[int(start):int(end)]) for start, end in ranges)
        self.update()

    def marks(self):
        text = self.text()
        return [(start, end) for start, end, word in self._marks if text[start:end] == word]

    def mark_at(self, point):
        position = self.cursorPositionAt(point)
        for start, end in self.marks():
            if start <= position <= end:
                return start, end
        return None

    def set_highlights(self, kind, ranges):
        """Set the kind of mark ``kind`` (see ``HIGHLIGHT_KINDS``) for ``[(start, end), …]``."""
        self._gui_thread('set_highlights')
        if kind not in self.HIGHLIGHT_KINDS:
            raise ValueError(f'Unknown mark kind {kind!r}')
        text = self.text()
        new = tuple((int(start), int(end), text[int(start):int(end)]) for start, end in ranges if int(end) > int(start))
        if new == self._highlights.get(kind, ()):
            return
        if new:
            self._highlights[kind] = new
        else:
            self._highlights.pop(kind, None)
        if kind == 'function':
            self._apply_formats()
        self.update()

    def highlights(self, kind):
        text = self.text()
        return [(start, end) for start, end, part in self._highlights.get(kind, ()) if text[start:end] == part]

    def highlight_at(self, point):
        position = self.cursorPositionAt(point)
        return [kind for kind in self.HIGHLIGHT_KINDS
                if any(start <= position <= end for start, end in self.highlights(kind))]

    def _utf16(self, position):
        return len(self.text()[:position].encode('utf-16-le')) // 2

    def _apply_formats(self):
        """Make names of functions bold and coloured through the formats of the text line (the way of input
        methods: ``QInputMethodEvent`` without text, only with ``TextFormat``). Changes neither text nor
        cursor, selection or undo list and sends no signal."""
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtGui import QInputMethodEvent, QTextCharFormat
        ranges = tuple(self.highlights('function')) if self.echoMode() == QLineEdit.EchoMode.Normal else ()
        dark = tokens.is_dark(self)
        key = (self.text(), ranges, dark)
        if key == self._formats or (not ranges and not (self._formats and self._formats[1])):
            self._formats = key
            return
        self._formats = key
        cursor = self.cursorPosition()
        attributes = []
        for start, end in ranges:
            form = QTextCharFormat()
            form.setFontWeight(QFont.Weight.DemiBold)
            form.setForeground(tokens.palette(self).color('warning'))
            first = self._utf16(start)
            attributes.append(QInputMethodEvent.Attribute(QInputMethodEvent.AttributeType.TextFormat,
                                                          first - cursor, self._utf16(end) - first, form))
        QCoreApplication.sendEvent(self, QInputMethodEvent('', attributes))

    def kit_refresh(self):
        if not hasattr(self, '_highlights'):
            return  # called from ``TextField.__init__`` before the own setup
        self._formats = None
        self._apply_formats()
        if self._popup_alive():
            self._popup.kit_refresh()

    def _paint_highlights(self, painter, palette, rect, base):
        from PySide6.QtCore import QPointF, QRectF
        from PySide6.QtGui import QColor, QPen
        top, height = rect.top() + 1, max(rect.height() - 2, 1)
        for kind in ('placeholder', 'operator', 'pair'):
            ranges = self.highlights(kind)
            if not ranges:
                continue
            role = {'placeholder': 'muted', 'operator': 'accent_line', 'pair': 'selection_line'}[kind]
            fill = QColor(palette.color(role))
            fill.setAlpha(46 if kind == 'pair' else 34)
            for start, end in ranges:
                area = QRectF(self.text_x(start), top, max(self.text_x(end) - self.text_x(start), 1), height)
                painter.fillRect(area, fill)
                if kind == 'operator':
                    painter.setPen(QPen(palette.color('accent_line'), 1))
                    painter.drawLine(QPointF(area.left(), base), QPointF(area.right(), base))
                elif kind == 'placeholder':
                    pen = QPen(palette.color('muted'), 1)
                    pen.setStyle(Qt.PenStyle.DashLine)
                    painter.setPen(pen)
                    painter.drawRect(area.adjusted(0, 0, -1, -1))
        for start, end in self.highlights('error'):
            _wavy(painter, self.text_x(start), self.text_x(end), base, palette.color('error'))

    # Replacing ---------------------------------------------------------
    def _gui_thread(self, name):
        """Changes only in the GUI thread: from another thread they interfere with
        ``paintEvent`` and end in an access violation on Windows. Deliver results
        from background threads through a signal to a QObject in the GUI thread."""
        from PySide6.QtCore import QThread
        if QThread.currentThread() != self.thread():
            raise RuntimeError(f'SearchField.{name} must be called in the GUI thread')

    def replace_word(self, start, end, text, typed=None):
        """Replace the word ``start:end`` by ``text`` like an edit: Ctrl+Z takes it
        back, the cursor stays at its place in the text, the word counts as finished
        (no new ``word_finished``). Backspace as the next key restores ``typed``
        (default: the former word) and sends ``replacement_reverted``. Sends
        ``word_replaced(start, new_end, text, typed)`` and returns
        ``(start, new_end)``. The app sets the marks again (``set_changed_marks``)."""
        self._gui_thread('replace_word')
        old = self.text()[start:end]
        typed = old if typed is None else typed
        cursor = self.cursorPosition()
        delta = len(text) - (end - start)
        self._replacing = True
        try:
            self.setSelection(start, end - start)
            self.insert(text)
        finally:
            self._replacing = False
        if cursor >= end:
            cursor += delta
        elif cursor > start:
            cursor = start + len(text)
        self.setCursorPosition(cursor)
        new_end = start + len(text)
        self._finished[(start, new_end)] = text
        self._last_replace = (start, text, typed, self.text())
        self.word_replaced.emit(start, new_end, text, typed)
        return start, new_end

    def locate(self, start, word):
        """Where is ``word`` now? A check reports late; replacements or input before it may have moved the
        word meanwhile. Returns the span of the same word closest to ``start``, or ``None``."""
        text = self.text()
        spans = [(a, b) for a, b in self.words() if text[a:b] == word]
        return min(spans, key=lambda span: abs(span[0] - start)) if spans else None

    def _revert_last(self):
        start, text, typed, _snapshot = self._last_replace
        self._last_replace = None
        cursor = self.cursorPosition()
        self._replacing = True
        try:
            self.setSelection(start, len(text))
            self.insert(typed)
        finally:
            self._replacing = False
        self.setCursorPosition(cursor + len(typed) - len(text) if cursor >= start + len(text) else start + len(typed))
        self._finished[(start, start + len(typed))] = typed
        self.replacement_reverted.emit(start, start + len(typed), typed)

    def keyPressEvent(self, event):
        last = self._last_replace
        if last is not None and event.key() not in (Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt,
                                                    Qt.Key.Key_Meta):
            self._last_replace = None
            if (event.key() == Qt.Key.Key_Backspace and event.modifiers() == Qt.KeyboardModifier.NoModifier
                    and self.text() == last[3] and not self.hasSelectedText()):
                self._last_replace = last
                self._revert_last()
                event.accept()
                return
        super().keyPressEvent(event)

    def set_changed_marks(self, ranges):
        """Underline replaced words with fine dots: ``[(start, end, typed), …]``; holds
        only while the text there stays the same. Tooltip ``changed_tip``."""
        self._gui_thread('set_changed_marks')
        text = self.text()
        self._changed = tuple((int(a), int(b), text[int(a):int(b)], typed) for a, b, typed in ranges)
        self.update()

    def changed_marks(self):
        text = self.text()
        return [(a, b, typed) for a, b, word, typed in self._changed
                if text[a:b] == word and self.word_at(a) == (a, b)]

    def changed_at(self, point):
        position = self.cursorPositionAt(point)
        for a, b, typed in self.changed_marks():
            if a <= position <= b:
                return a, b, typed
        return None

    def event(self, event):
        kind = event.type()
        if kind == QEvent.Type.ShortcutOverride and self._popup_key(event, check=True):
            event.accept()  # with an open box esc, enter and arrows belong to the field, not to shortcuts
            return True
        if kind == QEvent.Type.KeyPress and self._popup_key(event):
            # before ``keyPressEvent``: subclasses (history with arrow down, cancel with esc) and the change of focus
            # with tab get no turn while the box is open
            event.accept()
            return True
        if kind == QEvent.Type.FocusOut:
            self._popup_suspended = True
            self._update_popup()
        elif kind == QEvent.Type.FocusIn:
            self._popup_suspended = False
            self._update_popup()
        elif kind in (QEvent.Type.Hide, QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show):
            self._update_popup()
        if kind == QEvent.Type.ToolTip:
            hit = self.changed_at(event.pos())
            if hit is not None:
                from PySide6.QtWidgets import QToolTip
                QToolTip.showText(event.globalPos(), self.changed_tip(hit[2]), self)
                return True
        return super().event(event)

    def _advance(self, position):
        """Width of the text up to ``position``; names of functions (``function``) count as bold."""
        from PySide6.QtGui import QFontMetricsF
        text = self.text()[:position]
        metrics = QFontMetricsF(self.font(), self)
        bold_ranges = sorted((a, min(b, position)) for a, b in self.highlights('function') if a < position)
        if not bold_ranges:
            return metrics.horizontalAdvance(text)
        bold = QFont(self.font())
        bold.setWeight(QFont.Weight.DemiBold)
        bold_metrics = QFontMetricsF(bold, self)
        total, last = 0.0, 0
        for start, end in bold_ranges:
            total += metrics.horizontalAdvance(text[last:start]) + bold_metrics.horizontalAdvance(text[start:end])
            last = end
        return total + metrics.horizontalAdvance(text[last:])

    def text_x(self, position):
        """x position (widget coordinates) before the character ``position``."""
        rect = self.cursorRect()
        cursor_x = rect.x() + rect.width() / 2
        origin = cursor_x - self._advance(self.cursorPosition())
        return origin + self._advance(position)

    def paintEvent(self, event):
        super().paintEvent(event)
        marks = self.marks()
        changed = self.changed_marks()
        if not (marks or changed or self._highlights) or self.echoMode() != QLineEdit.EchoMode.Normal:
            return
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPen
        painter = QPainter(self)
        palette = tokens.palette(self)
        rect = self.cursorRect()
        base = rect.center().y() + self.fontMetrics().ascent() / 2 + 3
        clip = self.contentsRect().adjusted(2, 0, -2, 0)
        painter.setClipRect(clip)
        self._paint_highlights(painter, palette, rect, base)
        for start, end in marks:
            _wavy(painter, self.text_x(start), self.text_x(end), base, palette.color('warning'))
        pen = QPen(palette.color('accent'), 1)
        pen.setStyle(Qt.PenStyle.DotLine)
        painter.setPen(pen)
        for start, end, _typed in changed:
            painter.drawLine(QPointF(self.text_x(start), base), QPointF(self.text_x(end), base))
        painter.end()

    # Floating box -----------------------------------------------------
    def set_hint(self, html, anchor=None):
        """Hint in the box (rich text); ``anchor`` is the text position for its place, otherwise the cursor."""
        self._gui_thread('set_hint')
        html = html or ''
        if (html, anchor) == (self._hint, self._hint_anchor):
            return
        self._hint, self._hint_anchor = html, anchor
        self._update_popup()

    def hint(self):
        return self._hint

    def set_completions(self, names, start=0, end=0, suffix=''):
        """List for the started word ``start:end``; an empty list hides it."""
        self._gui_thread('set_completions')
        names = tuple(names)
        span = (int(start), int(end), self.text()[int(start):int(end)]) if names else None
        if (names, span, suffix) == (self._completions, self._completion_span, self._completion_suffix):
            return
        previous = self.current_completion()
        self._completions, self._completion_span, self._completion_suffix = names, span, suffix
        self._completion_index = names.index(previous) if previous in names else 0
        self._update_popup()

    def completions(self):
        return list(self._completions)

    def current_completion(self):
        if not self._completions:
            return None
        return self._completions[min(self._completion_index, len(self._completions) - 1)]

    def select_completion(self, index):
        if self._completions:
            self._completion_index = max(0, min(int(index), len(self._completions) - 1))
            self._update_popup()

    def accept_completion(self, index=None):
        """Put the entry ``index`` (default: the chosen one) in the place of the word."""
        if not self._completions:
            return False
        if index is not None:
            self.select_completion(index)
        name = self.current_completion()
        start, end, word = self._completion_span
        self._completions, self._completion_span = (), None
        if self.text()[start:end] != word:
            self._update_popup()
            return False
        first = self._utf16(start)
        self.setSelection(first, self._utf16(end) - first)
        self.insert(name + self._completion_suffix)
        self._update_popup()
        self.completion_chosen.emit(name)
        return True

    def dismiss_popup(self):
        """Close the box until the text changes (esc)."""
        self._popup_dismissed = True
        self._update_popup()

    def popup(self):
        return self._popup if self._popup_alive() else None

    def popup_state(self):
        """State for the test run: visible, hint (plain text), list, chosen, position in the window."""
        from PySide6.QtGui import QTextDocumentFragment
        popup = self.popup()
        visible = popup is not None and popup.isVisible()
        rect = None
        if visible:
            window = self.window()
            origin = popup.mapTo(window, popup.rect().topLeft()) if popup.parentWidget() is window else \
                window.mapFromGlobal(popup.mapToGlobal(popup.rect().topLeft()))
            rect = {'x': origin.x(), 'y': origin.y(), 'breite': popup.width(), 'hoehe': popup.height()}
        hint = QTextDocumentFragment.fromHtml(self._hint).toPlainText() if self._hint else ''
        return {'sichtbar': visible, 'hinweis': hint if visible and popup.hint_shown() else '',
                'liste': list(self._completions) if visible and self._completions else [],
                'gewaehlt': self.current_completion() if visible else None, 'lage': rect}

    def _rows_shown(self):
        return bool(self._popup_alive() and self._popup.isVisible() and self._popup.rows)

    def _popup_key(self, event, check=False):
        """Is the key meant for the box? ``check`` only checks (ShortcutOverride), otherwise it runs."""
        if not self._popup_alive() or not self._popup.isVisible():
            return False
        if event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        key = event.key()
        rows = bool(self._popup.rows)
        if key == Qt.Key.Key_Escape:
            if not check:
                self.dismiss_popup()
            return True
        if not rows:
            return False
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            if not check:
                step = -1 if key == Qt.Key.Key_Up else 1
                self.select_completion((self._completion_index + step) % len(self._completions))
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
            if not check:
                self.accept_completion()
            return True
        return False

    def _popup_alive(self):
        """The box belongs to the window; on closing Qt can delete it before the field."""
        from shiboken6 import isValid
        if self._popup is not None and not isValid(self._popup):
            self._popup = None
        return self._popup is not None

    def _popup_host(self):
        window = self.window()
        return None if window is self else window

    def _ensure_popup(self):
        host = self._popup_host()
        popup = self._popup if self._popup_alive() else None
        if popup is not None and popup.host is host:
            return popup
        if popup is not None:
            popup.hide()
            popup.deleteLater()
        self._popup = _FieldPopup(self, host)
        return self._popup

    def _update_popup(self):
        hint = self._hint if not self._popup_dismissed else ''
        rows = self._completions if not self._popup_dismissed else ()
        focused = not self.popup_needs_focus or (self.hasFocus() and not self._popup_suspended)
        # scrolled away or covered: no box (it would lie above other parts of the window)
        show = bool(hint or rows) and focused and self.isVisible() and not self.visibleRegion().isEmpty()
        if not show:
            if self._popup_alive() and self._popup.isVisible():
                self._popup.hide()
            if self._watched and not (hint or rows):
                self._watch_ancestors(None)
            return
        popup = self._ensure_popup()
        popup.set_content(hint, rows, self._completion_index)
        anchor = self._completion_span[0] if rows else self._hint_anchor
        if anchor is None:
            anchor = self._python_cursor()
        from PySide6.QtCore import QPoint
        size = popup.sizeHint()
        # The text in the box begins at the text position; never left of the field and never beyond its right edge.
        x = int(self.text_x(anchor)) - popup.PAD_X
        x = max(0, min(x, self.width() - tokens.SPACE_XL))
        below = QPoint(x, self.height() + tokens.SPACE_XS // 2)
        host = popup.host
        if host is None:
            point = self.mapToGlobal(below)
        else:
            point = self.mapTo(host, below)
            point.setX(max(0, min(point.x(), host.width() - size.width())))
        popup.setGeometry(QRect(point, size))
        if not popup.isVisible():
            popup.show()
        popup.raise_()
        self._watch_ancestors(host)

    def _watch_ancestors(self, host):
        """While the box is visible: watch moving and resizing of the ancestors up to the window. If the
        field moves within the window (maximising, scrolling, splitter), one of them always gets an event,
        the field itself often does not."""
        from shiboken6 import isValid
        chain = []
        node = self.parentWidget() if host is not None else None
        while node is not None:
            chain.append(node)
            if node is host:
                break
            node = node.parentWidget()
        chain = tuple(chain)
        if chain == self._watched:
            return
        for widget in self._watched:
            if isValid(widget):
                widget.removeEventFilter(self)
        self._watched = chain
        for widget in chain:
            widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize) and watched in self._watched:
            self._update_popup()
        return super().eventFilter(watched, event)

    def refresh_popup(self):
        """Find the position of the box again (scrolling or moving of an ancestor)."""
        self._update_popup()

    def _python_cursor(self):
        units = self.cursorPosition()
        return len(self.text().encode('utf-16-le')[:units * 2].decode('utf-16-le', errors='ignore'))

    # Context menu -------------------------------------------------------
    def extend_context_menu(self, menu):
        return None

    def contextMenuEvent(self, event):
        standard = self.createStandardContextMenu()
        self.extend_context_menu(standard)
        position = self.cursorPositionAt(event.pos())
        span = self.word_at(position)
        menu = self.word_menu_provider(*span) if self.word_menu_provider and span else None
        if menu is None:
            standard.exec(event.globalPos())
            standard.deleteLater()
            return
        menu.addSeparator()
        for action in standard.actions():
            menu.addAction(action)
        menu.aboutToHide.connect(standard.deleteLater)
        menu.popup(event.globalPos())


class _WordLink(ChoiceLink):
    """Word in ``WordLine``: kind ``plain``, ``typo``, ``choice`` or ``changed``."""

    def __init__(self, item, parent=None):
        self.kind = item.get('kind', 'plain')
        self.key = item.get('key', item['text'])
        super().__init__(item['text'], parent, strong=False)
        self._extra = item.get('extra', '')
        self.setProperty('searchWord', self.key)
        self.setToolTip(item.get('tooltip', ''))
        self.kit_refresh()

    def set_item(self, item):
        """Reuse a word; set the rich text again only if text, kind or mark change. The menu stays: the line
        is rebuilt also while the menu is open, and whoever handles ``menu_requested`` replaces it at the
        next opening."""
        text, kind, extra = item['text'], item.get('kind', 'plain'), item.get('extra', '')
        changed = (text, kind, extra) != (self._text, self.kind, self._extra)
        self.key = item.get('key', text)
        self.kind, self._text, self._extra = kind, text, extra
        self.setAccessibleName(text)
        self.setProperty('searchWord', self.key)
        self.setToolTip(item.get('tooltip', ''))
        if changed:
            self.kit_refresh()
            self.updateGeometry()
            self.update()

    def kit_refresh(self):
        from html import escape
        p = tokens.palette(self)
        kind = getattr(self, 'kind', 'plain')
        color = p.warning if kind == 'typo' else p.text if kind == 'changed' else p.accent_line
        if not self.isEnabled():
            color = p.muted
        weight = tokens.WEIGHT_BOLD if kind == 'typo' else 400
        line = ''  # paintEvent draws the dotted line (rich text has none)
        extra = getattr(self, '_extra', '')
        badge = (f'<span style="font-weight:{tokens.WEIGHT_BOLD};font-size:{tokens.FONT_SMALL - 1}px;'
                 f'color:{p.text};background:{p.selection};">&nbsp;{escape(extra)}&nbsp;</span>') if extra else ''
        arrow = '' if kind == 'plain' else (f'<a href="#" style="color:{color};text-decoration:none;">'
                                            f'&nbsp;{menu_mark(color)}</a>')
        markup = (f'<a href="#" style="color:{color};font-weight:{weight};text-decoration:none;{line}">'
                  f'{escape(self._text)}</a>{badge}{arrow}')
        QLabel.setText(self, markup)

    def paintEvent(self, event):
        super().paintEvent(event)
        kind = getattr(self, 'kind', '')
        if kind not in ('typo', 'choice', 'changed'):
            return
        from PySide6.QtGui import QFontMetrics, QPen
        painter = QPainter(self)
        bold = QFont(self.font())
        bold.setBold(kind == 'typo')
        metrics = QFontMetrics(bold)
        width = metrics.horizontalAdvance(self._text)
        rect = self.contentsRect()
        base = min(rect.center().y() + metrics.ascent() / 2 + 2, rect.bottom() - 1)
        p = tokens.palette(self)
        if kind == 'typo':
            _wavy(painter, rect.left() + 1, rect.left() + width, base, p.color('warning'))
        else:
            pen = QPen(p.color('text' if kind == 'changed' else 'accent_line'))
            pen.setStyle(Qt.PenStyle.DotLine)
            painter.setPen(pen)
            painter.drawLine(rect.left(), int(base), rect.left() + width, int(base))
        painter.end()


class _SyntaxPart(Hint):
    """Piece of a formula in ``WordLine`` that cannot be clicked (``OR(``, ``,``, ``)``), in the text colour."""

    def kit_style(self, p):
        return f'QLabel{{color:{p.text};background:transparent;}}'


class _FunctionPart(_SyntaxPart):
    """Name of a function in ``WordLine`` (``kind='function'``): bold in the text colour; a "(" at the end normal."""

    def __init__(self, text='', parent=None, **kwargs):
        super().__init__('', parent, **kwargs)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.raw = ''
        self.set_raw(text)

    def set_raw(self, text):
        from html import escape
        if text == self.raw and self.text():
            return
        self.raw = text
        name, rest = (text[:-1], '(') if text.endswith('(') else (text, '')
        markup = f'<span style="font-weight:{tokens.WEIGHT_BOLD};">{escape(name)}</span>{escape(rest)}'
        QLabel.setText(self, markup)


class _MessagePart(ElidedLabel):
    """Message in ``WordLine``: ``notice`` green (e.g. "Bracket added"), ``error`` red."""
    TONE = {'notice': 'ready', 'error': 'error'}

    def __init__(self, parent=None):
        super().__init__('', parent, tone='error')
        font(self, tokens.FONT_SMALL)
        self.kind = 'error'

    def set_kind(self, kind):
        self.kind = kind
        self.set_tone(self.TONE[kind])


class _FieldPopup(QWidget):
    """Floating box of a ``SearchField``: hint on top, the list below.

    Lies as a child of the window above the content (no layout, nothing moves); if the field has no
    window of its own, as a frameless window. Never takes the focus; the field controls keyboard and
    content, a click on a row inserts the entry."""
    PAD_X = tokens.SPACE_S
    PAD_Y = tokens.SPACE_XS // 2
    MIN_WIDTH = 80

    def __init__(self, field, host):
        flags = Qt.WindowType.Widget
        if host is None:
            flags = (Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                     | Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(host if host is not None else field, flags)
        self.field, self.host = field, host
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        font(self, tokens.FONT_SMALL)
        # Colour from the palette of the field: the box hangs on the window and does not inherit the theme of a
        # subtree (otherwise dark text on a dark area in the gallery).
        self.label = QLabel('', self)
        font(self.label, tokens.FONT_SMALL)
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.rows, self.current, self.offset = (), 0, 0
        styled(self, 'field-popup')
        self.hide()

    def kit_style(self, p):
        return None

    def kit_refresh(self):
        if getattr(self, 'label', None) is not None:
            sheet = f'QLabel{{color:{tokens.palette(self.field).text};background:transparent;}}'
            if self.label.styleSheet() != sheet:
                self.label.setStyleSheet(sheet)
        self.update()

    def hint_shown(self):
        return not self.label.isHidden()

    def row_height(self):
        return self.fontMetrics().height() + tokens.SPACE_XS

    def _visible_rows(self):
        return min(len(self.rows), self.field.POPUP_ROWS)

    def set_content(self, hint, rows, current):
        self.kit_refresh()
        if hint != self.label.text():
            self.label.setText(hint)
        self.label.setVisible(bool(hint))
        self.rows = tuple(rows)
        self.current = max(0, min(current, len(self.rows) - 1)) if self.rows else 0
        shown = self._visible_rows()
        if self.current < self.offset:
            self.offset = self.current
        elif self.current >= self.offset + shown:
            self.offset = self.current - shown + 1
        self.offset = max(0, min(self.offset, len(self.rows) - shown))
        self._place_label()
        self.update()

    def _place_label(self):
        if self.hint_shown():
            hint = self.label.sizeHint()
            self.label.setGeometry(self.PAD_X, self.PAD_Y, hint.width(), hint.height())

    def _rows_top(self):
        return self.PAD_Y + (self.label.sizeHint().height() + tokens.SPACE_XS // 2 if self.hint_shown() else 0)

    def sizeHint(self):
        metrics = self.fontMetrics()
        width = self.label.sizeHint().width() if self.hint_shown() else 0
        if self.rows:
            width = max(width, self.MIN_WIDTH - 2 * self.PAD_X,
                        *(metrics.horizontalAdvance(row) for row in self.rows))
        height = self._rows_top() + self._visible_rows() * self.row_height() + self.PAD_Y
        return QSize(width + 2 * self.PAD_X, height)

    def row_at(self, y):
        index = (y - self._rows_top()) // self.row_height()
        return self.offset + index if 0 <= index < self._visible_rows() else None

    def paintEvent(self, event):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPen
        p = tokens.palette(self.field)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        edge = QColor(p.color('muted'))
        edge.setAlpha(120)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(p.color('card'))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), tokens.RADIUS, tokens.RADIUS)
        top, height = self._rows_top(), self.row_height()
        if self.hint_shown() and self.rows:
            painter.setPen(QPen(p.color('divider'), 1))
            painter.drawLine(1, top - tokens.SPACE_XS // 4 - 1, self.width() - 2, top - tokens.SPACE_XS // 4 - 1)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        for line in range(self._visible_rows()):
            index = self.offset + line
            area = QRect(1, top + line * height, self.width() - 2, height)
            chosen = index == self.current
            if chosen:
                painter.fillRect(area, p.color('selection'))
            painter.setPen(p.color('selection_text' if chosen else 'text'))
            painter.drawText(area.adjusted(self.PAD_X - 1, 0, -self.PAD_X, 0),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.rows[index])
        painter.end()

    def mouseMoveEvent(self, event):
        index = self.row_at(int(event.position().y()))
        if index is not None and index != self.current:
            self.field.select_completion(index)

    def mousePressEvent(self, event):
        index = self.row_at(int(event.position().y()))
        if event.button() == Qt.MouseButton.LeftButton and index is not None:
            self.field.accept_completion(index)
        event.accept()


class WordLine(QWidget):
    """Line "Searching for:": clickable words, behind them the muted rest.

    ``set_words([{'text', 'key', 'kind', 'extra', 'tooltip'}, …])`` creates the
    words; ``kind``: ``plain`` (as typed), ``typo`` (typing error with a choice,
    warning colour, wavy line, arrow), ``choice`` (correction or added terms,
    dotted, arrow, mark ``extra`` such as "+1"), ``changed`` (changed by hand,
    text colour, dotted, arrow). ``link(key)`` returns the word (``ChoiceLink``:
    ``set_menu``, ``menu_requested``); ``menu_requested(key)`` comes here too.

    Formulas: ``kind='syntax'`` is a piece in the text colour that cannot be
    clicked, such as ``OR(``, ``;`` or ``)``; it has no ``key``. There is no
    space after a piece ending in "(" and before a piece beginning with ",", ";"
    or ")"; ``full_text()`` sets the spaces in the same way.
    ``separator`` (default ``'·'``) stands automatically between two entries;
    ``set_separator(None)`` switches that off, then the caller adds the
    separators as ``syntax``. Before and after a ``syntax`` piece there is never
    an automatic separator.

    ``set_max_lines(n)`` limits the line to ``n`` lines (default: no limit). If
    not everything fits, the last line ends with a visible "…"; its tooltip and
    the tooltip of the line show the whole text (``set_full_text(text)``,
    otherwise the entries one after the other). ``elided()`` tells whether it is
    shortened; ``visible_items()`` returns the visible entries (text and kind)
    for measurements.

    Functions and messages: ``kind='function'`` is the name of a function
    (``OR``), bold in the text colour, not clickable; a "(" at the end of the text
    stands normal behind it. A ``syntax`` piece "(" directly after a function has
    no space. ``kind='notice'`` (green, e.g. "Bracket added") and
    ``kind='error'`` (red, an error message instead of the formula) are messages
    in small font with a bit more space; a message that does not fit on one line
    ends with "…" (whole text in the tooltip). Messages at the end stay visible
    when the formula is shortened: they stand behind its "…". Before and after
    functions and messages there is never an automatic separator.

    ``set_tooltip(text)``: fixed tooltip of the line, e.g. the full scope; holds
    for label, free area, scope and "…"; if the formula is shortened, it stands
    before it. ``tooltip()`` returns the tooltip shown.

    ``set_scope(text)`` sets the muted rest (search mode, filters, sources). It
    is the only part that is shortened with "…" if space is short (full text as
    tooltip; the "…" always stands visibly at the right edge, ``scope_state()``
    for measurements); words are never shortened, the line wraps instead.
    Without words ``set_empty(text)`` stands there. The height is at least one
    line, also without words, so that nothing jumps while typing.
    """
    menu_requested = Signal(str)
    SCOPE_MIN = 60
    MORE = '…'
    MESSAGE_KINDS = ('notice', 'error')
    NON_WORD_KINDS = ('syntax', 'function') + MESSAGE_KINDS

    def __init__(self, label=None, parent=None, *, separator='·', max_lines=None):
        super().__init__(parent)
        label = KitTexts.tr('Searching for:') if label is None else label
        self.label = Hint(label, self, wrap=False)
        self.scope = ElidedLabel('', self)
        self.scope.setProperty('muted', True)
        font(self.scope, tokens.FONT_SMALL)
        self.empty = Hint('', self, wrap=False)
        self.more = Hint(self.MORE, self, wrap=False)
        self.more.hide()
        self._links, self._dots, self._syntax, self._parts, self._kinds = [], [], [], [], []
        self._functions, self._messages = [], []
        self._separator = separator
        self._max_lines = max_lines
        self._full_text = None
        self._tooltip = ''
        self._elided = False
        self._line = max(self.fontMetrics().height(), 18) + 4
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setProperty('kit', 'word-line')
        styled(self, 'word-line')
        self._height = self._line

    def kit_style(self, p):
        return f'ElidedLabel{{color:{p.muted};background:transparent;}}'

    # Entries ------------------------------------------------------------
    @classmethod
    def _part_kind(cls, item):
        kind = item.get('kind')
        if kind in cls.MESSAGE_KINDS:
            return 'message'
        return kind if kind in ('syntax', 'function') else 'link'

    def _structure(self, items):
        """Order of the components: 'link', 'syntax', 'function', 'message' and 'dot'
        (automatic separator, only between two words)."""
        kinds = []
        for index, item in enumerate(items):
            word = item.get('kind') not in self.NON_WORD_KINDS
            if index and self._separator and word and items[index - 1].get('kind') not in self.NON_WORD_KINDS:
                kinds.append('dot')
            kinds.append(self._part_kind(item))
        return kinds

    def _make(self, kind):
        if kind == 'link':
            widget = _WordLink({'text': ''}, self)
            widget.menu_requested.connect(lambda link=widget: self.menu_requested.emit(link.key))
        elif kind == 'dot':
            widget = Hint(self._separator or '', self, wrap=False)
        elif kind == 'function':
            widget = _FunctionPart('', self, wrap=False)
        elif kind == 'message':
            widget = _MessagePart(self)
        else:
            widget = _SyntaxPart('', self, wrap=False)
        widget.hide()
        return widget

    def set_words(self, items):
        # Reuse existing words, dots and pieces of a formula per kind in their order, change only text, kind and
        # mark, remove the surplus (building all of them anew took 235 ms). Same entries: create nothing and set
        # nothing.
        items = [dict(item) for item in items]
        if items == getattr(self, '_items', None):
            return
        self._items = items
        kinds = self._structure(items)
        pools = {'link': self._links, 'dot': self._dots, 'syntax': self._syntax, 'function': self._functions,
                 'message': self._messages}
        for kind, pool in pools.items():
            need = kinds.count(kind)
            while len(pool) > need:
                widget = pool.pop()
                widget.hide()
                widget.deleteLater()
            while len(pool) < need:
                pool.append(self._make(kind))
        used = dict.fromkeys(pools, 0)
        content = iter(items)
        parts = []
        for kind in kinds:
            widget = pools[kind][used[kind]]
            used[kind] += 1
            if kind == 'link':
                widget.set_item(next(content))
            elif kind == 'syntax':
                item = next(content)
                widget.setText(item['text'])
                widget.setToolTip(item.get('tooltip', ''))
            elif kind == 'function':
                item = next(content)
                widget.set_raw(item['text'])
                widget.setToolTip(item.get('tooltip', ''))
            elif kind == 'message':
                item = next(content)
                widget.set_kind(item['kind'])
                widget.setText(item['text'])
                if item.get('tooltip'):
                    widget.setToolTip(item['tooltip'])
            parts.append(widget)
        self._parts, self._kinds = parts, kinds
        self.empty.setVisible(not items and bool(self.empty.text()))
        self._relayout()

    def links(self):
        return list(self._links)

    def link(self, key):
        return next((link for link in self._links if link.key == key), None)

    def set_separator(self, separator):
        """Automatic separator between two entries; ``None`` switches it off."""
        if separator == self._separator:
            return
        self._separator = separator
        for dot in self._dots:
            dot.setText(separator or '')
        items, self._items = getattr(self, '_items', []), None
        self.set_words(items)

    def set_max_lines(self, lines):
        """At most ``lines`` lines; ``None`` removes the limit."""
        self._max_lines = lines
        self._relayout()

    def set_full_text(self, text):
        """Whole text for the tooltip when the line is shortened (otherwise the entries one after the other)."""
        self._full_text = text
        self._relayout()

    def full_text(self):
        if self._full_text is not None:
            return self._full_text
        text, previous = '', None
        for widget, kind in zip(self._parts, self._kinds):
            part = self._part_text(widget, kind)
            text += part if not text or self._tight(previous, (widget, kind)) else ' ' + part
            previous = (widget, kind)
        return text

    @staticmethod
    def _part_text(widget, kind):
        if kind == 'link':
            return widget._text
        if kind == 'function':
            return widget.raw
        return widget.text()

    @staticmethod
    def _item_kind(widget, kind):
        if kind == 'link':
            return widget.kind
        if kind == 'message':
            return widget.kind
        return kind

    def elided(self):
        return self._elided

    def visible_items(self):
        result = []
        for widget, kind in zip(self._parts, self._kinds):
            if kind != 'dot' and widget.isVisibleTo(self):
                result.append({'text': self._part_text(widget, kind), 'kind': self._item_kind(widget, kind)})
        return result

    def scope_state(self):
        """Scope for measurements: text, visible text (with "…" when shortened), visible, shortened,
        position in the line, tooltip of the line."""
        scope = self.scope
        visible = scope.isVisibleTo(self)
        geometry = scope.geometry()
        return {'text': scope.text(), 'sichtbar': visible, 'angezeigt': scope.shown_text() if visible else '',
                'gekuerzt': visible and scope.is_elided(),
                'lage': {'x': geometry.x(), 'y': geometry.y(), 'breite': geometry.width(), 'hoehe': geometry.height()},
                'rechts_im_feld': geometry.right() < self.width(), 'tooltip': self.tooltip()}

    def set_scope(self, text):
        self.scope.setText(text)
        self._relayout()

    def set_tooltip(self, text):
        """Fixed tooltip of the line (label, free area, scope, "…"), e.g. the full scope. If the formula is
        shortened, it stands before it. Empty: the shortened formula, or a hidden scope on the label."""
        self._tooltip = text or ''
        self._relayout()

    def tooltip(self):
        """Tooltip the line shows at the moment (for measurements)."""
        return self.toolTip() or self.label.toolTip()

    def set_empty(self, text):
        self.empty.setText(text)
        self.empty.setVisible(not self._links and bool(text))
        self._relayout()

    # Arrangement --------------------------------------------------------
    TIGHT_BEFORE = (',', ';', ')')

    @classmethod
    def _tight(cls, previous, current):
        """No space after a ``syntax`` or ``function`` piece ending in "(", before a ``syntax`` piece beginning
        with ",", ";" or ")" and between a function and a "(" that follows."""
        widget, kind = current
        if previous is not None and previous[1] in ('syntax', 'function'):
            if cls._part_text(*previous).endswith('('):
                return True
            if previous[1] == 'function' and kind == 'syntax' and widget.text()[:1] == '(':
                return True
        return kind == 'syntax' and widget.text()[:1] in cls.TIGHT_BEFORE

    def _width_of(self, widget):
        return widget.sizeHint().width()

    def _place(self, width, apply):
        gap = tokens.SPACE_S
        tight = 0  # syntax pieces stand without a space next to their neighbour (``OR(`` word ``;``)
        line = self._line
        limit = self._max_lines
        sequence = [(self.label, 'label')]
        if not self._links and not self._parts:
            if self.empty.isVisibleTo(self):
                sequence.append((self.empty, 'empty'))
        parts = list(zip(self._parts, self._kinds))
        # Messages at the end ("Bracket added") stay visible behind the "…" of a shortened formula.
        trailing = []
        while parts and parts[-1][1] == 'message' and len(parts) > 1:
            trailing.insert(0, parts.pop())
        sequence += parts

        def spacing_for(previous, entry, x):
            if not x:
                return 0
            if entry[1] == 'message':
                return tokens.SPACE_M
            return tight if self._tight(previous, entry) else gap

        def flow(entries, x, y, row, previous):
            placed = []
            for widget, kind in entries:
                w = self._width_of(widget)
                if kind == 'message':
                    w = min(w, width)  # message too long: one line wide, ends with "…"
                spacing = spacing_for(previous, (widget, kind), x)
                if x and x + spacing + w > width:
                    x, y, row = 0, y + line, row + 1
                    spacing = 0
                x += spacing
                placed.append((widget, kind, x, y, w, row))
                x += w
                previous = (widget, kind)
            return placed, x, y, row, previous

        positions, x, y, row, previous = flow(sequence, 0, 0, 0, None)
        rows = (positions[-1][5] + 1) if positions else 1
        elided = limit is not None and rows > limit
        if elided:
            more_w = self._width_of(self.more)
            tail_w = sum(self._width_of(widget) + tokens.SPACE_M for widget, _kind in trailing)
            keep = [entry for entry in positions if entry[5] < limit]
            # make space on the last line for "…" and the messages behind it
            while keep and keep[-1][5] == limit - 1 and \
                    keep[-1][2] + keep[-1][4] + gap + more_w + min(tail_w, width // 2) > width:
                keep.pop()
            while keep and keep[-1][1] == 'dot':
                keep.pop()
            last = keep[-1] if keep else None
            more_x = (last[2] + last[4] + gap) if last else 0
            more_y = (limit - 1) * line
            shown = {id(entry[0]) for entry in keep}
            # messages behind the "…": on the same line, shortened if necessary
            tail, tx = [], more_x + more_w
            for widget, kind in trailing:
                tx += tokens.SPACE_M
                w = min(self._width_of(widget), width - tx)
                if w < self.SCOPE_MIN // 2:
                    break
                tail.append((widget, kind, tx, more_y, w, limit - 1))
                tx += w
        else:
            tail, x, y, row, previous = flow(trailing, x, y, row, previous)
            positions += tail
            shown = {id(entry[0]) for entry in positions}
            tail = []
        if apply:
            for widget, kind, wx, wy, w, _row in positions + tail:
                visible = id(widget) in shown or any(entry[0] is widget for entry in tail)
                widget.setVisible(visible)
                if visible:
                    height = min(line, widget.sizeHint().height() + (4 if isinstance(widget, _WordLink) else 0))
                    widget.setGeometry(wx, wy + (line - height) // 2, w, height)
            for widget, _kind in trailing:
                if elided and not any(entry[0] is widget for entry in tail):
                    widget.hide()
            self._elided = elided
            self.more.setVisible(elided)
            full = self.full_text() if elided else ''
            line_tip = '\n'.join(part for part in (full, self._tooltip) if part)
            self.more.setToolTip(line_tip)
            self.setToolTip(line_tip)
            if elided:
                self.more.setGeometry(more_x, more_y + (line - self.more.sizeHint().height()) // 2,
                                      self._width_of(self.more), self.more.sizeHint().height())
        if elided:
            end_x = (tail[-1][2] + tail[-1][4]) if tail else more_x + self._width_of(self.more)
            end_y = (limit - 1) * line
        elif positions:
            last = positions[-1]
            end_x, end_y = last[2] + last[4], last[3]
        else:
            end_x, end_y = 0, 0
        rest = width - end_x - gap
        show_scope = bool(self.scope.text()) and rest >= self.SCOPE_MIN and not elided
        if apply:
            self.scope.setVisible(show_scope)
            if self._tooltip:
                self.label.setToolTip(self.toolTip())
                self.scope.setToolTip(self.toolTip())
            else:
                self.label.setToolTip('' if show_scope else self.scope.text())
                self.scope.setToolTip(self.scope.text())
            if show_scope:
                self.scope.setGeometry(end_x + gap, end_y + (line - self.scope.sizeHint().height()) // 2,
                                       rest, self.scope.sizeHint().height())
        return end_y + line

    def _relayout(self):
        height = self._place(max(self.width(), 1), True)
        if height != self._height:
            self._height = height
            self.updateGeometry()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._place(width, False)

    def sizeHint(self):
        return QSize(400, self._height)

    def minimumSizeHint(self):
        return QSize(100, self._line)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout()
