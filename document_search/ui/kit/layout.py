"""Gliedernde Bausteine: Abschnitte, Formularzeilen, Köpfe, Trenner, Hinweise."""

from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QScrollArea, QSizePolicy, QSplitter,
                               QSplitterHandle, QVBoxLayout, QWidget)

from . import icons, tokens
from .style import font, refresh, styled
from .widgets import Button, ElidedLabel, Hint, IconButton, InfoMark


class KitTexts(QObject):
    pass


class ButtonRow(QWidget):
    """Knopfzeile: Nebenknöpfe links vom Hauptknopf, rechtsbündig; optional Grund links.

    Höchstens ein Hauptknopf je Zeile. Knöpfe und Links werden nicht gemischt.
    """
    def __init__(self, buttons=(), parent=None, *, note='', warning=''):
        super().__init__(parent)
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(tokens.SPACE_M)
        notes = QVBoxLayout()
        notes.setContentsMargins(0, 0, 0, 0)
        notes.setSpacing(tokens.SPACE_XS)
        self.note = Hint(note, self, wrap=True)
        self.note.setVisible(bool(note))
        # Z2 (Entwurf 0550, Zustand C): Hinweis in Warnfarbe unter der Notiz.
        self.warning = Hint(warning, self, wrap=True, tone='warning')
        self.warning.setVisible(bool(warning))
        notes.addWidget(self.note)
        notes.addWidget(self.warning)
        self.row.addLayout(notes, 1)
        self.row.addStretch(0)
        self.buttons = []
        for button in buttons:
            self.add(button)
        styled(self, 'button-row')

    def add(self, button):
        if isinstance(button, Button) and button.primary and any(getattr(b, 'primary', False) for b in self.buttons):
            raise ValueError('A button row has at most one primary button')
        self.buttons.append(button)
        primary = [b for b in self.buttons if getattr(b, 'primary', False)]
        ordered = [b for b in self.buttons if b not in primary] + primary
        if ordered[-1] is button:
            # Already in order: taking every button out and in again only repeats the layout work.
            self.row.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
            return button
        for b in ordered:
            self.row.removeWidget(b)
        for b in ordered:
            self.row.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        return button

    def set_note(self, text):
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def set_warning(self, text):
        self.warning.setText(text)
        self.warning.setVisible(bool(text))


