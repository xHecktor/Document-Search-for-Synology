"""Rückfrage vor einer Aktion mit mehreren Entscheidungen (``DecisionDialog``).

Ein Dialog je Vorgang: Einleitung, darunter nur die Abschnitte, für die es
einen Anlass gibt. Abschnitte enthalten Auswahl mit Vor- und Nachteilen,
Häkchen, Passwortfeld, aufklappbare Dateilisten und Hinweise. ``values()``
liefert alle Antworten als ``dict``; Passwörter werden dabei aus den Feldern
gelöscht und nirgends gespeichert.
"""

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QDialog, QSizePolicy, QVBoxLayout, QWidget

from . import tokens
from .layout import ButtonRow, ScrollPane, Section
from .views import ListWidget, RadioGroup
from .widgets import Button, CheckBox, Hint, TextField


class KitTexts(QObject):
    pass


def _follow_text(widget):
    # Section ist senkrecht ``Maximum`` und deckelt bei ``sizeHint``; der kennt
    # den Umbruch nicht. In der Rückfrage folgt die Höhe der Breite.
    policy = widget.sizePolicy()
    policy.setVerticalPolicy(QSizePolicy.Policy.Preferred)
    policy.setHeightForWidth(True)
    widget.setSizePolicy(policy)
    return widget


def _plain(hint):
    hint.setTextFormat(Qt.TextFormat.PlainText)
    return hint


class DecisionSection(Section):
    """Abschnitt einer ``DecisionDialog``; nur über ``DecisionDialog.section`` anlegen."""

    def __init__(self, dialog, title, text=''):
        super().__init__(title, flat=True)
        _follow_text(self)
        self._dialog = dialog
        if text:
            self.note(text)

    def note(self, text, tone='muted'):
        hint = _plain(Hint(text, tone=tone))
        self.add(hint)
        return hint

    def choice(self, key, options, value=None):
        """``options``: ``(wert, text, vorteile, nachteile)`` oder mit fünftem
        Feld ``empfohlen=True``. Vorteile und Nachteile stehen eingerückt unter
        der Möglichkeit, mit „+“ bzw. „−“."""
        group = RadioGroup(details_follow=False)
        recommended = None
        for option in options:
            option_value, text, pros, cons, *rest = option
            best = bool(rest and rest[0])
            group.add_option(KitTexts.tr('%1 (recommended)').replace('%1', text) if best else text, option_value)
            lines = [f'+ {line}' for line in pros] + [f'− {line}' for line in cons]
            if lines:
                group.add_detail(option_value, _plain(Hint('\n'.join(lines))))
            if best and recommended is None:
                recommended = option_value
        first = options[0][0] if options else None
        group.set_value(value if value is not None else recommended if recommended is not None else first)
        self.add(group)
        self._dialog._fields[key] = group.value
        return group

    def check(self, key, text, checked=False):
        box = CheckBox(text)
        box.setChecked(checked)
        # QCheckBox ist waagerecht ``Minimum``: langer Text würde die Breite der
        # Rückfrage bestimmen statt umzubrechen (Prüfung #226).
        policy = box.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Preferred)
        policy.setVerticalPolicy(QSizePolicy.Policy.Preferred)
        box.setSizePolicy(policy)
        self.add(box)
        self._dialog._fields[key] = box.isChecked
        return box

    def password(self, key, placeholder=''):
        field = TextField()
        field.setEchoMode(TextField.EchoMode.Password)
        field.setMaxLength(4096)
        field.setPlaceholderText(placeholder)
        self.add(field)

        def read():
            text = field.text()
            field.clear()
            return text
        self._dialog._fields[key] = read
        return field

    def details(self, title, lines, rows=6):
        """Aufklappbare Liste (eingeklappt), z. B. betroffene Dateien."""
        heading = (KitTexts.tr('%1 (%2)').replace('%1', title).replace('%2', str(len(lines)))
                   if title and not title.rstrip().endswith(')') else title)
        box = Section(heading,
                      collapsible=True, expanded=False, flat=True)
        box.layout().setContentsMargins(0, tokens.SPACE_S, 0, 0)
        box.toggled.connect(lambda _expanded: self._dialog.fit())
        listing = ListWidget()
        listing.addItems([str(line) for line in lines])
        listing.setFixedHeight(listing.rows_height(min(max(len(lines), 1), rows)))
        box.add(listing)
        self.add(box)
        return box


