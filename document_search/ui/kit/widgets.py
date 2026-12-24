"""Einzelne Bedienelemente: Knöpfe, Zustand, Chips, Pfade, Texte."""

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

# Zeichen ohne Glyphe in Segoe UI: Windows sucht beim ersten Gebrauch eine Ersatzschrift,
# rund 400 ms im GUI-Thread (Labor ``wortzeile_probe.py``, 01.12.2026; Hänger 875 ms in
# Testlauf 0470 durch „▾“). Nie in sichtbarem Text oder Tooltip; Pfeile zeichnet der Baukasten.
FALLBACK_GLYPHS = '▾▸▴↳⋯✎⚠✓✕✖⌄'
MENU_MARK_SIZE = 9


def menu_mark(color):
    """Menüpfeil als eingebettetes Bild (``chevron-down``) für Rich-Text-Links; ohne Textzeichen."""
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



# ---------------------------------------------------------------- Texte

class Heading(QLabel):
    """Seitentitel 18 px oder Zwischentitel 13 px fett."""
    def __init__(self, text='', parent=None, *, level=1):
        super().__init__(text, parent)
        self.level = level
        font(self, tokens.FONT_TITLE if level == 1 else tokens.FONT_BODY, bold=True)
        styled(self, 'heading')

    def kit_style(self, p):
        return f'QLabel{{color:{p.text};background:transparent;}}'


class Hint(QLabel):
    """Erklärtext 12 px, umbrechend; gedämpft oder mit Ton.

    ``tone``: ``'muted'`` (Standard), ``'warning'``, ``'error'``, ``'info'``,
    ``'ready'`` (grün, gelungene Korrektur wie „Klammer ergänzt“); Farbe aus der Palette. ``set_tone()`` wechselt zur Laufzeit. Ersetzt
    ``QLabel[uiRole="muted"|"reason"|"warning"|"error"|"info"]``,
    ``#mutedHint`` und ``#slowHelpRow``.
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


# ---------------------------------------------------------------- Knöpfe

class Button(QPushButton):
    """Haupt- (``primary=True``) oder Nebenknopf, 28 px hoch.

    ``danger=True``: Nebenknopf mit Warntext für Löschen/Entfernen; nie Hauptknopf.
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
        """Hauptknopf in der Hinweisfarbe hervorheben (z. B. „Suche aktualisieren“).

        Nur für ``primary=True``; Ersatz für ``QPushButton#searchButton[dirty="true"]``.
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
    """Textverweis (unterstrichen, Akzentfarbe); Signal ``clicked``.

    Für Sprünge an eine andere Stelle der App („Programme und Updates“),
    nicht für Aktionen; Aktionen sind ``Button``.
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
    """Wort mit Auswahlmenü (Entwurf 0446): fett, kursiv, gepunktet unterstrichen, mit ▾.

    Klick, Leertaste oder Eingabe öffnet ``menu`` unter dem Wort; vorher kommt
    ``menu_requested`` (zum Füllen bei Bedarf). Für Vorschläge zu einem Wort,
    nicht für Sprünge (``Link``) oder Aktionen (``Button``).

    ``strong=False`` (oder ``set_strong``): normal statt fett und kursiv, z. B.
    ein korrigiertes oder angebotenes Wort (Entwurf 0452). ``set_extra('+2')``
    hängt eine kleine Marke an (zusätzlich gesuchte Begriffe), leer entfernt sie.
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
    """Symbolknopf 28 × 28 mit Liniensymbol 16 px. Beschriftung ist Pflicht."""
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
        # Mausklick gibt keinen Fokus: sonst bleibt ein abgeschalteter Knopf
        # sichtbar hinterlegt und wirkt eingeschaltet (Sichtung 0.39.6).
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
                    # Gesperrt zeigt nie „an“: sonst volle Akzentfläche mit
                    # unsichtbarem Symbol (Sichtung 0.39.7, Titelseite einzeln).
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
    """Verbundene Knöpfe; genau einer aktiv und gefüllt.

    Optionen als Text oder ``(Text, Wert)``. Schnittstelle wie ``QComboBox``
    (``currentIndex``, ``currentData``, ``findData`` …), damit Fenster sie ohne
    Umbau der Logik einsetzen können.

    Symbolsegmente: ``icons={Wert: (Symbolname, Beschriftung)}``. Ein Segment
    ohne Text wird 28 px breit; die Beschriftung wird Tooltip und Vorlesetext.
    Das Symbol wechselt im aktiven Segment auf ``on_accent``.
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
        """Beschriftung ändern; Breite folgt dem neuen Text."""
        option = self.options[index]
        options = list(self.options)
        options[index] = (text, option[1]) if isinstance(option, tuple) else text
        if not isinstance(option, tuple):
            # Wert bleibt der alte Text, damit findData weiter trifft.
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
        # Das aktive Segment ist fett; Breite nach fetter Schrift, sonst wird es abgeschnitten.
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


# ---------------------------------------------------------------- Zustand

