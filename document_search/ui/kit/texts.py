"""Labels, hints, paths and states."""
from PySide6.QtCore import QObject, QEvent, QSize, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence, QPainter
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QSizePolicy, QWidget)
from . import icons, tokens
from .style import font, refresh, styled


class KitTexts(QObject):
    pass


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
