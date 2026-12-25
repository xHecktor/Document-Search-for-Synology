"""Chips, ratings and marks of the NAS accounts."""
from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QSizePolicy, QWidget)
from . import icons, tokens
from .style import font, styled
from .buttons import IconButton, StatusButton


class KitTexts(QObject):
    pass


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


class AccountTag(QFrame):
    """Fixed, clearly visible account display without a choice (dialogs): dot in
    the account colour, "name · NAS", tinted area, as high as controls.

    ``set_account(name, color, nas='')``. For a choice use ``Choice`` with
    ``icons.account_dot``, in the status bar ``AccountButton``.
    """
    def __init__(self, name='', color='blue', nas='', parent=None):
        super().__init__(parent)
        self.account, self.name, self.nas = 'gray', '', ''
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
        self.account = color if color in tokens.ACCOUNT_COLOR_KEYS else 'gray'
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
    def __init__(self, name='', color='blue', state='ready', parent=None):
        self.account = color
        super().__init__(state, name, parent)
        self.set_account(name, color)

    def set_account(self, name, color):
        self.account = color if color in tokens.ACCOUNT_COLOR_KEYS else 'gray'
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

    def __init__(self, value='blue', parent=None, *, taken=()):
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