class StatusDot(QWidget):
    """Farbiger Punkt 8 px; Farbe aus dem Zustand (``tokens.STATES``)."""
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
    """Einzeilige Beschriftung, die bei Platzmangel mit „…“ endet; voller Text
    als Tooltip. Für Zusatzangaben neben Status und in Kopfzeilen (Prüfung
    0.40.0: „Wörterbuch geladen, Stand …“ wurde hart abgeschnitten).

    ``tone`` (wie ``Hint``: ``'muted'``, ``'warning'``, ``'error'``, ``'info'``)
    färbt den Text, z. B. gedämpft für den Zustand rechts in der Fußzeile
    (Runde L); ohne ``tone`` normale Schrift. ``set_tone()`` wechselt."""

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
        """Natürliche Breite samt Spielraum: In dieser Breite endet der Text nie mit „…“."""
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
        """Spielraum gegen Abweichungen zwischen Messung und Zeichnung (Windows mit Skalierung:
        gezeichneter Text breiter als gemessen, das „…“ fiel rechts heraus; Bild 10.12.)."""
        return 1 + advance * 0.02

    def is_elided(self):
        advance = self._metrics().horizontalAdvance(self.text())
        return advance > self.contentsRect().width() - self._reserve(advance)

    def shown_text(self):
        """Sichtbarer Text: ganz oder gekürzt mit „…“ am Ende."""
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
        # „…“ steht immer rechtsbündig am Rand; der Text davor wird davor abgeschnitten. So bleibt
        # es sichtbar, auch wenn die Zeichnung breiter ausfällt als die Messung.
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
    """Farbiger Punkt, Zustandswort fett, Detail gedämpft („Angemeldet“ · „als Erika“)."""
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
        """Detail in Zustandsfarbe (``'ready'``, ``'warning'``, ``'error'`` …) statt gedämpft.

        Das Detail ist reiner Text (``ElidedLabel``); Farbe nie über HTML setzen.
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
    """Kästchenzeile für ``CheckMenu``: für Qt ein gewöhnlicher Eintrag (kein
    natives Häkchen, keine Häkchen-Spalte, kein eigener Stil nötig), für Python
    ankreuzbar (``isCheckable``, ``isChecked``, ``setChecked``, ``check_toggled``).

    Hintergrund: Windows ersetzt bei angehakten Einträgen das Kästchen-Symbol
    durch ✓ (0460e); ein Stylesheet je Menü kostete beim Anlegen bis 1,8 s
    (Protokoll 30.11.), ein eigener Proxy-Stil führte unter Windows zu einer
    Zugriffsverletzung beim Öffnen (0460f, Laborversuch checkmenu_probe)."""
    check_toggled = Signal(bool)

    def __init__(self, text, parent, group=None):
        super().__init__(text, parent)
        self._on = False
        self.group = group  # Auswahlgruppe (rund, genau eine an) oder None (Kästchen)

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
    """Menü mit Kästchen, das beim Anhaken offen bleibt (Entwurf suchwoerter-0452).

    ``add_check(text, key, checked=False, note='')`` legt eine Kästchenzeile an;
    Klick oder Leertaste schalten um, ohne das Menü zu schließen. Enter oder
    Doppelklick auf eine Kästchenzeile wählt nur diese (alle anderen aus) und
    schließt. Beim Schließen sendet ``committed(dict)`` den Stand ``{key: bool}``,
    aber nur wenn er sich seit dem Öffnen geändert hat. Gewöhnliche Aktionen
    (``addAction``) schließen wie üblich::

        menu = CheckMenu()
        menu.addSection('Suche für „rechung“')
        menu.add_check('rechung', 'typed', checked=True, note='getippt')
        menu.add_caption('Beleg, Quittung')   # Bedeutungsgruppe, nicht wählbar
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
        # Kästchen als Symbol (_paint_box); die Zeilen sind für Qt nicht
        # ankreuzbar, damit Windows kein eigenes Häkchen zeichnet (_CheckAction).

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
        """Runder Auswahlknopf (Entwurf suchwoerter-0452e, „Gemeint“): genau einer je
        ``group`` ist an. Klick, Leertaste oder Enter wählen ihn; ein gewählter Knopf
        geht durch Klick nicht aus. Klick und Leertaste lassen das Menü offen und
        senden sofort ``choice_changed(group, key)``; Enter wählt und schließt.
        Klick, Leertaste oder Enter auf den schon gewählten Knopf senden
        ``choice_confirmed(group, key)`` (bewusst bestätigt, z. B. ein vorgewähltes
        „wie getippt“; Runde S-c3)."""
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
        """Schlüssel des gewählten Knopfs der Gruppe oder ``None``."""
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
        """Alles nach ``anchor`` ersetzen, auch bei offenem Menü (z. B. ähnliche Begriffe
        nach einem Wechsel unter „Gemeint“): entfernt die folgenden Einträge, ruft
        ``fill(menu)`` auf und passt die Größe an. Kästchen danach zählen neu."""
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
        """Kästchen als Symbol, selbst gezeichnet: Windows 11 zeichnet
        ``PE_IndicatorCheckBox`` in ein Bild ohne Fläche, angehakt erscheint dann
        nur ✓ ohne Kästchen (Testlauf 0460f2)."""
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
        # Gesperrte Einträge grau statt Akzent (wie ``CheckBox``).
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
        """Abschnittsüberschrift, die auf jedem Stil sichtbar ist (Windows zeigt
        ``QMenu.addSection`` nur als Trennlinie): Trennlinie (außer ganz oben)
        und halbfette Überschrift, nicht wählbar."""
        if self.actions():
            self.addSeparator()
        return self.add_caption(text, heading=True)

    def add_caption(self, text, *, heading=False):
        """Kleine graue Unterüberschrift innerhalb eines Abschnitts (z. B. eine
        Bedeutungsgruppe), nicht wählbar, von der Tastatur übersprungen."""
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
        """Eintrag „Weitere …“, der das Menü offen lässt: Klick oder Enter ruft
        ``fill(menu)`` auf; neue Einträge (``add_caption``/``add_check``)
        erscheinen an seiner Stelle, der Eintrag selbst verschwindet."""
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
        """Nur dieses Kästchen an (andere Kästchen aus), Auswahlknöpfe bleiben; schließt."""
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
    """Infozeile (``StatusLine``, ``Hint`` …) als Menüeintrag mit fester Mindestbreite.

    Ein ``QMenu`` richtet sich nach den gemeldeten Breiten; umbrechende Texte
    melden zu wenig, das Detail einer ``StatusLine`` wird sonst gekürzt. Die
    Zeile bekommt ``MENU_INFO_WIDTH``, Ränder wie Menüeinträge, das Detail einer
    ``StatusLine`` bleibt ungekürzt, umbrechender Text bricht erst an dieser Breite.
    Gibt die ``QWidgetAction`` zurück.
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
    # Nur der übergebene Text selbst bricht an der Zeilenbreite um; Bild- oder
    # Symbolfelder (QLabel mit Pixmap, z. B. Kontopunkt) und Teile einer
    # zusammengesetzten Zeile behalten ihre natürliche Breite.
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
    """Pille 20 px, optional mit Entfernen-Symbol (kein Textzeichen ✕)."""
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


# ---------------------------------------------------------------- Pfade

def wrap_path(value, metrics, width):
    """Zeilen, umbrochen nach ``\\ / _``, Leerzeichen und Bindestrich; zu lange Stücke werden hart geteilt."""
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
    """Laufwerk/erster Ordner und Dateiname bleiben, die Mitte wird gekürzt."""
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
    """Pfad, mittig gekürzt mit Tooltip (``wrap=False``) oder vollständig umbrochen an ``\\ / _``.

    Text ist markierbar; Kopieren liefert immer den unveränderten Pfad.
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
            # Layouts fragen heightForWidth teils mit der Zellbreite statt der
            # begrenzten Widgetbreite; die tatsächliche Breite entscheidet.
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
    """Hinterlegte Beispielzeile „Beispiel: Rechnung.pdf → Rechnung_OCR.pdf“."""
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