class DecisionDialog(QDialog):
    """Rückfrage mit Abschnitten; Knöpfe „Abbrechen“ und Hauptknopf.

    ``DecisionDialog(titel, text, parent, accept='OCR starten')``;
    ``section(titel, text)`` liefert einen ``DecisionSection``. Abschnitte ohne
    Anlass legt das Fenster gar nicht an. Höhe höchstens 80 % des Bildschirms,
    darüber Bildlauf im Inhalt; Knöpfe bleiben sichtbar.
    """

    def __init__(self, title, text='', parent=None, *, accept=None, reject=None, width=640):
        super().__init__(parent)
        accept = KitTexts.tr('OK') if accept is None else accept
        reject = KitTexts.tr('Cancel') if reject is None else reject
        self.setWindowTitle(title)
        self.setModal(True)
        self._fields = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*([tokens.SPACE_XL] * 4))
        outer.setSpacing(tokens.SPACE_L)
        body = QWidget()
        self._content = QVBoxLayout(body)
        self._content.setContentsMargins(0, 0, 0, 0)
        self._content.setSpacing(tokens.SPACE_M)
        self.intro = _follow_text(Section(title))
        self.text = _plain(Hint(text))
        # First into the section: a visible widget without a parent opens as its own window.
        self.intro.add(self.text)
        self.text.setVisible(bool(text))
        self._content.addWidget(self.intro)
        self._content.addStretch(1)
        self.scroll = ScrollPane(body, surface='window')
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().installEventFilter(self)
        outer.addWidget(self.scroll, 1)
        self.reject_button = Button(reject)
        self.accept_button = Button(accept, primary=True)
        self.accept_button.setDefault(True)
        self.reject_button.clicked.connect(self.reject)
        self.accept_button.clicked.connect(self.accept)
        self.buttons = ButtonRow([self.reject_button, self.accept_button])
        outer.addWidget(self.buttons)
        self._width = width

    def section(self, title, text=''):
        section = DecisionSection(self, title, text)
        self.intro.add(section)
        return section

    def values(self):
        return {key: read() for key, read in self._fields.items()}

    def set_accept_enabled(self, enabled, reason=''):
        self.accept_button.setEnabled(enabled)
        self.buttons.note.setText('' if enabled else reason)
        self.buttons.note.setVisible(bool(reason) and not enabled)

    def showEvent(self, event):
        self.fit()
        super().showEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == QEvent.Type.Resize:
            self._follow_width(event.size().width())
        return super().eventFilter(watched, event)

    def _content_height(self, width):
        # Umbrechender Text: QScrollArea richtet die Höhe nach minimumSizeHint,
        # nicht nach der Höhe bei dieser Breite; ohne das werden Zeilen
        # abgeschnitten (Prüfung #226).
        layout = self.scroll.widget().layout()
        return layout.totalHeightForWidth(width) if layout.hasHeightForWidth() else layout.totalSizeHint().height()

    def _follow_width(self, width):
        body = self.scroll.widget()
        height = self._content_height(width)
        if body.minimumHeight() != height:
            body.setMinimumHeight(height)

    def fit(self):
        width = self._width - 2 * tokens.SPACE_XL
        self._follow_width(width)
        content = self._content_height(width)
        chrome = self.buttons.sizeHint().height() + 3 * tokens.SPACE_XL
        screen = self.screen().availableGeometry().height() if self.screen() else 900
        self.resize(self._width, min(int(screen * 0.8), content + chrome + 4))