class CheckGroup(QWidget):
    """Kästchen mit eigenem Text nebeneinander, linksbündig (Formularwert).

    Für mehrere gleichrangige Ein/Aus-Werte in einer Formularzeile, z. B.
    „Persönlicher Bereich“ und „Freigegebener Bereich“ oder die Abschnitte
    der linken Leiste. Nicht ``ButtonRow`` verwenden: die ist rechtsbündig
    und für Knöpfe::

        group = CheckGroup([CheckBox('Tags'), CheckBox('Personen')])
        form.add_row('Abschnitte', group, help_text='…')

    ``vertical=True`` stellt die Kästchen untereinander unter einer
    Beschriftung (S-e: „Schreibweisen“ mit „im Dateinamen“ und „im Inhalt“),
    statt mehrerer Formularzeilen mit leerer Beschriftung.
    """
    def __init__(self, boxes=(), parent=None, *, vertical=False):
        super().__init__(parent)
        self.vertical = vertical
        # Untereinander höher als eine Formularzeile: Abstand oben und unten wie
        # ein einzelnes Kästchen in seiner Zeile, damit nichts an der Trennlinie
        # klebt (Einstellungen › Suche › Schreibweisen).
        self.kit_multirow = vertical
        self.row = QVBoxLayout(self) if vertical else QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(tokens.SPACE_S if vertical else tokens.SPACE_L)
        self.boxes = []
        for box in boxes:
            self.add(box)
        self.row.addStretch(1)
        self._row_margins()

    def _row_margins(self):
        if not self.vertical or not self.boxes:
            return
        box = max(widget.sizeHint().height() for widget in self.boxes)
        pad = max(0, (tokens.HEIGHT_CONTROL + tokens.SPACE_S - box) // 2)
        self.row.setContentsMargins(0, pad, 0, pad)

    def add(self, box):
        self.boxes.append(box)
        align = Qt.AlignmentFlag.AlignLeft if self.vertical else Qt.AlignmentFlag.AlignVCenter
        self.row.insertWidget(len(self.boxes) - 1, box, 0, align)
        self._row_margins()
        return box


class Section(QFrame):
    """Abschnitt mit Rahmen und Titel, so hoch wie sein Inhalt.

    ``collapsible=True`` zeigt einen Pfeil; eingeklappt steht die
    Zusammenfassung (``summary``) neben dem Titel; ``summary_always=True``
    lässt sie beim Aufklappen stehen. ``summary_wrap=True``
    stellt sie für schmale Spalten umbrechend unter den Titel.
    ``fill=True``: Abschnitt wächst mit dem Fenster (für Tabellen und Listen,
    die die verfügbare Höhe nutzen sollen); sonst so hoch wie der Inhalt.
    ``flat=True``: Gruppe innerhalb einer weißen Fläche (``ScrollPane``,
    Seitenleiste): kein Rahmen, keine eigene Fläche, Trennlinie oben.
    ``grouped=True``: Abschnitt mit Unterabschnitten (Seitenleiste „Fotos“):
    Kopf bündig wie ``flat``, keine eigene Fläche; der Inhalt
    hängt eingerückt (``SPACE_L``) an einer senkrechten Führungslinie (2 px,
    ``chip_border``). ``tinted`` ist der frühere Name und wirkt gleich.
    ``sub=True``: Unterabschnitt in einem solchen Block: kleinere Kopfzeile
    (``FONT_SMALL``, halbfett), keine Trennlinie, knappe Ränder.
    ``checkable=True``: Kästchen vor dem Titel für „alle / einige / keine“
    der Einträge darunter (Teilzustand = Rechteck, wie im Orte-Baum). Zustand
    setzt der Aufrufer mit ``set_check_state(Qt.CheckState)``; ein Klick
    sendet ``check_clicked(bool)``: leer oder Teilauswahl → True (alle wählen),
    alle → False (alle abwählen).
    ``set_badge(text)`` zeigt eine Marke (Pille) hinter dem Titel, auch
    eingeklappt; leerer Text blendet sie aus.
    """
    toggled = Signal(bool)
    check_clicked = Signal(bool)

    def __init__(self, title='', parent=None, *, collapsible=False, expanded=True, summary='', actions=(),
                 summary_wrap=False, flat=False, fill=False, grouped=False, sub=False, tinted=False,
                 checkable=False, summary_always=False):
        super().__init__(parent)
        grouped = grouped or tinted
        self.flat = flat or grouped or sub
        flat = self.flat
        self.grouped = self.tinted = grouped
        self.sub = sub
        self.collapsible = collapsible
        self.summary_wrap = summary_wrap
        self.summary_always = summary_always
        self.expanded = True
        outer = QVBoxLayout(self)
        if sub:
            outer.setContentsMargins(0, tokens.SPACE_XS, 0, tokens.SPACE_XS)
        elif flat:
            outer.setContentsMargins(0, tokens.SPACE_M, 0, tokens.SPACE_M)
        else:
            outer.setContentsMargins(tokens.SPACE_XL, tokens.SPACE_M, tokens.SPACE_XL, tokens.SPACE_L)
        outer.setSpacing(tokens.SPACE_XS if sub else tokens.SPACE_M)
        self.header = QWidget(self)
        head = QHBoxLayout(self.header)
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(tokens.SPACE_M)
        self.toggle = IconButton('chevron-down', KitTexts.tr('Expand or collapse %1').replace('%1', title), self.header, size=16 if sub else 20)
        self.toggle.setVisible(collapsible)
        self.toggle.clicked.connect(lambda: self.set_expanded(not self.expanded))
        self._leading = QHBoxLayout()
        self._leading.setContentsMargins(0, 0, 0, 0)
        self._leading.setSpacing(tokens.SPACE_M)
        self.title_label = QLabel(title, self.header)
        font(self.title_label, tokens.FONT_SMALL if sub else tokens.FONT_BODY, bold=True)
        from .widgets import Chip
        self.badge = Chip('', self.header, removable=False)
        self.badge.hide()
        # Neben dem Titel endet die Zusammenfassung bei Platzmangel mit „…“
        # (Testlauf 0440m, Schritt 216: „keine Fotos in den Treffern“ war hart
        # abgeschnitten); unter dem Titel bricht sie um.
        self.summary_label = (QLabel if summary_wrap else ElidedLabel)(summary, self.header)
        self.summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary_label.setMinimumWidth(0)
        head.addWidget(self.toggle)
        self.head_check = None
        if checkable:
            from .widgets import CheckBox
            self.head_check = CheckBox('', self.header, wrap=False)
            self.head_check.setTristate(False)
            self.head_check.setAccessibleName(KitTexts.tr('%1: select all').replace('%1', title))
            self.head_check.clicked.connect(self._check_clicked)
            head.addWidget(self.head_check)
        head.addLayout(self._leading)
        if summary_wrap:
            # Schmale Spalten: Zusammenfassung unter dem Titel, umbrechend.
            self.summary_label.setWordWrap(True)
            self.summary_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
            stack = QVBoxLayout()
            stack.setContentsMargins(0, 0, 0, 0)
            stack.setSpacing(0)
            title_row = QHBoxLayout()
            title_row.setContentsMargins(0, 0, 0, 0)
            title_row.setSpacing(tokens.SPACE_S)
            title_row.addWidget(self.title_label)
            title_row.addWidget(self.badge)
            title_row.addStretch(1)
            stack.addLayout(title_row)
            stack.addWidget(self.summary_label)
            head.addLayout(stack, 1)
            head.setAlignment(self.toggle, Qt.AlignmentFlag.AlignTop)
        else:
            head.addWidget(self.title_label)
            head.addWidget(self.badge)
            head.addWidget(self.summary_label, 1)
        self.actions = QHBoxLayout()
        self.actions.setContentsMargins(0, 0, 0, 0)
        self.actions.setSpacing(tokens.SPACE_S)
        head.addLayout(self.actions)
        self.header.setMinimumHeight(tokens.HEIGHT_CHIP + tokens.SPACE_XS if sub else tokens.HEIGHT_CONTROL)
        self.header.setVisible(bool(title) or collapsible or bool(actions))
        outer.addWidget(self.header)
        self.body = QWidget(self)
        self.content = QVBoxLayout(self.body)
        self.content.setContentsMargins(tokens.SPACE_L + 2 if grouped else 0, 0, 0, 0)
        self.content.setSpacing(tokens.SPACE_XS if (grouped or sub) else tokens.SPACE_M)
        outer.addWidget(self.body, 1 if fill else 0)
        self.fill = fill
        self.footer = None
        for action in actions:
            self.add_action(action)
        if collapsible:
            self.header.setCursor(Qt.CursorShape.PointingHandCursor)
            self.header.mouseReleaseEvent = lambda event: self.set_expanded(not self.expanded)
        self.setSizePolicy(QSizePolicy.Policy.Preferred,
                           QSizePolicy.Policy.Expanding if fill else QSizePolicy.Policy.Maximum)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        styled(self, 'section')
        self.set_summary(summary)
        self.set_expanded(expanded)

    def sizeHint(self):
        hint = super().sizeHint()
        # Bei ``Maximum`` darf der Abschnitt nicht höher werden als sein
        # Vorschlag. Bricht der Inhalt bei der tatsächlichen Breite um (z. B.
        # ``ButtonRow`` in schmalen Fenstern), gilt die Höhe für diese Breite,
        # sonst wird die zweite Zeile abgeschnitten (Teil M2, Speicherorte).
        if self.width() > 0 and self.hasHeightForWidth():
            height = self.heightForWidth(self.width())
            if height > hint.height():
                hint.setHeight(height)
        return hint

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        # Wie ``Form``: Inhalt mit umbrechenden Texten (auch fremde Widgets
        # darin) meldet seine Höhe bei Mindestbreite. Bei bekannter Breite
        # zählt die Höhe für diese Breite, sonst bleibt in Bildlaufbereichen
        # unten leerer Raum (Testlauf 0.42.1, Schritt 249).
        if self.width() > 0 and self.hasHeightForWidth():
            height = self.heightForWidth(self.width())
            if height > 0:
                hint.setHeight(min(hint.height(), height))
        return hint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.updateGeometry()

    def kit_style(self, p):
        name = type(self).__name__
        if self.sub:
            return (f'{name}{{background:transparent;border:0;border-radius:0;}}'
                    f'QLabel{{background:transparent;color:{p.text};}}')
        if self.flat:
            return (f'{name}{{background:transparent;border:0;border-top:1px solid {p.divider};border-radius:0;}}'
                    f'QLabel{{background:transparent;color:{p.text};}}')
        return (f'{name}{{background:{p.card};border:1px solid {p.border};border-radius:{tokens.RADIUS}px;}}'
                f'QLabel{{background:transparent;color:{p.text};}}')

    def kit_refresh(self):
        self.summary_label.setStyleSheet(f'color:{tokens.palette(self).muted};')

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.grouped or not self.body.isVisible():
            return
        from PySide6.QtCore import QRect
        painter = QPainter(self)
        body = self.body.geometry()
        line = QRect(body.left() + tokens.SPACE_XS, body.top(), 2, body.height())
        painter.fillRect(line, tokens.color(self, 'chip_border'))
        painter.end()

    def set_check_state(self, state):
        """Kästchen im Kopf: Qt.CheckState Checked, PartiallyChecked oder Unchecked."""
        if self.head_check is None:
            return
        self.head_check.blockSignals(True)
        self.head_check.setTristate(state == Qt.CheckState.PartiallyChecked)
        self.head_check.setCheckState(state)
        self.head_check.blockSignals(False)

    def _check_clicked(self, *_):
        # Wie im Orte-Baum: leer oder Teilauswahl → alle wählen; alle → keine.
        select = self.head_check.checkState() == Qt.CheckState.Checked
        self.set_check_state(Qt.CheckState.Checked if select else Qt.CheckState.Unchecked)
        self.check_clicked.emit(select)

    BADGE_CHARS = 28

    def set_badge(self, text):
        """Marke hinter dem Titel (z. B. Auswahl „Beispielstadt“, „3 gewählt“, „Suche: …“); leer blendet aus.

        Längere Texte als etwa ``BADGE_CHARS`` Zeichen kürzt die Marke mit „…“;
        der volle Text steht im Tooltip (Z2, eigener Suchbegriff)."""
        metrics = self.badge.label.fontMetrics()
        limit = metrics.horizontalAdvance('n') * self.BADGE_CHARS
        self.badge.label.setText(metrics.elidedText(text, Qt.TextElideMode.ElideRight, limit))
        self.badge.setVisible(bool(text))
        self.badge.setToolTip(text)

    def add(self, widget, stretch=0):
        self.content.addWidget(widget, stretch)
        return widget

    def add_layout(self, layout):
        self.content.addLayout(layout)
        return layout

    def add_action(self, widget):
        self.actions.addWidget(widget)
        self.header.setVisible(True)
        return widget

    def set_footer(self, buttons, *, note='', warning=''):
        """Knopfzeile unten im Abschnitt; ``warning`` steht in Warnfarbe unter ``note``."""
        if self.footer is not None:
            self.footer.setParent(None)
        self.footer = ButtonRow(buttons, self.body, note=note, warning=warning)
        self.content.addWidget(self.footer)
        return self.footer

    def set_title(self, title):
        self.title_label.setText(title)
        self.toggle.setAccessibleName(KitTexts.tr('Expand or collapse %1').replace('%1', title))

    def set_summary(self, summary):
        # Testlauf 0500b: Die App setzt die Zusammenfassung nach jeder Seite neu;
        # unveränderter Text löst weder Tooltip noch Sichtbarkeit noch Layout aus.
        if summary == getattr(self, 'summary_text', None) and self.summary_label.text() == summary:
            return
        self.summary_text = summary
        self.summary_label.setText(summary)
        self.summary_label.setToolTip(summary)
        self._summary_visibility()

    def _summary_visibility(self):
        self.summary_label.setVisible(bool(self.summary_text) and (self.summary_always or not self.expanded or not self.collapsible))

    def set_expanded(self, expanded):
        expanded = bool(expanded) or not self.collapsible
        changed = expanded != self.expanded
        self.expanded = expanded
        self.body.setVisible(expanded)
        self.toggle.set_icon('chevron-down' if expanded else 'chevron-right')
        self._summary_visibility()
        if changed:
            self.toggled.emit(expanded)


class ScrollPane(QScrollArea):
    """Weiße Fläche mit Bildlauf für Seitenleisten und Detailbereiche.

    Ohne Rahmen; Inhalt in Kartenfarbe, Gruppen darin als
    ``Section(flat=True)``. Waagerecht kein Bildlauf; der Inhalt bricht um.

    ``surface='window'``: Fläche in Fensterfarbe statt Kartenfarbe, für
    Seiten mit Abschnitten darauf (Einstellungsseiten, Einrichtung).
    ``surface='pdf_canvas'``: dunkle Fläche hinter Seiten und Bildern
    (Bild- und PDF-Vorschau).
    ``horizontal=True``: Inhalt ist absichtlich breiter (Bildvorschau, breite
    Inhalte). Waagerechter Bildlauf erscheint in jedem Fall, sobald der Inhalt
    nicht mehr umbricht. ``resizable=False``: Inhalt behält seine eigene Größe.
    """
    SURFACES = ('card', 'window', 'pdf_canvas')

    def __init__(self, widget=None, parent=None, *, surface='card', horizontal=False, resizable=True):
        if surface not in self.SURFACES:
            raise ValueError(f'Unknown surface: {surface}')
        super().__init__(parent)
        self.surface = surface
        self.setWidgetResizable(resizable)
        self.setFrameShape(QFrame.Shape.NoFrame)
        # Waagerecht bei Bedarf auch ohne ``horizontal``: Inhalt bricht um
        # (``Form`` stapelt schmal), aber was nicht passt, wird nie abgeschnitten
        # (Prüfung 0.40.0: Einstellungen schmal, rechter Rand fehlte).
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.horizontal = horizontal
        self.viewport().setObjectName('kitScrollViewport')
        if widget is not None:
            self.setWidget(widget)
        styled(self, 'scroll-pane')

    def setWidget(self, widget):
        widget.setObjectName(widget.objectName() or 'kitScrollBody')
        widget.setProperty('kitScrollBody', True)
        widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        super().setWidget(widget)
        styled(self, 'scroll-pane')

    def kit_style(self, p):
        surface = getattr(self, 'surface', 'card')
        fill = p.card if surface == 'card' else p.pdf_canvas if surface == 'pdf_canvas' else p.background
        return (f'ScrollPane{{background:{fill};border:0;}}'
                f'QWidget#kitScrollViewport{{background:{fill};}}'
                f'QWidget[kitScrollBody="true"]{{background:{fill};}}')


class Frame(QFrame):
    """Rahmen ohne eigene Fläche, Radius 4.

    ``tone='plain'``: 1 px in Randfarbe (Bedingungszeilen), ``'accent'``: 2 px
    in Hervorhebungsfarbe (ODER-Gruppe). Hintergrund vom Elternteil;
    Innenabstand setzt das Layout des Nutzers. Der Stil trifft nur den Rahmen
    selbst, nie seine Kinder; ``objectName`` bleibt frei für den Nutzer.
    Ersetzt ``QFrame#conditionRow``, ``#specialConditionRow``, ``#orGroup``.
    """
    TONES = ('plain', 'accent')

    def __init__(self, parent=None, *, tone='plain'):
        super().__init__(parent)
        self.tone = self._checked(tone)
        self.setProperty('kitFrame', True)
        styled(self, 'frame')

    def _checked(self, tone):
        if tone not in self.TONES:
            raise ValueError(f'Unknown tone: {tone}')
        return tone

    def set_tone(self, tone):
        tone = self._checked(tone)
        if tone != self.tone:
            self.tone = tone
            refresh(self)

    def border_width(self):
        return 2 if self.tone == 'accent' else 1

    def kit_style(self, p):
        color = p.accent_line if self.tone == 'accent' else p.border
        return (f'QFrame[kitFrame="true"]{{background:transparent;'
                f'border:{self.border_width()}px solid {color};border-radius:{tokens.RADIUS}px;}}')


class InsertionLine(QFrame):
    """Waagerechte Einfügelinie beim Ziehen, 3 px, Hervorhebungsfarbe.

    Anfangs verborgen, lässt Mausereignisse durch. ``show_at(x, y, breite)``
    setzt die Lage im Elternteil, zeigt und hebt die Linie nach oben.
    Ersetzt ``QFrame#criteriaInsertionLine``.
    """
    HEIGHT = tokens.INSERTION_LINE

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty('kitInsertionLine', True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFixedHeight(self.HEIGHT)
        self.hide()
        styled(self, 'insertion-line')

    def show_at(self, x, y, width):
        self.setGeometry(int(x), int(y), max(1, int(width)), self.HEIGHT)
        self.show()
        self.raise_()

    def kit_style(self, p):
        return f'QFrame[kitInsertionLine="true"]{{background:{p.accent_line};border:0;}}'


class CodeLabel(QLabel):
    """Muster oder Eingabe als Code: Festbreitenschrift, hinterlegt, gerahmt.
    Bricht bei Bedarf um; ``text()`` ist der Rohtext."""
    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f = self.font()
        f.setFamilies(['Cascadia Mono', 'Consolas', 'DejaVu Sans Mono', 'monospace'])
        f.setPixelSize(tokens.FONT_SMALL)
        self.setFont(f)
        styled(self, 'code')

    def kit_style(self, p):
        return (f'CodeLabel{{background:{p.example};color:{p.text};border:1px solid {p.border};'
                f'border-radius:{tokens.RADIUS}px;padding:1px 5px;}}')


class HelpList(ScrollPane):
    """Dichte Hilfeliste mit Abschnitten: Muster (Code) | Bedeutung | Hinweis |
    optional „+“. Vorlage ``suchhilfe-0400``.

    Zeilen sind oben bündig und gleich dicht (mindestens ``HEIGHT_ROW``);
    freie Höhe bleibt unten leer. Unter ``NARROW`` px Breite rückt der Hinweis
    unter die Bedeutung. ``warning=True`` zeigt den Hinweis mit Warnsymbol in
    Warnfarbe und ohne Aktion. Genau ein senkrechter Bildlauf::

        help = HelpList()
        help.add_section('Wörter verbinden')
        help.add_row('Rechnung Strom', 'beide Wörter', 'Leerzeichen bedeutet „und“',
                     action=lambda: insert('Rechnung Strom'), action_text='Einfügen')
    """
    NARROW = 560
    PATTERN_WIDTH = 200
    PATTERN_WIDTH_NARROW = 150
    NOTE_WIDTH = 220

    def __init__(self, parent=None):
        body = QWidget()
        self._layout = QVBoxLayout(body)
        self._layout.setContentsMargins(0, 0, tokens.SPACE_S, 0)
        self._layout.setSpacing(0)
        self._layout.addStretch(1)
        self.rows = []
        self._narrow = None
        super().__init__(body, parent)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.rows = []
        self._narrow = None

    def add_section(self, title):
        label = QLabel(title)
        font(label, tokens.FONT_BODY, bold=True)
        label.setContentsMargins(0, tokens.SPACE_M, 0, tokens.SPACE_XS)
        self._layout.insertWidget(self._layout.count() - 1, label)
        return label

    def add_note(self, text):
        note = Hint(text)
        note.setWordWrap(True)
        note.setContentsMargins(0, tokens.SPACE_S, 0, 0)
        self._layout.insertWidget(self._layout.count() - 1, note)
        return note

    def add_row(self, pattern, meaning, note='', *, action=None, action_text=None, warning=False):
        action_text = KitTexts.tr('Insert') if action_text is None else action_text
        row = QFrame()
        row.setProperty('helpRow', True)
        grid = QGridLayout(row)
        grid.setContentsMargins(0, 3, 0, 3)
        grid.setHorizontalSpacing(tokens.SPACE_M)
        grid.setVerticalSpacing(0)
        code_box = QWidget(row)
        code_row = QHBoxLayout(code_box)
        code_row.setContentsMargins(0, 0, 0, 0)
        code = CodeLabel(pattern, code_box)
        code_row.addWidget(code)
        code_row.addStretch(1)
        code_box.setFixedWidth(self.PATTERN_WIDTH)
        text = QLabel(meaning, row)
        text.setWordWrap(True)
        text.setContentsMargins(0, 2, 0, 0)
        hint_box = QWidget(row)
        hint_row = QHBoxLayout(hint_box)
        hint_row.setContentsMargins(0, 0, 0, 0)
        hint_row.setSpacing(tokens.SPACE_S)
        if warning:
            symbol = QLabel(hint_box)
            symbol.setProperty('helpWarning', True)
            hint_row.addWidget(symbol, 0, Qt.AlignmentFlag.AlignTop)
        hint = Hint(note, hint_box)
        hint.setWordWrap(True)
        hint.setContentsMargins(0, 2, 0, 0)
        hint_row.addWidget(hint, 1)
        button = None
        if action is not None and not warning:
            # 22 px, damit die Mitte des Knopfs auf der ersten Textzeile liegt.
            button = IconButton('plus', KitTexts.tr('%1: %2').replace('%1', action_text).replace('%2', pattern), row, size=22)
            button.clicked.connect(lambda checked=False: action())
        grid.addWidget(code_box, 0, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(text, 0, 1, Qt.AlignmentFlag.AlignTop)
        grid.setColumnStretch(1, 1)
        if button is not None:
            grid.addWidget(button, 0, 3, Qt.AlignmentFlag.AlignTop)
        else:
            spacer = QWidget(row)
            spacer.setFixedWidth(22)
            grid.addWidget(spacer, 0, 3)
        row.setMinimumHeight(tokens.HEIGHT_ROW)
        entry = dict(row=row, grid=grid, code=code, code_box=code_box, text=text, hint=hint_box, note=hint, button=button, warning=warning)
        self.rows.append(entry)
        self._place(entry, self._is_narrow())
        self._layout.insertWidget(self._layout.count() - 1, row)
        styled(self, 'help-list')
        return entry

    def height_for_width(self, width):
        """Inhaltshöhe für eine Breite des Sichtbereichs, auch vor dem Zeigen.

        Stellt die Anordnung (schmal/breit) für ``width`` her, damit ein
        umgebendes Fenster seine Höhe vor dem ersten Zeichnen richtig setzt.
        """
        width = max(1, int(width))
        narrow = width < self.NARROW
        if narrow != self._narrow:
            self._narrow = narrow
            for entry in self.rows:
                self._place(entry, narrow)
        layout = self.widget().layout()
        layout.invalidate()
        height = layout.totalHeightForWidth(width)
        return height if height >= 0 else layout.sizeHint().height()

    def _is_narrow(self):
        return self.viewport().width() < self.NARROW if self.isVisible() else self.width() < self.NARROW

    def _place(self, entry, narrow):
        grid, hint = entry['grid'], entry['hint']
        entry['code_box'].setFixedWidth(self.PATTERN_WIDTH_NARROW if narrow else self.PATTERN_WIDTH)
        grid.removeWidget(hint)
        if narrow:
            hint.setMinimumWidth(0)
            hint.setMaximumWidth(16777215)
            grid.addWidget(hint, 1, 1)
            grid.setColumnStretch(2, 0)
        else:
            hint.setFixedWidth(self.NOTE_WIDTH)
            grid.addWidget(hint, 0, 2, Qt.AlignmentFlag.AlignTop)
        hint.setVisible(bool(entry['note'].text()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = self._is_narrow()
        if narrow != self._narrow:
            self._narrow = narrow
            for entry in self.rows:
                self._place(entry, narrow)

    def kit_style(self, p):
        return (super().kit_style(p)
                + f'QFrame[helpRow="true"]{{background:transparent;border:0;border-bottom:1px solid {p.divider};}}')

    def kit_refresh(self):
        p = tokens.palette(self)
        for entry in self.rows:
            if entry['warning']:
                symbol = entry['hint'].findChild(QLabel)
                if symbol is not None and symbol.property('helpWarning'):
                    symbol.setPixmap(icons.pixmap('warning', p.warning, size=14))
                entry['note'].setStyleSheet(f'color:{p.warning};')


class _StepBadge(QWidget):
    def __init__(self, number, parent=None):
        super().__init__(parent)
        self.number = number
        self.setFixedSize(tokens.STEP_BADGE, tokens.STEP_BADGE)
        self.setAccessibleName(KitTexts.tr('Step %1').replace('%1', str(number)))
        font(self, tokens.FONT_SMALL, bold=True)

    def paintEvent(self, event):
        p = tokens.palette(self)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(p.color('accent' if self.isEnabled() else 'border'))
            painter.drawEllipse(self.rect())
            painter.setPen(p.color('on_accent'))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, str(self.number))


class StepCard(Section):
    """Schritt mit Nummer im Kreis, Titel, Untertitel, Inhalt und Knopfzeile unten.

    Die Nummer bleibt fest (Entscheidung 05.11.: Schritte behalten ihre Nummern).
    """
    def __init__(self, number, title, subtitle='', parent=None, *, collapsible=False, expanded=True, summary=''):
        super().__init__(title, parent, collapsible=collapsible, expanded=expanded, summary=summary)
        self.number = number
        self.badge = _StepBadge(number, self.header)
        self._leading.addWidget(self.badge)
        self.subtitle = Hint(subtitle, self.body)
        self.subtitle.setVisible(bool(subtitle))
        self.content.insertWidget(0, self.subtitle)

    def set_subtitle(self, text):
        self.subtitle.setText(text)
        self.subtitle.setVisible(bool(text))


class FormRow:
    """Eine Zeile „Bezeichnung | Feld | Aktion“ in einem ``Form``.

    Kein eigenes Widget: Die drei Teile liegen im Raster des Formulars, damit
    alle Bezeichnungen eines Formulars dieselbe Spaltenbreite haben.
    """
    def __init__(self, form, index, label, field, action, help_text):
        self.form = form
        self.index = index
        self.label = label
        self.field = field
        self.action = action
        self.help = help_text
        self.divider = None

    def widgets(self):
        return [w for w in (self.divider, self.label, self.field, self.action, self.help) if w is not None]

    def set_visible(self, visible):
        for widget in self.widgets():
            widget.setVisible(visible)

    def is_visible(self):
        return not self.label.isHidden()

    def parts(self):
        """``(label, field, action, help)`` für ``insert_row``."""
        return self.label, self.field, self.action, self.help


class Form(QWidget):
    """Raster aus ``FormRow``: Bezeichnung 200 px (gedämpft), Feld, Aktionen rechts.

    Schmal (Feld passt nicht mehr neben die Bezeichnungsspalte) stapelt das
    Formular: Bezeichnung über dem Feld, volle Breite. ``minimumSizeHint``
    meldet die gestapelte Mindestbreite, damit umgebende Bildlaufbereiche
    schmaler werden dürfen.
    """
    STACK_HYSTERESIS = 16
    def __init__(self, parent=None, *, label_width=tokens.LABEL_COLUMN, dividers=True):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(tokens.SPACE_L)
        self.grid.setVerticalSpacing(0)
        self.grid.setColumnMinimumWidth(0, label_width)
        self.grid.setColumnStretch(1, 1)
        self.label_width = label_width
        self.dividers = dividers
        self.rows = []
        self._next = 0
        self.stacked = False
        # Mindestbreite kommt aus ``minimumSizeHint`` (gestapelt), nicht aus dem Raster.
        self.grid.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        styled(self, 'form')

    @staticmethod
    def _min_width(widget):
        if widget is None or widget.isHidden():
            return 0
        if isinstance(widget, QLabel) and (widget.wordWrap() or getattr(widget, 'wrap', False)):
            return 0
        return max(widget.minimumSizeHint().width(), widget.minimumWidth())

    def _widths(self):
        """Minimum widths ``(field, action, help)`` of every visible row, each widget asked once."""
        return [(self._min_width(e.field), self._min_width(e.action), self._min_width(e.help))
                for e in self.rows if not e.label.isHidden()]

    def _side_by_side_width(self):
        # The fields share column 1, the actions column 2.
        widths = self._widths()
        fields = max((field for field, _, _ in widths), default=0)
        actions = max((action for _, action, _ in widths), default=0)
        helps = max((text for _, _, text in widths), default=0)
        values = fields + (tokens.SPACE_L + actions if actions else 0)
        return self.label_width + tokens.SPACE_L + max(values, helps)

    def _stacked_width(self):
        widths = self._widths()
        plain = max((field for field, action, _ in widths if not action), default=0)
        paired = max((field for field, action, _ in widths if action), default=0)
        actions = max((action for _, action, _ in widths), default=0)
        helps = max((text for _, _, text in widths), default=0)
        return max(plain, paired + tokens.SPACE_L + actions if actions else 0, helps)

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        margins = self.grid.contentsMargins()
        hint.setWidth(self._stacked_width() + margins.left() + margins.right())
        # Umbrechende Texte melden als Mindesthöhe ihre Höhe bei Mindestbreite;
        # bei bekannter Breite zählt die Höhe für diese Breite, sonst entsteht
        # unten in Bildlaufbereichen leerer Raum (Prüfung #226).
        if self.width() > 0 and self.grid.hasHeightForWidth():
            hint.setHeight(min(hint.height(), self.grid.totalHeightForWidth(self.width())))
        return hint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_stacking(event.size().width())
        if event.size().width() != event.oldSize().width():
            self.updateGeometry()

    def _update_stacking(self, width):
        need = self._side_by_side_width()
        stacked = width < need if not self.stacked else width < need + self.STACK_HYSTERESIS
        if stacked != self.stacked:
            self.stacked = stacked
            self._relayout()

    def kit_style(self, p):
        return (f'QLabel[formLabel="true"]{{color:{p.muted};background:transparent;}}'
                f'QFrame[formDivider="true"]{{background:{p.divider};border:0;}}')

    def add_row(self, label, field, action=None, *, help_text=''):
        """``action`` darf ein Widget oder eine Folge von Widgets sein."""
        return self.insert_row(len(self.rows), label, field, action, help_text=help_text)

    def insert_row(self, index, label, field, action=None, *, help_text=''):
        """Zeile an Position ``index`` einfügen (0 = oben)."""
        label_widget = label if isinstance(label, QWidget) else QLabel(str(label), self)
        label_widget.setProperty('formLabel', True)
        if isinstance(label_widget, QLabel):
            label_widget.setWordWrap(True)
            label_widget.setMaximumWidth(self.label_width)
            label_widget.setMinimumWidth(self.label_width)
            if isinstance(field, QWidget):
                label_widget.setBuddy(field)
        if isinstance(action, (list, tuple)):
            box = QWidget(self)
            row = QHBoxLayout(box)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(tokens.SPACE_S)
            for item in action:
                row.addWidget(item)
            action = box
        if isinstance(help_text, QWidget):
            help_widget = help_text
        else:
            help_widget = Hint(help_text, self) if help_text else None
        entry = FormRow(self, 0, label_widget, field, action, help_widget)
        index = max(0, min(index, len(self.rows)))
        self.rows.insert(index, entry)
        if index == len(self.rows) - 1:
            self._place(index, entry)
        else:
            self._relayout()
        visible = label_widget.__dict__.pop('_kit_row_visible', None)
        if visible is not None:
            entry.set_visible(visible)
        self.style().unpolish(label_widget)
        self.style().polish(label_widget)
        return entry

    def row_count(self):
        return len(self.rows)

    def row_of(self, widget):
        """Zeile, zu der ``widget`` gehört (Bezeichnung, Feld, Aktion, Hilfe oder deren Kind), sonst ``None``."""
        for entry in self.rows:
            for part in (entry.label, entry.field, entry.action, entry.help):
                if part is not None and (part is widget or part.isAncestorOf(widget)):
                    return entry
        return None

    def take_row(self, row):
        """Zeile herausnehmen (``FormRow`` oder Position). Die Widgets bleiben
        erhalten und können mit ``insert_row``/``add_row`` (auch in einem anderen
        ``Form``) wieder eingesetzt werden: ``target.insert_row(i, *entry.parts())``."""
        entry = row if isinstance(row, FormRow) else self.rows[row]
        entry.label._kit_row_visible = entry.is_visible()
        self.rows.remove(entry)
        if entry.divider is not None:
            self._discard_divider(entry)
        for widget in (entry.label, entry.field, entry.action, entry.help):
            if widget is not None:
                self.grid.removeWidget(widget)
                widget.setParent(None)
        self._relayout()
        return entry

    def move_row(self, row, target, index=None):
        """Zeile in ein anderes (oder dasselbe) ``Form`` verschieben."""
        entry = self.take_row(row)
        label, field, action, help_widget = entry.parts()
        return target.insert_row(target.row_count() if index is None else index, label, field, action,
                                 help_text=help_widget or '')

    def _discard_divider(self, entry):
        # Sofort ausblenden: ``deleteLater`` greift erst, wenn die Ereignisschleife
        # auf die Ebene des Aufrufs zurückkehrt. In einem mit ``exec()`` geöffneten
        # Dialog bliebe die Linie sonst als kurzer grauer Strich stehen.
        divider = entry.divider
        entry.divider = None
        self.grid.removeWidget(divider)
        divider.hide()
        divider.deleteLater()

    def _relayout(self):
        for entry in self.rows:
            for widget in (entry.label, entry.field, entry.action, entry.help):
                if widget is not None:
                    self.grid.removeWidget(widget)
            if entry.divider is not None:
                self.grid.removeWidget(entry.divider)
        for line in range(self.grid.rowCount()):
            self.grid.setRowMinimumHeight(line, 0)
        self.grid.setColumnMinimumWidth(0, 0 if self.stacked else self.label_width)
        self._next = 0
        for position, entry in enumerate(self.rows):
            self._place(position, entry)

    def _place(self, position, entry):
        align = Qt.AlignmentFlag.AlignVCenter
        entry.index = position
        if self.dividers and position:
            if entry.divider is None:
                entry.divider = QFrame(self)
                entry.divider.setProperty('formDivider', True)
                entry.divider.setFixedHeight(1)
                entry.divider.setVisible(entry.is_visible())
            self.grid.addWidget(entry.divider, self._next, 0, 1, 3)
            self._next += 1
        elif entry.divider is not None:
            self._discard_divider(entry)
        if self.stacked:
            self._place_stacked(entry)
            return
        if isinstance(entry.label, QLabel):
            entry.label.setMaximumWidth(self.label_width)
            entry.label.setMinimumWidth(self.label_width)
        top = self._next
        self.grid.setRowMinimumHeight(top, tokens.HEIGHT_CONTROL + tokens.SPACE_S)
        # Bezeichnung steht immer auf Höhe des Felds, auch mit Hilfetext darunter.
        # Mehrzeilige Textwerte (umbrochene Beschriftungen, Pfade): Bezeichnung
        # auf Höhe der ersten Zeile statt mittig (Sichtung 0.39.6).
        text_value = isinstance(entry.field, QLabel) and (entry.field.wordWrap() or getattr(entry.field, 'wrap', False))
        # Felder über mehrere Zeilen (CheckGroup untereinander): Bezeichnung auf
        # Höhe der ersten Zeile; den Abstand zur Trennlinie hält das Feld selbst.
        multirow = getattr(entry.field, 'kit_multirow', False)
        row_align = Qt.AlignmentFlag.AlignTop if text_value or multirow else align
        if isinstance(entry.label, QLabel):
            top_line = text_value or multirow
            pad = (tokens.HEIGHT_CONTROL + tokens.SPACE_S - entry.label.fontMetrics().lineSpacing()) // 2 if top_line else 0
            entry.label.setContentsMargins(0, pad, 0, 0)
        if text_value:
            # Umbrechender Text nimmt die freie Breite der Feldspalte; sonst
            # bekommt bei festen Feldern darüber die Aktionsspalte den Platz und
            # der Text bricht nach wenigen Zeichen um (Prüfung #226, „Bestand“).
            policy = entry.field.sizePolicy()
            if policy.horizontalPolicy() != QSizePolicy.Policy.Expanding:
                policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
                entry.field.setSizePolicy(policy)
            pad = (tokens.HEIGHT_CONTROL + tokens.SPACE_S - entry.field.fontMetrics().lineSpacing()) // 2
            entry.field.setContentsMargins(0, pad, 0, pad)
            entry.field.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.grid.addWidget(entry.label, top, 0, 1, 1, row_align)
        self.grid.addWidget(entry.field, top, 1, row_align)
        if entry.action is not None:
            self.grid.addWidget(entry.action, top, 2, row_align | Qt.AlignmentFlag.AlignRight)
        self._next += 1
        if entry.help is not None:
            self.grid.addWidget(entry.help, self._next, 1, 1, 2)
            self._next += 1

    def _place_stacked(self, entry):
        if isinstance(entry.label, QLabel):
            entry.label.setMinimumWidth(0)
            entry.label.setMaximumWidth(16777215)
            entry.label.setContentsMargins(0, tokens.SPACE_S, 0, 0)
        self.grid.addWidget(entry.label, self._next, 0, 1, 3)
        self._next += 1
        top = self._next
        self.grid.setRowMinimumHeight(top, tokens.HEIGHT_CONTROL + tokens.SPACE_S)
        align = Qt.AlignmentFlag.AlignVCenter
        span = 2 if entry.action is not None else 3
        self.grid.addWidget(entry.field, top, 0, 1, span, align)
        if entry.action is not None:
            self.grid.addWidget(entry.action, top, 2, align | Qt.AlignmentFlag.AlignRight)
        self._next += 1
        if entry.help is not None:
            self.grid.addWidget(entry.help, self._next, 0, 1, 3)
            self._next += 1


class PaneHeader(QWidget):
    """Kopf eines Bereichs, 40 px: Titel, Detail gedämpft, Aktionen rechts."""
    def __init__(self, title='', parent=None, *, detail='', actions=()):
        super().__init__(parent)
        self.setFixedHeight(tokens.HEIGHT_PANE_HEADER)
        row = QHBoxLayout(self)
        row.setContentsMargins(tokens.SPACE_L, 0, tokens.SPACE_S, 0)
        row.setSpacing(tokens.SPACE_M)
        self.title = QLabel(title, self)
        font(self.title, bold=True)
        # Gekürzt mit „…“ statt hart abgeschnitten (Sichtung 29.11.: „617 von 129“).
        self.detail = ElidedLabel(detail, self)
        self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.title)
        row.addWidget(self.detail, 1)
        self.actions = QHBoxLayout()
        self.actions.setContentsMargins(0, 0, 0, 0)
        self.actions.setSpacing(tokens.SPACE_XS)
        row.addLayout(self.actions)
        for action in actions:
            self.add_action(action)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        styled(self, 'pane-header')

    def kit_style(self, p):
        return (f'PaneHeader{{background:{p.card};border:0;border-bottom:1px solid {p.border};}}'
                f'QLabel{{background:transparent;color:{p.text};}}')

    def kit_refresh(self):
        self.detail.setStyleSheet(f'color:{tokens.palette(self).muted};')

    def add_action(self, widget):
        self.actions.addWidget(widget)
        return widget

    def set_title(self, title, detail=None):
        self.title.setText(title)
        if detail is not None:
            self.set_detail(detail)

    def set_detail(self, detail):
        self.detail.setText(detail)


class SplitterHandle(QSplitterHandle):
    """Trennfläche 6 px mit Griff; Pfeiltasten verschieben um 24 px."""
    STEP = 24

    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(KitTexts.tr('Resize area; use the arrow keys'))
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def paintEvent(self, event):
        p = tokens.palette(self)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            active = self.underMouse() or self.hasFocus()
            painter.fillRect(self.rect(), p.color('selection' if active else 'background'))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(p.color('accent_line' if active else 'muted'))
            center = self.rect().center()
            horizontal = self.orientation() == Qt.Orientation.Horizontal
            for offset in (-6, 0, 6):
                x, y = (center.x(), center.y() + offset) if horizontal else (center.x() + offset, center.y())
                painter.drawEllipse(x - 1, y - 1, 3, 3)

    def keyPressEvent(self, event):
        horizontal = self.orientation() == Qt.Orientation.Horizontal
        back, forward = (Qt.Key.Key_Left, Qt.Key.Key_Right) if horizontal else (Qt.Key.Key_Up, Qt.Key.Key_Down)
        if event.key() in (back, forward):
            splitter = self.splitter()
            index = next((i for i in range(1, splitter.count()) if splitter.handle(i) is self), None)
            if index is not None:
                position = self.x() if horizontal else self.y()
                splitter.moveSplitter(position + (self.STEP if event.key() == forward else -self.STEP), index)
            event.accept()
            return
        super().keyPressEvent(event)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)


class DragFrame(QWidget):
    """Rahmen um eine verschiebbare Gruppe (Werkzeugleiste anpassen, Vorlage
    ``werkzeugleiste-anpassen-0399``).

    Aus (``set_active(False)``, Standard): unsichtbar, keine Ränder; die Gruppe
    sieht aus und verhält sich wie ohne Rahmen. An: 1 px gestrichelt in
    ``accent_line``, Radius 4, Innenabstand 3 px, links ein Greiffeld 12 px mit
    drei Punkten wie ``SplitterHandle``; Maus darüber: Rand durchgezogen,
    Fläche ``selection``, Zeiger offene Hand. Die Gruppe darin bekommt im
    aktiven Zustand keine Mausereignisse (die Ziehlogik liegt beim Aufrufer,
    der Ereignisse am Rahmen abfängt). ``set_lifted(True)``: 40 % Deckkraft
    während des Ziehens. Tab erreicht aktive Rahmen; Fokus als Rahmen in
    ``accent_line``.
    """
    GRIP = 12
    PAD = 3

    def __init__(self, content, parent=None):
        super().__init__(parent)
        self.content = content
        self.active = False
        self.lifted = False
        self._hover = False
        self.row = QHBoxLayout(self)
        self.row.setSpacing(0)
        self.row.addWidget(content)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._margins()

    def _margins(self):
        if self.active:
            self.row.setContentsMargins(self.GRIP, self.PAD, self.PAD, self.PAD)
        else:
            self.row.setContentsMargins(0, 0, 0, 0)

    def set_active(self, active):
        active = bool(active)
        if active == self.active:
            return
        self.active = active
        self.content.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, active)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus if active else Qt.FocusPolicy.NoFocus)
        if active:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()
            self.set_lifted(False)
        self._margins()
        self.updateGeometry()
        self.update()

    def set_lifted(self, lifted):
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        lifted = bool(lifted) and self.active
        if lifted == self.lifted:
            return
        self.lifted = lifted
        if lifted:
            effect = QGraphicsOpacityEffect(self)
            effect.setOpacity(0.4)
            self.setGraphicsEffect(effect)
        else:
            self.setGraphicsEffect(None)
        self.update()

    def hovered(self):
        return self.active and self._hover and not self.lifted

    def event(self, event):
        from PySide6.QtCore import QEvent
        if event.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave):
            self._hover = event.type() == QEvent.Type.HoverEnter
            self.update()
        return super().event(event)

    def paintEvent(self, event):
        if not self.active:
            return
        from PySide6.QtGui import QPen
        p = tokens.palette(self)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            rect = self.rect().adjusted(0, 0, -1, -1)
            hover = self.hovered()
            pen = QPen(p.color('accent_line'), 1)
            if not hover and not self.hasFocus():
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(p.color('selection') if hover else (Qt.GlobalColor.transparent if self.lifted else p.color('card')))
            painter.drawRoundedRect(rect, tokens.RADIUS, tokens.RADIUS)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(p.color('accent_line' if hover or self.hasFocus() else 'muted'))
            x = self.GRIP // 2
            y = self.rect().center().y()
            for offset in (-6, 0, 6):
                painter.drawEllipse(x - 1, y + offset - 1, 3, 3)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()