# ---------------------------------------------------------------- Eingaben

def _spin_buttons(selector):
    # Ohne diese Regel legt Qt bei NoButtons plus Stylesheet die Eingabezeile
    # 1 px breit an; der Wert ist dann unsichtbar (Regressionstest vorhanden).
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
    """Eingabefeld 28 px."""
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
    """Zahlenfeld 90 px ohne Pfeile; Mausrad nur mit Fokus.

    ``grouped=True`` zeigt Tausendertrennzeichen nach der Region
    (``QLocale``; deutsch „10.000“), für Mengen wie Treffer oder MB; nicht für
    Kennzahlen wie Ports oder Jahre."""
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
    """Größengrenze in MB (90 px). ``unlimited=True`` erlaubt über dem
    Höchstwert den Eintrag „unbegrenzt“ (``limit()`` liefert dann ``None``).
    ``set_ceiling(mb)`` begrenzt den Höchstwert von außen, z. B. auf den Wert
    eines anderen Felds (``cap_by``); ein höherer Wert wird dabei gesenkt."""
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
        """MB als ``int``; ``None`` für „unbegrenzt“."""
        value = self.value()
        return None if self._is_unlimited_value(value) else value

    def set_limit(self, value):
        """``None`` setzt „unbegrenzt“ (nur mit ``unlimited=True``)."""
        if value is None:
            if not self._unlimited:
                raise ValueError('This field has no unlimited value.')
            value = self._maximum + 1
        self.setValue(max(0, min(int(value), self.maximum())))

    def set_ceiling(self, ceiling):
        """Höchstwert von außen; ``None`` hebt die Grenze auf."""
        self._ceiling = None if ceiling is None else max(0, int(ceiling))
        top = self._maximum + (1 if self._unlimited else 0)
        self.setMaximum(top if self._ceiling is None else min(self._ceiling, self._maximum))
        self.lineEdit().setText(self.textFromValue(self.value()))

    def cap_by(self, other):
        """Dieses Feld nie über ``other`` (Sperre: Vorschau nicht über Öffnen)."""
        follow = lambda: self.set_ceiling(other.limit())
        other.limit_changed.connect(follow)
        follow()
        return self


class InfoMark(QWidget):
    """Info-Symbol 14 px, gedämpft, zeigt seinen Tooltip beim Überfahren.
    Für Bezeichnungen, deren Erklärung nicht in eine Zeile passt."""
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
    """Dateigröße mit wählbarer Einheit (KB, MB, GB; Zehnerpotenzen wie die
    Größenspalte). Wert in Bytes, 0 = keine Angabe. Standard-Einheit MB
    (Sichtung 0.39.8). Signal ``changed`` bei Wert- oder Einheitenwechsel; die
    Einheit rechnet den Wert nicht um, sie gilt für die eingegebene Zahl."""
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
        """Wert in Bytes. Nach ``set_bytes`` genau der gesetzte Wert, bis der
        Nutzer Zahl oder Einheit ändert (verlustfreier Rundlauf, auch wenn die
        Anzeige mit zwei Nachkommastellen rundet)."""
        if self._exact is not None:
            return self._exact
        return round(self.amount.value() * self.unit.currentData())

    def set_bytes(self, value):
        """Wert setzen, ohne ``changed`` auszulösen. Gewählt wird die größte
        Einheit, in der die Zahl lesbar (0,01 bis 9999) und mit zwei
        Nachkommastellen genau ist; bei 0 bleibt die Einheit."""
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
        """Lesbare Angabe für Zusammenfassungen, z. B. „1,5 MB“."""
        return f'{self.amount.textFromValue(self.amount.value())} {self.unit.currentText()}' if self.bytes() else ''


