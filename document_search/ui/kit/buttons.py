"""Buttons, links and groups of buttons."""
from PySide6.QtCore import QObject, QEvent, QSize, Qt, Signal
from PySide6.QtGui import QFont, QIcon, QPainter
from PySide6.QtWidgets import (QAbstractSpinBox, QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton, QWidget)
from . import icons, tokens
from .style import control_sheet, refresh, styled
from .menus import menu_mark


class KitTexts(QObject):
    pass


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