class Splitter(QSplitter):
    """Trenner mit 6-px-Griffen; gespeicherte Größen werden auf den Platz begrenzt.

    ``key`` speichert die Anteile in ``QSettings`` (Ausrichtung gehört der App).
    Größen, die vor dem ersten Anzeigen gesetzt werden (``setSizes`` oder
    ``set_default_sizes``), gelten als Ausgangsgrößen, solange nichts
    gespeichert ist. Gespeicherte und Ausgangsgrößen werden angewendet, sobald
    die endgültige Fläche feststeht; Mehr- oder Minderplatz geht an die
    Bereiche mit Dehnfaktor (``setStretchFactor``), die übrigen behalten ihre
    Größe.
    """
    MINIMUM = 40

    def __init__(self, orientation=Qt.Orientation.Horizontal, parent=None, *, key=None, settings=None):
        super().__init__(orientation, parent)
        self.setHandleWidth(tokens.SPLITTER_HANDLE)
        self.setChildrenCollapsible(False)
        self.key = f'splitters/{key}' if key else None
        self.settings = settings
        self._restored = False
        self._defaults = None
        self._pending = None
        if self.key:
            self.splitterMoved.connect(lambda *_: self.save())

    def createHandle(self):
        return SplitterHandle(self.orientation(), self)

    def _settings(self):
        if self.settings is None:
            from .style import layout_settings
            self.settings = layout_settings()
        return self.settings

    def save(self):
        if self.key and self._restored:
            self._settings().setValue(self.key, [int(v) for v in self.sizes()])

    def bounded(self, sizes):
        """Jeder sichtbare Bereich mindestens ``MINIMUM``; Summe passt in die Fläche."""
        visible = [i for i in range(self.count()) if not self.widget(i).isHidden()]
        extent = self.width() if self.orientation() == Qt.Orientation.Horizontal else self.height()
        total = max(0, extent - self.handleWidth() * max(0, len(visible) - 1))
        floor = min(self.MINIMUM, total // max(1, len(visible))) if total else self.MINIMUM
        values = [max(floor, int(sizes[i])) if i in visible and i < len(sizes) else 0 for i in range(self.count())]
        excess = sum(values) - total
        if total and excess > 0:
            # Überschuss proportional von dem abziehen, was über dem Minimum liegt.
            room = sum(max(0, values[i] - floor) for i in visible)
            if room:
                values = [v - round(excess * max(0, v - floor) / room) if i in visible else 0 for i, v in enumerate(values)]
        # Höchstgrößen der Bereiche achten; frei gewordenen Platz an die übrigen
        # geben, bevorzugt an dehnbare (Codex-Meldung 21g: Seitenleiste mit
        # Höchstbreite bekam gespeicherte Überbreite).
        horizontal = self.orientation() == Qt.Orientation.Horizontal
        def limit(i):
            widget = self.widget(i)
            return widget.maximumWidth() if horizontal else widget.maximumHeight()
        def stretch(i):
            policy = self.widget(i).sizePolicy()
            return policy.horizontalStretch() if horizontal else policy.verticalStretch()
        freed = 0
        for i in visible:
            if values[i] > limit(i):
                freed += values[i] - limit(i)
                values[i] = limit(i)
        if freed and total:
            open_ = [i for i in visible if values[i] < limit(i)]
            preferred = [i for i in open_ if stretch(i) > 0] or open_
            for i in preferred:
                share = min(limit(i) - values[i], round(freed / max(1, len(preferred))))
                values[i] += share
        return values

    def set_default_sizes(self, sizes):
        """Ausgangsgrößen, wenn nichts gespeichert ist (vor dem Anzeigen setzen)."""
        self._defaults = [int(v) for v in sizes]
        if self._restored and self._pending is None and self._saved_sizes() is None:
            self._pending = list(self._defaults)
            self._apply_pending()

    def setSizes(self, sizes):
        if not self._restored:
            # Vor dem ersten Anzeigen stimmt die Fläche noch nicht.
            self._defaults = [int(v) for v in sizes]
            super().setSizes(self.bounded(list(sizes)))
            return
        # Ausdrücklich gesetzte Größen haben Vorrang vor den vorgemerkten.
        self._pending = None
        super().setSizes(self.bounded(list(sizes)))

    def restoreState(self, state):
        restored = super().restoreState(state)
        if restored and not self._restored:
            self._defaults = [int(v) for v in self.sizes()]
        return restored

    def showEvent(self, event):
        super().showEvent(event)
        if not self._restored:
            # Beim ersten Anzeigen hat der Splitter oft noch nicht seine endgültige
            # Größe (Seiten im Stapel, Bildlaufbereiche). Gespeicherte Größen
            # bleiben deshalb vorgemerkt und werden bei jeder Größenänderung neu
            # angewendet, bis der Nutzer die Trennfläche selbst verschiebt; sonst
            # springt sie erst beim ersten Anklicken an ihren Platz.
            self._restored = True
            self._pending = self._saved_sizes() or (list(self._defaults) if self._defaults else None)
            if self._pending:
                self.splitterMoved.connect(self._drop_pending)
                self._apply_pending()
                QTimer.singleShot(0, self._apply_pending)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        from PySide6.QtWidgets import QApplication
        if self._pending and QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            # Der Nutzer zieht gerade (äußere Trennleiste, Fensterrand): ab jetzt
            # verteilt Qt den Platz; vorgemerkte Größen nicht mehr verspätet
            # nachziehen, sonst springen innere Trennleisten (Sichtung 0.39.8).
            self._pending = None
            return
        self._apply_pending()
        if self._pending:
            # Nach den Größenhandlern der App erneut: sie passen Höchstgrößen
            # der Bereiche oft erst im selben Durchlauf an.
            # Zweistufig, weil Kindbereiche vor dem Elternfenster umsortiert werden.
            QTimer.singleShot(0, self, lambda: QTimer.singleShot(0, self, self._apply_pending))

    def _drop_pending(self, *_):
        self._pending = None

    def _saved_sizes(self):
        if not self.key:
            return None
        saved = self._settings().value(self.key)
        if not saved:
            return None
        if isinstance(saved, (str, int)):
            saved = [saved]
        try:
            return [int(v) for v in saved]
        except (TypeError, ValueError):
            return None

    def _apply_pending(self):
        sizes = getattr(self, '_pending', None)
        if not sizes or not self.isVisible():
            return
        visible = [i for i in range(self.count()) if not self.widget(i).isHidden()]
        extent = self.width() if self.orientation() == Qt.Orientation.Horizontal else self.height()
        available = extent - self.handleWidth() * max(0, len(visible) - 1)
        if available < self.MINIMUM * max(1, len(visible)):
            return
        sizes = list(sizes) + [0] * max(0, self.count() - len(sizes))
        total = sum(sizes[i] for i in visible)
        if total > 0 and total != available:
            horizontal = self.orientation() == Qt.Orientation.Horizontal
            def stretch(i):
                policy = self.widget(i).sizePolicy()
                return policy.horizontalStretch() if horizontal else policy.verticalStretch()
            elastic = [i for i in visible if stretch(i) > 0]
            fixed = sum(sizes[i] for i in visible if i not in elastic)
            room = available - fixed
            elastic_total = sum(sizes[i] for i in elastic)
            if elastic and room >= self.MINIMUM * len(elastic):
                # Mehr- oder Minderplatz nur an die dehnbaren Bereiche.
                weights = {i: (sizes[i] if elastic_total > 0 else stretch(i)) for i in elastic}
                weight = sum(weights.values()) or 1
                sizes = [round(room * weights[i] / weight) if i in elastic else v for i, v in enumerate(sizes)]
            else:
                # Verhältnis erhalten, wenn die Fläche anders ist als beim Speichern.
                sizes = [round(v * available / total) for v in sizes]
        self.blockSignals(True)
        try:
            super().setSizes(self.bounded(sizes))
        finally:
            self.blockSignals(False)

    def hideEvent(self, event):
        self.save()
        super().hideEvent(event)


class EmptyState(QWidget):
    """Leerer Bereich: Symbol, Titel, Erklärung, optional eine Aktion."""
    def __init__(self, title, text='', parent=None, *, icon='search', action=None):
        super().__init__(parent)
        column = QVBoxLayout(self)
        column.setContentsMargins(tokens.SPACE_XL, tokens.SPACE_XL, tokens.SPACE_XL, tokens.SPACE_XL)
        column.setSpacing(tokens.SPACE_M)
        column.addStretch(1)
        self.icon_name = icon
        self.symbol = QLabel(self)
        self.symbol.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.symbol.setVisible(bool(icon))
        self.title = QLabel(title, self)
        font(self.title, bold=True)
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text = Hint(text, self)
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setVisible(bool(text))
        column.addWidget(self.symbol)
        column.addWidget(self.title)
        column.addWidget(self.text)
        self.action = action
        if action is not None:
            column.addWidget(action, 0, Qt.AlignmentFlag.AlignHCenter)
        # Folgeangebot (Entwurf 0452g G): Frage in normaler Schrift, Knopf, Anmerkung darunter.
        self.question = QLabel('', self)
        self.question.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.question.setWordWrap(True)
        self.question.hide()
        self.followup_action = None
        self.note = Hint('', self)
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.note.hide()
        column.addWidget(self.question)
        column.addWidget(self.note)
        column.addStretch(1)
        styled(self, 'empty')

    def kit_style(self, p):
        return f'QLabel{{background:transparent;color:{p.text};}}'

    def kit_refresh(self):
        if self.icon_name:
            self.symbol.setPixmap(icons.pixmap(self.icon_name, tokens.palette(self).muted, size=32))

    def set_text(self, title, text=''):
        self.title.setText(title)
        self.text.setText(text)
        self.text.setVisible(bool(text))

    def set_followup(self, question='', action=None, note=''):
        """Folgeangebot unter Titel und Text: ``question`` in normaler Schrift, ``action`` (etwa ein
        ``Button``) mittig darunter, ``note`` als Hinweis darunter. Leere Werte blenden aus; ein
        früheres ``action`` wird entfernt."""
        column = self.layout()
        if self.followup_action is not None and self.followup_action is not action:
            column.removeWidget(self.followup_action)
            self.followup_action.hide()
            self.followup_action.deleteLater()
            self.followup_action = None
        if action is not None and action is not self.followup_action:
            # Stelle erst jetzt bestimmen: die Anwendung fügt eigene Knöpfe in die Spalte ein
            # (workspace_view.py, Index 4); ein gemerkter Index wäre dann veraltet (Testlauf 20:49).
            column.insertWidget(column.indexOf(self.note), action, 0, Qt.AlignmentFlag.AlignHCenter)
            self.followup_action = action
            action.show()
        self.question.setText(question)
        self.question.setVisible(bool(question))
        self.note.setText(note)
        self.note.setVisible(bool(note))


def _plain(text):
    import re
    from html import unescape
    return unescape(re.sub(r'<[^>]+>', '', text or ''))


class Banner(QFrame):
    """Hinweisband: Balken links in Zustandsfarbe, Symbol, Text, optional Aktion."""
    closed = Signal()
    KINDS = {'info': 'info', 'warning': 'warning', 'error': 'error', 'ready': 'ready'}

    def __init__(self, kind, text, parent=None, *, action=None, closable=False):
        if kind not in self.KINDS:
            raise ValueError(f'Unknown banner kind: {kind}')
        super().__init__(parent)
        self.kind = kind
        row = QHBoxLayout(self)
        row.setContentsMargins(tokens.SPACE_L, tokens.SPACE_S, tokens.SPACE_S, tokens.SPACE_S)
        row.setSpacing(tokens.SPACE_M)
        self.symbol = QLabel(self)
        self.text = QLabel(text, self)
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # Symbol steht auf Höhe der ersten Textzeile; Symbol und Text bilden
        # eine Gruppe, die neben höheren Aktionen senkrecht mittig steht.
        self.symbol.setFixedHeight(self.text.fontMetrics().height())
        self.symbol.setAlignment(Qt.AlignmentFlag.AlignCenter)
        group = QHBoxLayout()
        group.setContentsMargins(0, 0, 0, 0)
        group.setSpacing(tokens.SPACE_M)
        group.addWidget(self.symbol, 0, Qt.AlignmentFlag.AlignTop)
        group.addWidget(self.text, 1)
        row.addLayout(group, 1)
        row.setAlignment(group, Qt.AlignmentFlag.AlignVCenter)
        self.action = action
        if action is not None:
            row.addWidget(action, 0, Qt.AlignmentFlag.AlignVCenter)
        self.close_button = None
        if closable:
            self.close_button = IconButton('close', KitTexts.tr('Close notice'), self)
            self.close_button.clicked.connect(self._close)
            row.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAccessibleName(_plain(text))
        styled(self, 'banner')

    def _close(self):
        self.hide()
        self.closed.emit()

    def set_text(self, kind, text):
        if kind not in self.KINDS:
            raise ValueError(f'Unknown banner kind: {kind}')
        self.kind = kind
        self.text.setText(text)
        self.setAccessibleName(_plain(text))
        styled(self, 'banner')

    def kit_style(self, p):
        fill = getattr(p, f'banner_{self.kind}')
        edge = getattr(p, self.KINDS[self.kind])
        return (f'Banner{{background:{fill};border:1px solid {p.border};border-left:{tokens.SELECTION_BAR}px solid {edge};'
                f'border-radius:{tokens.RADIUS}px;}}QLabel{{background:transparent;color:{p.text};}}')

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.symbol.setFixedHeight(self.text.fontMetrics().height())

    def kit_refresh(self):
        self.symbol.setFixedHeight(self.text.fontMetrics().height())
        self.symbol.setPixmap(icons.pixmap(self.kind, getattr(tokens.palette(self), self.KINDS[self.kind])))


class MatrixForm(QWidget):
    """Formular mit Wertespalten (Größengrenzen je Netzlage).

    ``MatrixForm(('Heimnetz', 'Extern'))``: Kopfzeile mit den Spaltennamen
    (gedämpft), darunter Gruppen (``add_group``, Text fett) und Zeilen
    (``add_row(bezeichnung, [zelle, …], tip=…)``). Bezeichnungsspalte 200 px
    wie ``Form``; jede Wertespalte so breit wie das breiteste Feld darin,
    mindestens ``tokens.NUMBER_FIELD``. Zelle: Widget, ``str`` (gedämpfter
    Text, z. B. „(gleich)“) oder ``None`` (leer). ``tip`` hängt ein
    ``InfoMark`` an die Bezeichnung, die Bezeichnung bleibt einzeilig.
    ``add_note`` setzt einen Hinweis unter die Spalten. Trennlinien zwischen
    den Zeilen einer Gruppe wie im ``Form``.
    """

    def __init__(self, columns, parent=None, *, label_width=tokens.LABEL_COLUMN):
        super().__init__(parent)
        self.columns = tuple(columns)
        self.label_width = label_width
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(tokens.SPACE_L)
        self.grid.setVerticalSpacing(0)
        self.grid.setColumnMinimumWidth(0, label_width)
        for index in range(len(self.columns)):
            self.grid.setColumnMinimumWidth(index + 1, tokens.NUMBER_FIELD)
        self.grid.setColumnStretch(len(self.columns) + 1, 1)
        self._next = 0
        self._group_rows = 0
        self.headers = []
        for index, title in enumerate(self.columns):
            head = QLabel(title, self)
            head.setProperty('matrixHead', True)
            font(head, tokens.FONT_SMALL)
            self.headers.append(head)
            self.grid.addWidget(head, 0, index + 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
        self.grid.setRowMinimumHeight(0, tokens.HEIGHT_CONTROL - tokens.SPACE_S)
        self._next = 1
        self.rows = []
        styled(self, 'matrix-form')

    def kit_style(self, p):
        return (f'QLabel[formLabel="true"]{{color:{p.muted};background:transparent;}}'
                f'QLabel[matrixHead="true"]{{color:{p.muted};background:transparent;}}'
                f'QLabel[matrixGroup="true"]{{color:{p.text};background:transparent;}}'
                f'QLabel[matrixText="true"]{{color:{p.muted};background:transparent;}}'
                f'QFrame[formDivider="true"]{{background:{p.divider};border:0;}}')

    def add_group(self, title):
        label = QLabel(title, self)
        label.setProperty('matrixGroup', True)
        font(label, bold=True)
        if self._next > 1:
            self.grid.setRowMinimumHeight(self._next, tokens.SPACE_M)
            self._next += 1
        self.grid.addWidget(label, self._next, 0, 1, len(self.columns) + 2, Qt.AlignmentFlag.AlignVCenter)
        self.grid.setRowMinimumHeight(self._next, tokens.HEIGHT_CONTROL)
        self._next += 1
        self._group_rows = 0
        return label

    def add_row(self, label, cells, *, tip=''):
        if len(cells) != len(self.columns):
            raise ValueError(f'Expected {len(self.columns)} cells, got {len(cells)}.')
        if self._group_rows:
            divider = QFrame(self)
            divider.setProperty('formDivider', True)
            divider.setFixedHeight(1)
            self.grid.addWidget(divider, self._next, 0, 1, len(self.columns) + 2)
            self._next += 1
        holder = QWidget(self)
        line = QHBoxLayout(holder)
        line.setContentsMargins(tokens.SPACE_L, 0, 0, 0)
        line.setSpacing(tokens.SPACE_XS)
        text = QLabel(str(label), holder)
        text.setProperty('formLabel', True)
        line.addWidget(text)
        mark = None
        if tip:
            mark = InfoMark(tip, holder)
            text.setToolTip(tip)
            line.addWidget(mark)
        line.addStretch(1)
        holder.setFixedWidth(self.label_width)
        align = Qt.AlignmentFlag.AlignVCenter
        self.grid.setRowMinimumHeight(self._next, tokens.HEIGHT_CONTROL + tokens.SPACE_S)
        self.grid.addWidget(holder, self._next, 0, align)
        placed = []
        for index, cell in enumerate(cells):
            if isinstance(cell, str):
                cell = QLabel(cell, self)
                cell.setProperty('matrixText', True)
            if cell is not None:
                if isinstance(text, QLabel) and index == 0:
                    text.setBuddy(cell)
                self.grid.addWidget(cell, self._next, index + 1, align | Qt.AlignmentFlag.AlignLeft)
            placed.append(cell)
        self._next += 1
        self._group_rows += 1
        row = dict(label=text, mark=mark, cells=placed)
        self.rows.append(row)
        self.style().unpolish(text)
        self.style().polish(text)
        return row

    def add_note(self, text):
        hint = Hint(text, self)
        self.grid.addWidget(hint, self._next, 1, 1, len(self.columns) + 1)
        self._next += 1
        return hint