class Choice(QComboBox):
    """Auswahlliste 28 px; Einträge als Text oder ``(Text, Wert)``."""
    def __init__(self, options=(), parent=None, *, editable=False, placeholder=''):
        super().__init__(parent)
        for option in options:
            text, value = option if isinstance(option, tuple) else (option, option)
            self.addItem(text, value)
        if editable:
            # Eigene Eingabe plus Vorschläge (z. B. Adresse der NAS). Neue
            # Eingaben landen nicht in der Liste; ``currentText()`` liest sie.
            self.setEditable(True)
            self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            self.lineEdit().setPlaceholderText(placeholder)
        self.setFixedHeight(tokens.HEIGHT_CONTROL)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        styled(self, 'choice')


    def set_option_enabled(self, value, enabled, note=''):
        """Eintrag sperren oder freigeben; ``note`` steht gesperrt hinter dem
        Text (z. B. ``'Z:'`` → ``'Z: belegt (home, getrennt)'``) und als Tooltip.
        Die aktuelle Auswahl springt nie auf einen gesperrten Eintrag."""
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
        # Eigener Pfeil als Liniensymbol, damit hell/dunkel stimmt.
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
    """Ankreuzfeld mit Textfarbe aus den Tokens.

    Langer Text bricht um, statt die Mindestbreite des Fensters zu bestimmen
    (Prüfung 0.40.0): Mindestbreite rund zwölf Zeichen, Höhe folgt der Breite.
    ``wrap=False``: einzeilig, bei Platzmangel „…“ und voller Text im Tooltip
    (Zeilen fester Höhe, z. B. ``CheckRow``).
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
        """Halbfetter Text, z. B. Gruppenzeilen der Trefferfilter (Entwurf 0450)."""
        if bool(emphasis) != self.emphasis:
            self.emphasis = bool(emphasis)
            refresh(self)
            self.updateGeometry()

    def set_match(self, term):
        """Hebt ``term`` im Text halbfett hervor (Suchfeld einer Gruppe, Entwurf
        0450b); leer hebt nichts hervor. Nur einzeilig (``wrap=False``)."""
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
                # Gesperrt bleibt der Zustand sichtbar, aber grau statt Akzent
                # (Runde nach 0460g 5c: „Beim Programmstart verbinden“ bei Zuordnung).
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
            # Teilzustand (z. B. Filter, dessen Treffer ihren Status geändert haben):
            # gefülltes Quadrat statt Haken.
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
    """Zeile einer Auswahlliste (Trefferfilter): Kästchen mit Text und Symbol,
    Zähler rechts, Platz für den Aufklapp-Pfeil.

    Jede Zeile ist genau ``HEIGHT_CONTROL`` hoch, egal ob sie einen Pfeil hat;
    der Platz des Pfeils bleibt immer frei, damit Zähler bündig stehen.
    ``level`` rückt Unterzeilen um ``INDENT`` px je Stufe ein. Signale:
    ``toggled(bool)`` vom Kästchen, ``expanded(bool)`` vom Pfeil::

        row = CheckRow('Dokumente', count=409, expandable=True)
        row.toggled.connect(apply)
        row.expanded.connect(body.setVisible)

    ``group=True`` (oder ``set_group``) setzt den Namen halbfett für
    Gruppenzeilen; ``set_match(term)`` hebt einen Suchtreffer im Namen hervor.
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
        """Gruppenzeile (Name halbfett), z. B. „Personen“ unter „Photos“."""
        self.checkbox.set_emphasis(group)

    def set_match(self, term):
        """Suchtreffer im Namen halbfett (Suchfeld der Gruppe)."""
        self.checkbox.set_match(term)

    def set_expandable(self, expandable):
        # Platz bleibt reserviert, damit die Zähler aller Zeilen bündig stehen.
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
    """Dezimalzahl 28 px; volle Genauigkeit intern, Anzeige ohne überflüssige Nullen."""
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
    """Gemeinsames für Datum und Datum mit Uhrzeit: Kalender, eigener Pfeil."""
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
    """Datum 28 px, Anzeige ``dd.MM.yyyy``, Kalender per Klick."""
    def __init__(self, parent=None, *, display_format='dd.MM.yyyy'):
        QDateEdit.__init__(self, parent)
        self._setup(display_format)
        styled(self, 'date-field')

    def kit_style(self, p):
        return self._sheet('QDateEdit', p)


class DateTimeField(_CalendarField, QDateTimeEdit):
    """Datum mit Uhrzeit 28 px, Anzeige ``dd.MM.yyyy HH:mm:ss``."""
    def __init__(self, parent=None, *, display_format='dd.MM.yyyy HH:mm:ss'):
        QDateTimeEdit.__init__(self, parent)
        self._setup(display_format)
        styled(self, 'date-time-field')

    def kit_style(self, p):
        return self._sheet('QDateTimeEdit', p)


class Swatch(QWidget):
    """Farbfeld für Farben aus Daten (z. B. Synology-Kennzeichnungen).

    Ungültige Farben zeigen ``label_fallback``. Kein Stylesheet nötig.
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
    """Verbundene Gruppe gemischter Bedienelemente in einem Rahmen, 28 px.

    Für Werkzeugleisten: ``IconButton``, ``NumberField``, ``DecimalField``,
    ``TextField`` und Texte teilen einen Rahmen; zwischen den Teilen stehen
    Trennlinien. Ein ``str`` ist eine gedämpfte Beschriftung ohne Linie davor
    (``1 von 2``); ein ``QLabel`` ist ein Zähler mit Linie, mittig, mindestens
    44 px (``2 / 6``). Beispiel::

        ToolGroup([IconButton('chevron-left', 'Vorherige Seite'), page_field,
                   'von 2', IconButton('chevron-right', 'Nächste Seite')])
    """
    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.row = QHBoxLayout(self)
        # Der 1-px-Rahmen aus dem Stylesheet rückt den Inhalt bereits ein.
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
    """Nebenknopf mit Menü: Text und ein Pfeil, gezeichnet vom Baukasten.

    Ersetzt Texte wie „Meine Suchen ▾“; der Pfeil gehört nie in den Text.
    ``primary=True`` für einen Hauptknopf mit Menü.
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
        # +SPACE_S Spielraum: Stylesheet-Schrift und Kantenglättung, sonst „Meine Such…“.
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
    """Geteilter Knopf: Symbol und Text führen die Standardaktion aus, der Pfeil
    öffnet ein Menü mit allen Wegen (Vorlage ``vorschau-oeffnen-0400``).

    Signal ``triggered`` beim Klick auf den Hauptteil. ``set_main_enabled(False,
    grund)`` sperrt nur den Hauptteil; der Pfeil bleibt nutzbar, solange das
    Menü andere Wege enthält. ``set_compact(True)`` zeigt nur das Symbol, der
    Text bleibt Tooltip und Vorlesetext. Das Menü liefert der Aufrufer
    (dieselbe Quelle wie das Kontextmenü)::

        open_button = SplitButton('open-external', 'Öffnen', menu)
        open_button.triggered.connect(open_default)

    ``primary=True``: Hauptaktion des Bereichs in Akzentfarbe (z. B. „PDFs
    prüfen“ mit „Gründlich prüfen“ im Menü).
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

    # -- Schnittstelle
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

    # -- Stil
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
    """Knopf mit Zustandspunkt, Wort und Pfeil für ein Menü (Punkt, „Verbunden“, Pfeil).

    ``set_status(state, text)`` ändert Punktfarbe (``tokens.STATES``) und Wort;
    ``setMenu`` wie bei ``QPushButton``. Nebenknopf, 28 px.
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
    """Feste, gut sichtbare Kontoanzeige ohne Auswahl (Entwurf 0451d, Dialoge):
    Punkt in Kontofarbe, „Name · NAS“, getönte Fläche, Höhe wie Bedienelemente.

    ``set_account(name, color, nas='')``. Für eine Auswahl ``Choice`` mit
    ``icons.account_dot`` verwenden, in der Statuszeile ``AccountButton``.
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
    """Kontoanzeige für Statuszeile und Kopf: Punkt in Kontofarbe, Name, Pfeil.

    ``set_account(name, color)`` mit Schlüssel aus ``tokens.ACCOUNT_COLORS``;
    ``set_status(state)`` zeigt einen zweiten, kleinen Zustandspunkt hinter
    dem Namen, solange der Zustand nicht ``ready`` ist (abgemeldet, Fehler).
    Menü wie ``StatusButton`` über ``setMenu`` (Kontowechsel, Anmelden).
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
        # Der Text ist der Kontoname; ``text`` wird hier nicht übernommen.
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
    """Auswahl einer Kontofarbe: runde Felder nebeneinander, eines gewählt.

    Werte sind Schlüssel aus ``tokens.ACCOUNT_COLORS`` (``value()``,
    ``set_value(key)``, Signal ``changed(str)``). Pfeiltasten wechseln, Leertaste
    wählt; Tooltip und Name je Feld nennen die Farbe. ``taken`` markiert
    Farben anderer Konten gedämpft, bleibt aber wählbar.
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
    """Bewertung in Sternen (Synology Photos ``rating`` 0 bis 5), anzeigen oder wählen.

    ``Rating(value, editable=False)``; ``value()``, ``set_value(n)``, Signal
    ``changed(int)``. Gefüllte Sterne in ``warning``, leere als Umriss in
    ``muted``; gezeichnet, keine Textsymbole. Wählbar: Klick setzt, Klick auf
    den gewählten Stern setzt 0, Maus zeigt die Vorschau, Pfeiltasten und
    Ziffern 0 bis 5. Name für Hilfsmittel: „Bewertung: n von 5“.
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
        """Fünfzackiger Stern im Rechteck (auch für Delegates)."""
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


# ---------------------------------------------------------------- Suchfeld und Wortzeile (Entwurf 0452c)

WORD_PATTERN = r'"[^"]*"|[^\s()]+'
WORD_SEPARATORS = ' \t,;()'


def _wavy(painter, left, right, base, color):
    """Wellenlinie wie bei Rechtschreibprüfungen (Amplitude 1,5 px, Periode 4 px)."""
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
    """Suchfeld mit Markierungen je Wort (Entwurf 0452c).

    ``set_marks([(start, end), …])`` unterstreicht Wörter wellig in Warnfarbe
    (Tippfehler, der eine Wahl braucht). Eine Markierung gilt nur, solange der
    Text an der Stelle unverändert ist; danach wird sie nicht mehr gezeichnet.

    ``word_finished(start, end, text)`` kommt, sobald ein Wort fertig ist: nach
    einem Trennzeichen (Leerzeichen, Komma, Klammer …) für das Wort davor, und
    für das Wort am Cursor nach ``PAUSE_MS`` ohne Eingabe. Je Wort und Text nur
    einmal, bis sich das Wort ändert oder der Text an der Stelle wechselt (auch
    über ``setText``/``clear``); ``reset_words()`` vergisst alle gemeldeten
    Wörter. ``word_at(position)`` liefert
    ``(start, end)`` des Worts an einer Textposition (Phrasen in Anführungszeichen
    als ein Wort).

    ``word_menu_provider(start, end)`` (optional) gibt beim Rechtsklick auf ein
    Wort ein Menü zurück, z. B. ``CheckMenu``; darunter hängt das Feld die
    üblichen Bearbeiten-Einträge. Ohne Menü erscheint nur das Bearbeiten-Menü.
    ``extend_context_menu(menu)`` lässt Unterklassen eigene Einträge in das
    Bearbeiten-Menü setzen.

    Weitere Markierungsarten (Auftrag 44 O2), unabhängig von ``set_marks``:
    ``set_highlights(kind, ranges)`` mit ``kind`` aus ``HIGHLIGHT_KINDS``:
    ``error`` (Wellenlinie in Fehlerfarbe: Fehlerbereich eines Ausdrucks),
    ``pair`` (Zeichen farbig hinterlegt: Klammer- oder Anführungszeichenpaar am
    Cursor), ``operator`` (Hauptfarbe hinterlegt und durchgehend unterstrichen:
    alte Schreibweise eines Operators), ``placeholder`` (gedämpft hinterlegt,
    gestrichelt umrandet: Platzhalter wie ``Wort1``). Leere Liste löscht die Art.
    Wie bei ``set_marks`` gilt jede Markierung nur, solange der Text an der Stelle
    unverändert ist. ``highlights(kind)`` liefert die gültigen Bereiche,
    ``highlight_at(point)`` die Arten an einer Stelle. Bereiche zählen Zeichen
    des Python-Texts (wie ``set_marks``), nicht UTF-16-Einheiten.
    Art ``function`` (Auftrag 44 Nacharbeit): Funktionsname wie ``ODER`` fett in
    der Farbe ``warning`` (Entwurf 0500d, Bild 1). Qt setzt den Text dafür selbst
    fett; Cursor, Auswahl und Klick stimmen mit der breiteren Schrift überein.

    Schwebendes Kästchen am Cursor (Auftrag 44 Nacharbeit, Entwurf 0500d Bild 11,
    12): liegt über dem Inhalt unter dem Feld und ändert kein Layout.
    ``set_hint(html, anchor=None)`` zeigt einen Hinweis (Rich Text, z. B.
    ``ODER(Wort1; <b>[Wort2]</b>; …)``) an der Textstelle ``anchor`` (Standard:
    Cursor); leerer Text blendet ihn aus. ``set_completions(namen, start, end,
    suffix='')`` zeigt eine Liste zum angefangenen Wort ``start:end``; ↑ ↓ wählen,
    Enter, Tab oder Klick setzen ``name + suffix`` an die Stelle des Wortes (als
    Bearbeitung, Strg+Z wirkt) und senden ``completion_chosen(name)``; leere Liste
    blendet sie aus. Die Liste gilt nur, solange das Wort an der Stelle gleich ist.
    Esc schließt das Kästchen bis zur nächsten Änderung des Textes. Es erscheint nur,
    solange das Feld den Fokus hat (``popup_needs_focus = False`` zeigt es auch
    ohne, etwa in der Galerie); beim Zurückkehren erscheint es wieder.
    ``refresh_popup()`` bestimmt die Lage neu, wenn sich ein Vorfahr verschiebt
    (z. B. Bildlauf), ohne dass das Feld selbst ein Ereignis bekommt.
    ``popup_state()`` liefert Sichtbarkeit, Hinweis als Klartext, Liste, gewählten
    Eintrag und Lage im Fenster für den Testlauf.

    Eingefügte Platzhalter (Auftrag 44 Nacharbeit, Runde 3): ``mark_inserted(start,
    end)`` merkt einen eingefügten Platzhalter (z. B. „Begriff“); er wandert mit
    Änderungen davor und danach und entfällt, sobald jemand in ihm oder direkt
    daneben tippt. ``inserted_spans()``, ``clear_inserted()``, Signal
    ``inserted_changed``. Die Darstellung (``placeholder``, ``error``) setzt die App.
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

    # Wörter -------------------------------------------------------------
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
        # Eine Punktung gilt nur, solange ihr Wort unverändert dasteht; einmal verändert, bleibt sie
        # weg, auch wenn dasselbe Wort an derselben Stelle neu getippt wird (#249, Claude Code).
        kept = tuple(mark for mark in self._changed
                     if text[mark[0]:mark[1]] == mark[2] and self.word_at(mark[0]) == (mark[0], mark[1]))
        if kept != self._changed:
            self._changed = kept
            self.update()

    # Eingefügte Platzhalter -------------------------------------------
    def mark_inserted(self, start, end):
        """Bereich ``start:end`` (Python-Zeichen) als eingefügten Platzhalter merken (z. B. „Begriff“ aus
        „Alternative hinzufügen“). Er gilt, solange er unverändert an seiner Stelle steht: Änderungen davor
        oder danach verschieben ihn, eine Änderung in ihm oder direkt daneben verwirft ihn."""
        start, end = int(start), int(end)
        text = self.text()
        if not 0 <= start < end <= len(text):
            return
        self._inserted_text = text
        kept = tuple(item for item in self._inserted if item[1] <= start or item[0] >= end)
        self._inserted = tuple(sorted((*kept, (start, end, text[start:end]))))
        self.inserted_changed.emit()

    def inserted_spans(self):
        """Eingefügte Platzhalter, die unverändert an ihrer Stelle stehen, als ``[(start, end), …]``."""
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
        """Vergessen, welche Wörter schon gemeldet wurden; danach meldet das Feld alle neu."""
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
        """Alle Wörter als fertig melden (z. B. bei Enter oder beim Laden einer Suche)."""
        self._pause.stop()
        for span in self.words():
            self._emit_finished(*span)

    # Markierungen -------------------------------------------------------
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
        """Markierungsart ``kind`` (siehe ``HIGHLIGHT_KINDS``) für ``[(start, end), …]`` setzen."""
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
        """Funktionsnamen fett und farbig über die Formate der Textzeile setzen (Weg der
        Eingabemethoden: ``QInputMethodEvent`` ohne Text, nur mit ``TextFormat``). Ändert weder
        Text noch Cursor, Auswahl oder Rückgängig-Liste und sendet kein Signal."""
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
            return  # Aufruf aus ``TextField.__init__`` vor dem eigenen Aufbau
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

    # Ersetzen (Entwurf 0452e) -------------------------------------------
    def _gui_thread(self, name):
        """Änderungen nur im GUI-Thread: aus einem anderen Thread greifen sie während
        ``paintEvent`` zu und enden unter Windows in einer Zugriffsverletzung (Labor
        suchwoerter_probe, 01.12.). Ergebnisse aus Hintergrund-Threads über ein Signal
        an ein QObject im GUI-Thread zustellen."""
        from PySide6.QtCore import QThread
        if QThread.currentThread() != self.thread():
            raise RuntimeError(f'SearchField.{name} must be called in the GUI thread')

    def replace_word(self, start, end, text, typed=None):
        """Wort ``start:end`` durch ``text`` ersetzen wie eine Bearbeitung: Strg+Z
        nimmt es zurück, der Cursor bleibt an seiner Stelle im Text, das Wort gilt als
        fertig (kein erneutes ``word_finished``). Rücktaste als nächste Taste stellt
        ``typed`` (Standard: das bisherige Wort) wieder her und sendet
        ``replacement_reverted``. Sendet ``word_replaced(start, neues_ende, text, typed)``
        und gibt ``(start, neues_ende)`` zurück. Markierungen setzt die App neu
        (``set_changed_marks``)."""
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
        """Wo steht ``word`` jetzt? Eine Prüfung meldet sich verspätet; inzwischen können
        Ersetzungen oder Eingaben davor das Wort verschoben haben. Liefert die Spanne des
        gleichen Wortes, die ``start`` am nächsten liegt, oder ``None``."""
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
        """Ersetzte Wörter fein gepunktet unterstreichen: ``[(start, end, getippt), …]``;
        gilt nur, solange der Text dort gleich bleibt. Tooltip ``changed_tip``."""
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
            event.accept()  # Esc, Enter, Pfeile gehören bei offenem Kästchen dem Feld, nicht Kürzeln
            return True
        if kind == QEvent.Type.KeyPress and self._popup_key(event):
            # vor ``keyPressEvent``: Unterklassen (Verlauf mit Pfeil nach unten, Abbrechen mit Esc) und
            # der Fokuswechsel mit Tab kommen bei offenem Kästchen nicht zum Zug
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
        """Breite des Textes bis ``position``; Funktionsnamen (``function``) zählen fett."""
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
        """x-Position (Widget-Koordinaten) vor dem Zeichen ``position``."""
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

    # Schwebendes Kästchen ----------------------------------------------
    def set_hint(self, html, anchor=None):
        """Hinweis im Kästchen (Rich Text); ``anchor`` Textstelle für die Lage, sonst Cursor."""
        self._gui_thread('set_hint')
        html = html or ''
        if (html, anchor) == (self._hint, self._hint_anchor):
            return
        self._hint, self._hint_anchor = html, anchor
        self._update_popup()

    def hint(self):
        return self._hint

    def set_completions(self, names, start=0, end=0, suffix=''):
        """Liste zum angefangenen Wort ``start:end``; leere Liste blendet sie aus."""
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
        """Eintrag ``index`` (Standard: gewählter) an die Stelle des Wortes setzen."""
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
        """Kästchen schließen, bis sich der Text ändert (Esc)."""
        self._popup_dismissed = True
        self._update_popup()

    def popup(self):
        return self._popup if self._popup_alive() else None

    def popup_state(self):
        """Zustand für den Testlauf: sichtbar, Hinweis (Klartext), Liste, gewählt, Lage im Fenster."""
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
        """Taste für das Kästchen? ``check`` nur prüfen (ShortcutOverride), sonst ausführen."""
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
        """Das Kästchen gehört dem Fenster; beim Schließen kann Qt es vor dem Feld löschen."""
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
        # weggescrollt oder verdeckt: kein Kästchen (es läge sonst über fremden Bereichen des Fensters)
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
        # Text im Kästchen beginnt an der Textstelle; nie links vom Feld und nie rechts aus dem Feld.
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
        """Solange das Kästchen sichtbar ist: Verschieben und Größenänderung der Vorfahren bis zum
        Fenster beobachten. Verschiebt sich das Feld im Fenster (Maximieren, Bildlauf, Trennleiste),
        bekommt immer einer davon ein Ereignis, das Feld selbst oft nicht (Bild 10.12.)."""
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
        """Lage des Kästchens neu bestimmen (Bildlauf oder Verschieben eines Vorfahren)."""
        self._update_popup()

    def _python_cursor(self):
        units = self.cursorPosition()
        return len(self.text().encode('utf-16-le')[:units * 2].decode('utf-16-le', errors='ignore'))

    # Kontextmenü --------------------------------------------------------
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
    """Wort in ``WordLine``: Art ``plain``, ``typo``, ``choice`` oder ``changed``."""

    def __init__(self, item, parent=None):
        self.kind = item.get('kind', 'plain')
        self.key = item.get('key', item['text'])
        super().__init__(item['text'], parent, strong=False)
        self._extra = item.get('extra', '')
        self.setProperty('searchWord', self.key)
        self.setToolTip(item.get('tooltip', ''))
        self.kit_refresh()

    def set_item(self, item):
        """Runde A (7b): Wort wiederverwenden; den Rich-Text nur neu setzen, wenn sich Text, Art oder Marke
        ändern. Das Menü bleibt: Die Zeile wird auch bei offenem Menü neu aufgebaut, und wer
        ``menu_requested`` bedient, ersetzt es beim nächsten Öffnen."""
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
        line = ''  # gepunktete Linie zeichnet paintEvent (Rich-Text kennt keine)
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
    """Nicht klickbares Stück einer Formel in ``WordLine`` (``ODER(``, ``,``, ``)``), in Textfarbe."""

    def kit_style(self, p):
        return f'QLabel{{color:{p.text};background:transparent;}}'


class _FunctionPart(_SyntaxPart):
    """Funktionsname in ``WordLine`` (``kind='function'``): fett in Textfarbe; ein „(“ am Ende normal."""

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
    """Meldung in ``WordLine``: ``notice`` grün (z. B. „Klammer ergänzt“), ``error`` rot."""
    TONE = {'notice': 'ready', 'error': 'error'}

    def __init__(self, parent=None):
        super().__init__('', parent, tone='error')
        font(self, tokens.FONT_SMALL)
        self.kind = 'error'

    def set_kind(self, kind):
        self.kind = kind
        self.set_tone(self.TONE[kind])


class _FieldPopup(QWidget):
    """Schwebendes Kästchen eines ``SearchField``: Hinweis oben, darunter die Liste.

    Liegt als Kind des Fensters über dem Inhalt (kein Layout, keine Verschiebung); ohne
    eigenes Fenster des Feldes als randloses Fenster. Nimmt nie den Fokus; Tastatur und
    Inhalt steuert das Feld, ein Klick auf eine Zeile setzt den Eintrag ein."""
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
        # Farbe aus der Palette des Feldes: Das Kästchen hängt am Fenster und erbt ein Thema eines
        # Teilbaums nicht (Galerie auf Windows: dunkler Text auf dunkler Fläche, Bild 10.12.).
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
    """Zeile „Gesucht wird:“ (Entwurf 0452c): klickbare Wörter, dahinter gedämpfter Rest.

    ``set_words([{'text', 'key', 'kind', 'extra', 'tooltip'}, …])`` legt die Wörter
    an; ``kind``: ``plain`` (wie getippt), ``typo`` (Tippfehler mit Wahl, Warnfarbe,
    Wellenlinie, ▾), ``choice`` (Korrektur oder Zusatzbegriffe, gepunktet, ▾,
    Marke ``extra`` wie „+1“), ``changed`` (von Hand geändert, Textfarbe,
    gepunktet, ▾). ``link(key)`` gibt das Wort zurück (``ChoiceLink``: ``set_menu``,
    ``menu_requested``); ``menu_requested(key)`` kommt zusätzlich hier.

    Formeln (Auftrag 44 O2): ``kind='syntax'`` ist ein nicht klickbares Stück in
    Textfarbe, etwa ``ODER(``, ``;`` oder ``)``; es hat keinen ``key``. Nach einem
    Stück auf „(“ und vor einem Stück auf „,“, „;“ oder „)“ steht kein Abstand;
    ``full_text()`` setzt die Abstände genauso.
    ``separator`` (Standard ``'·'``) steht automatisch zwischen zwei Einträgen;
    ``set_separator(None)`` schaltet das ab, dann setzt der Aufrufer die
    Trennzeichen selbst als ``syntax``. Vor und nach einem ``syntax``-Stück steht
    nie ein automatisches Trennzeichen.

    ``set_max_lines(n)`` begrenzt die Zeile auf ``n`` Zeilen (Standard: keine
    Grenze). Passt nicht alles, endet die letzte Zeile mit einem sichtbaren „…“;
    dessen Tooltip und der Tooltip der Zeile zeigen den ganzen Text
    (``set_full_text(text)``, sonst die Einträge hintereinander). ``elided()``
    sagt, ob gekürzt ist; ``visible_items()`` liefert die sichtbaren Einträge
    (Text und Art) für Messungen.

    Funktionen und Meldungen (Auftrag 44 Nacharbeit, Entwurf 0500d): ``kind='function'``
    ist der Name einer Funktion (``ODER``), fett in Textfarbe, nicht klickbar; ein „(“
    am Ende des Textes steht normal dahinter. Ein ``syntax``-Stück „(“ direkt nach
    einer Funktion steht ohne Abstand. ``kind='notice'`` (grün, z. B. „Klammer
    ergänzt“) und ``kind='error'`` (rot, Fehlermeldung statt Formel) sind Meldungen
    in kleiner Schrift mit etwas mehr Abstand; eine Meldung, die nicht in eine Zeile
    passt, endet mit „…“ (ganzer Text im Tooltip). Meldungen am Ende bleiben auch bei
    gekürzter Formel sichtbar: Sie stehen hinter deren „…“. Vor und nach Funktionen
    und Meldungen steht nie ein automatisches Trennzeichen.

    ``set_tooltip(text)`` (Runde 3): fester Tooltip der Zeile, z. B. der volle
    Umfang; gilt für Label, freie Fläche, Umfang und „…“, bei gekürzter Formel
    steht diese davor. ``tooltip()`` liefert den gezeigten Tooltip.

    ``set_scope(text)`` setzt den gedämpften Rest (Suchart, Filter, Quellen). Er
    wird bei Platzmangel als Einziges mit „…“ gekürzt (voller Text als Tooltip;
    das „…“ steht immer sichtbar am rechten Rand, ``scope_state()`` für Messungen);
    Wörter werden nie gekürzt, die Zeile bricht dann um. Ohne Wörter steht
    ``set_empty(text)``. Die Höhe ist mindestens eine Zeile, auch ohne Wörter,
    damit beim Tippen nichts springt.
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

    # Einträge -----------------------------------------------------------
    @classmethod
    def _part_kind(cls, item):
        kind = item.get('kind')
        if kind in cls.MESSAGE_KINDS:
            return 'message'
        return kind if kind in ('syntax', 'function') else 'link'

    def _structure(self, items):
        """Reihenfolge der Bausteine: 'link', 'syntax', 'function', 'message' und 'dot'
        (automatisches Trennzeichen, nur zwischen zwei Wörtern)."""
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
        # Runde A (7b, 0480 Schritt 18: 235 ms): vorhandene Wörter, Punkte und Formelstücke je Art der
        # Reihe nach wiederverwenden, nur Text, Art und Marke ändern; überzählige entfernen. Gleiche
        # Einträge: nichts neu anlegen und nichts setzen.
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
        """Automatisches Trennzeichen zwischen zwei Einträgen; ``None`` schaltet es ab."""
        if separator == self._separator:
            return
        self._separator = separator
        for dot in self._dots:
            dot.setText(separator or '')
        items, self._items = getattr(self, '_items', []), None
        self.set_words(items)

    def set_max_lines(self, lines):
        """Höchstens ``lines`` Zeilen; ``None`` hebt die Grenze auf."""
        self._max_lines = lines
        self._relayout()

    def set_full_text(self, text):
        """Ganzer Text für den Tooltip, wenn die Zeile gekürzt ist (sonst die Einträge hintereinander)."""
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
        """Umfang für Messungen: Text, sichtbarer Text (mit „…“ bei Kürzung), sichtbar, gekürzt,
        Lage in der Zeile, Tooltip der Zeile."""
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
        """Fester Tooltip der Zeile (Label, freie Fläche, Umfang, „…“), z. B. der volle Umfang. Ist die Formel
        gekürzt, steht sie davor. Leer: wie bisher (gekürzte Formel, versteckter Umfang am Label)."""
        self._tooltip = text or ''
        self._relayout()

    def tooltip(self):
        """Tooltip, den die Zeile gerade zeigt (für Messungen)."""
        return self.toolTip() or self.label.toolTip()

    def set_empty(self, text):
        self.empty.setText(text)
        self.empty.setVisible(not self._links and bool(text))
        self._relayout()

    # Anordnung ----------------------------------------------------------
    TIGHT_BEFORE = (',', ';', ')')

    @classmethod
    def _tight(cls, previous, current):
        """Kein Abstand nach einem ``syntax``- oder ``function``-Stück auf „(“, vor einem ``syntax``-Stück
        auf „,“, „;“ oder „)“ und zwischen einer Funktion und einem folgenden „(“."""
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
        tight = 0  # syntax-Stücke stehen ohne Abstand an ihrem Nachbarn (``ODER(`` Wort ``;``)
        line = self._line
        limit = self._max_lines
        sequence = [(self.label, 'label')]
        if not self._links and not self._parts:
            if self.empty.isVisibleTo(self):
                sequence.append((self.empty, 'empty'))
        parts = list(zip(self._parts, self._kinds))
        # Meldungen am Ende („Klammer ergänzt“) bleiben bei gekürzter Formel hinter dem „…“ sichtbar.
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
                    w = min(w, width)  # zu lange Meldung: eine Zeile breit, endet mit „…“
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
            # auf der letzten Zeile Platz für „…“ und die Meldungen dahinter schaffen
            while keep and keep[-1][5] == limit - 1 and \
                    keep[-1][2] + keep[-1][4] + gap + more_w + min(tail_w, width // 2) > width:
                keep.pop()
            while keep and keep[-1][1] == 'dot':
                keep.pop()
            last = keep[-1] if keep else None
            more_x = (last[2] + last[4] + gap) if last else 0
            more_y = (limit - 1) * line
            shown = {id(entry[0]) for entry in keep}
            # Meldungen hinter dem „…“: in derselben Zeile, notfalls gekürzt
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
