"""Search field, mode menu, plain-language reading and one notice line.

The text in the search field is the only source of truth for search words.
Menus and the help only edit that text; nothing here sends requests.
"""
from .kit import Button, Hint, IconButton, Link, MenuButton, SearchField, TextField, WordLine
from .shortcut_catalog import matches


from .theme import set_enabled, set_margins, set_spacing
from .. import observations

import html
import re

from PySide6.QtCore import QEvent, QObject, Qt, Signal, QTimer
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QMenu, QLabel, QSizePolicy, QStyle
from .theme import SEARCH_HEIGHT
from .search_bar_marks import SubmittedMarks


class SearchBarTexts(QObject):
    pass


def search_modes():
    both = SearchBarTexts.tr("Filename + document content")
    return (
        (both, both, "all"),
        (SearchBarTexts.tr("Filename only"), SearchBarTexts.tr("Filename"), "name"),
        (SearchBarTexts.tr("Document content only"), SearchBarTexts.tr("Content"), "content"),
    )


class ModeSelector(MenuButton):
    """Search mode as a menu button with a combo-box-like API.

    The mode menu edits only the search scope. Related terms have their own switch.
    """

    currentIndexChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.setMinimumHeight(SEARCH_HEIGHT)
        self.menu_ = QMenu(self)
        self.group = QActionGroup(self)
        self.group.setExclusive(True)
        self.compact=False
        self.labels = []
        self.actions_ = []
        for long, short, value in search_modes():
            action = self.menu_.addAction(long)
            action.setCheckable(True)
            action.setData(value)
            self.group.addAction(action)
            action.triggered.connect(
                lambda checked=False, a=action: self.setCurrentIndex(
                    self.actions_.index(a)
                )
            )
            self.actions_.append(action)
            self.labels.append(short)
        self.setMenu(self.menu_)
        self.index = -1
        self.setCurrentIndex(0)
        # The text carries the arrow; the style's indicator would overlap it.
        self.setAccessibleName(SearchBarTexts.tr("Search mode and options"))
        self.setToolTip(self.actions_[self.index].text())

    def count(self):
        return len(self.actions_)

    def minimumSizeHint(self):
        # The chosen mode is part of the query and must stay fully readable.
        return self.sizeHint()

    def currentIndex(self):
        return self.index

    def currentData(self):
        return self.actions_[self.index].data()

    def findData(self, value):
        return next(
            (i for i, action in enumerate(self.actions_) if action.data() == value), -1
        )

    def setItemText(self, index, text):
        self.labels[index] = text
        self.refresh()

    def setCurrentIndex(self, index):
        if not 0 <= index < len(self.actions_):
            return
        self.actions_[index].setChecked(True)
        if index == self.index:
            return
        self.index = index
        self.refresh()
        self.currentIndexChanged.emit(index)

    def refresh(self):
        suffix = ""
        compact_labels = (SearchBarTexts.tr("Name + content"), SearchBarTexts.tr("Filename"), SearchBarTexts.tr("Content"))
        caption = compact_labels[self.index] if self.compact else self.labels[self.index]
        self.setText(caption+suffix)
        self.setToolTip(self.actions_[self.index].text() + suffix)
        self.setAccessibleDescription(self.toolTip())


class SearchInput(SearchField):
    """Suchfeld (kit.SearchField, Teil R7) mit Operator-Einträgen im Kontextmenü (3.2)."""

    help_requested = Signal()
    cancel_requested = Signal()
    history_requested = Signal()

    def __init__(self, parent=None):
        super().__init__('', parent)
        # Leeres Feld: jedes Wort gilt beim erneuten Tippen wieder als neu (kit.SearchField.reset_words).
        self.textChanged.connect(lambda text: None if text else self.reset_words())
        self.setPlaceholderText(SearchBarTexts.tr("Enter search terms, e.g. vacation (Beispielland OR Musterland)"))
        self.setMinimumHeight(SEARCH_HEIGHT)
        self.help_action = QAction("?", self)
        self.help_action.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxQuestion)
        )
        self.help_action.setToolTip(SearchBarTexts.tr("Search help (F1)"))
        self.help_action.triggered.connect(self.help_requested.emit)
        self.addAction(self.help_action, TextField.ActionPosition.TrailingPosition)
        self.history_action=QAction(SearchBarTexts.tr("Recent searches"),self)
        self.history_action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowDown))
        self.history_action.setToolTip(SearchBarTexts.tr("Recent searches (Alt+Down or F4). Select an entry to load the search. Find all entries in My searches."))
        self.history_action.triggered.connect(self.history_requested.emit)
        self.addAction(self.history_action,TextField.ActionPosition.TrailingPosition)

    def mousePressEvent(self,event):
        super().mousePressEvent(event)
        if event.button()==Qt.MouseButton.LeftButton and not self.text():
            QTimer.singleShot(0,self,self.history_requested.emit)

    def keyPressEvent(self,event):
        completer = self.completer()
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and hasattr(completer, 'activate_spelling') and completer.activate_spelling()):
            event.accept()
            return
        if matches('history',event):
            self.history_requested.emit();event.accept();return
        # Teil R7 (0452c, G): Pfeil nach unten öffnet die Liste früherer Suchen.
        popup = completer.popup() if completer is not None else None
        if event.key()==Qt.Key.Key_Down and event.modifiers()==Qt.KeyboardModifier.NoModifier and (popup is None or not popup.isVisible()):
            self.history_requested.emit();event.accept();return
        if event.key()==Qt.Key.Key_Escape:
            if self.completer() and self.completer().popup().isVisible():
                self.completer().popup().hide();event.accept();return
            self.cancel_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def word_range(self):
        """Selection, or the word under the cursor, as (start, end)."""
        from ..search.expression import parse_expression

        if self.hasSelectedText():
            return self.selectionStart(), self.selectionEnd()
        text = self.text()
        position = self._python(self.cursorPosition())
        for token in parse_expression(text).tokens:
            if token.kind in {'WORD', 'PHRASE'} and token.span.start <= position <= token.span.end:
                return tuple(len(text[:offset].encode('utf-16-le')) // 2
                             for offset in (token.span.start, token.span.end))
        return None

    def operator_actions(self):
        from ..search.expression import interface_operators

        found = self.word_range()
        actions = []
        # Auftrag 44 Nacharbeit (5, Entwurf 0500d Bild 14): Funktionsform; „Begriff“ ist eingefügter Platzhalter.
        language = interface_operators()
        term = SearchBarTexts.tr("term", "placeholder for an alternative word")
        for key, label, build in (
            ("exclude", SearchBarTexts.tr("Exclude"), lambda w: (language.call('NOT', (w,)), None)),
            ("alternative", SearchBarTexts.tr("Add alternative"), lambda w: (language.call('OR', (w, term)), term)),
            ("phrase", SearchBarTexts.tr("As a phrase"), lambda w: ('"' + w.strip('"') + '"', None)),
            ("prefix", SearchBarTexts.tr("Word prefix (*)"), lambda w: (w.rstrip("*") + "*", None)),
        ):
            action = QAction(label, self)
            action.setData(key)
            set_enabled(action, found is not None)
            if found:
                action.triggered.connect(
                    lambda checked=False, b=build, r=found: self.rewrite_word(r, b)
                )
            actions.append(action)
        return actions

    def rewrite_word(self, span, build):
        start, end = span
        word = self.text()[self._python(start):self._python(end)]
        replacement, placeholder = build(word)
        self.replace_range(start, end, replacement, placeholder, track=True)

    def _python(self, units):
        return len(self.text().encode('utf-16-le')[:units * 2].decode('utf-16-le', errors='ignore'))

    def replace_range(self, start, end, replacement, placeholder=None, *, track=False):
        """Bereich ersetzen wie Tippen (Runde S-c3, 2): über Auswahl und ``insert``, damit Strg+Z den
        Befehl in einem Schritt zurücknimmt und Strg+Y ihn wiederholt; ``insert`` meldet ``textEdited``.
        Ohne Auswahl fasst QLineEdit Tippen und Einfügen an derselben Stelle zu einem Schritt zusammen;
        ein Sprung des Cursors trennt sie."""
        other = 0 if start else len(self.text())
        if other != start:
            self.setCursorPosition(other)
        self.setCursorPosition(start)
        self.setSelection(start, end - start)
        self.insert(replacement)
        if placeholder and placeholder in replacement:
            offset = start + len(replacement[:replacement.rindex(placeholder)].encode('utf-16-le')) // 2
            self.setSelection(offset, len(placeholder.encode('utf-16-le')) // 2)
            if track:
                # Auftrag 44 Runde 3 (5): eingefügte Platzhalter führt ``kit.SearchField`` (``mark_inserted``).
                first = self._python(offset)
                self.mark_inserted(first, first + len(placeholder))
        else:
            self.setCursorPosition(start + len(replacement.encode('utf-16-le')) // 2)
        self.setFocus()

    def insert_pattern(self, pattern, placeholder=None):
        """Insert at the cursor, separated by spaces, and select the placeholder; it counts as an
        inserted placeholder like the context menu's (Auftrag 44, Runde 2, Punkt 4)."""
        if self.hasSelectedText():
            start = self.selectionStart()
            end = self.selectionEnd()
        else:
            start = end = self.cursorPosition()
        text = self.text()
        first, last = self._python(start), self._python(end)
        before = " " if first and not text[first - 1].isspace() else ""
        after = " " if last < len(text) and not text[last].isspace() else ""
        replacement = before + pattern + after
        self.replace_range(start, end, replacement, placeholder, track=True)

    def extend_context_menu(self, menu):
        """Operator-Einträge über den Bearbeiten-Einträgen (kit.SearchField hängt das Wortmenü darüber)."""
        first = menu.actions()[0] if menu.actions() else None
        for action in self.operator_actions():
            menu.insertAction(first, action)
        menu.insertSeparator(first)


class QLabelText:
    @staticmethod
    def plain(markup):
        return html.unescape(re.sub(r"<[^>]+>", "", markup))


class SearchBar(SubmittedMarks, QWidget):
    help_requested = Signal()
    correction_requested = Signal(str)
    syntax_blocked_changed = Signal()

    def __init__(self, config, *, window_width, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(self)
        set_margins(layout, 'flat')
        set_spacing(layout, compact=False)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.search_input = SearchInput()
        self.search_input.help_requested.connect(self.help_requested.emit)
        self.mode = ModeSelector()
        self.mode.setCurrentIndex(max(0, self.mode.findData(config.default_mode)))
        self.expand_check = Button()
        self.expand_check.setText(SearchBarTexts.tr("Related terms"))
        self.expand_check.setCheckable(True)
        self.related_count=0
        self.expand_check.setChecked(config.expand_default)
        self.expand_check.toggled.connect(lambda *_: self.mode.refresh())
        self.search_button = Button(SearchBarTexts.tr("Search"),primary=True)
        self.search_button.setObjectName("searchButton")
        self.search_button.setMinimumHeight(SEARCH_HEIGHT)
        # Internal action preserves the window's cancellation state without a
        # second visible stop button. Esc is the keyboard action.
        self.cancel_button = QAction(self)
        self.cancel_button.setVisible(False)
        set_enabled(self.cancel_button, False)
        self.row = row
        input_column=QVBoxLayout()
        set_margins(input_column,'flat')
        set_spacing(input_column,compound=True)
        input_column.addWidget(self.search_input)
        # Auftrag 44 Nacharbeit (1): Syntaxhinweis im schwebenden Kästchen des Feldes
        # (``SearchField.set_hint``), keine eigene Zeile mehr; Suchleiste und Filterzeile bleiben stehen.
        self._field_parse = (None, None)
        self._typed_names = (None, None)
        self._syntax_marks = ('', ())
        self.syntax_blocked = False
        self.submitted_errors = ('', ())
        # Nacharbeit (5): mit unverändertem Platzhalter gesucht (Feldtext, Bereiche).
        self.searched_placeholders = ('', ())
        self.spelling_notice = QWidget()
        spelling_layout = QHBoxLayout(self.spelling_notice)
        set_margins(spelling_layout, 'flat')
        set_spacing(spelling_layout, compound=True)
        # Teil R7 (Entwurf 0452c): Wörter, Korrekturen und ähnliche Begriffe stehen in der Zeile
        # „Gesucht wird:“ (``word_line``); „Alle Korrekturen übernehmen“ entfällt. Hier bleibt nur
        # der Hinweis auf wenige Treffer.
        spelling_layout.addStretch()
        # Teil M2: „Nur <n> Treffer ·“ und Link „Ähnliche Begriffe einschalten“, ohne Probesuche.
        self.few_text = Hint('')
        self.few_text.hide()
        spelling_layout.addWidget(self.few_text)
        self.few_notice = Link('')
        self.few_notice.hide()
        spelling_layout.addWidget(self.few_notice)
        self.word_terms = ('', ())
        self.word_info = ('', {})
        self.spelling_notice.hide()
        row.addLayout(input_column,1)
        row.addWidget(self.mode,0,Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.expand_check,0,Qt.AlignmentFlag.AlignTop)
        self.button_column=QVBoxLayout()
        self.button_column.setProperty("_searchAction",True)
        self.button_column._button_reason=True
        set_margins(self.button_column, 'flat')
        set_spacing(self.button_column, compact=False)
        self.button_column.addWidget(self.search_button)
        row.addLayout(self.button_column)
        row.setAlignment(self.button_column,Qt.AlignmentFlag.AlignTop)
        self.sync_control_sizes()
        # Teil R7 (Entwurf 0452c): eine Zeile „Gesucht wird:“ mit klickbaren Wörtern und gedämpftem
        # Rest ersetzt den Satz (InterpretationLine) und die Zeile „Suchwörter“. Sie steht wie der
        # Satz am Ende der Filterzeile.
        # Auftrag 44 O2 (1, 2): Formel mit eigenen Trennzeichen, höchstens zwei Zeilen, dann „…“ und
        # die ganze Formel im Tooltip (kit.WordLine).
        self.word_line = WordLine(SearchBarTexts.tr("Searching for:"), separator=None, max_lines=2)
        self.word_line.setProperty('flowTail', True)
        self.word_line.setProperty('flowFill', True)
        self.word_line.setProperty('flowFlexible', True)
        self.word_line.setAccessibleName(SearchBarTexts.tr("Searching for"))
        self.word_line.menu_requested.connect(self.word_requested)
        self.word_formula = None
        # Auftrag 44 O3 (3): ``(Text, Anzahl)`` der ähnlichen Begriffe, die die Länge nicht mehr zuließ.
        self.omitted_terms = ('', 0)
        self.date_spans = {}
        self.sentence = ''
        self.words_provider = None
        self.words_rendered = None  # Ablauf bindet Menüs und Unterstreichung an die neuen Wörter
        self.word_text = ''
        self.word_scope = ''
        # Auftrag 44 Nacharbeit (8): sichtbar nur Abweichungen von der Voreinstellung; der volle Umfang
        # steht immer im Tooltip der Zeile (``WordLine.set_tooltip``, Runde 3).
        self.default_mode = getattr(config, 'default_mode', 'all') or 'all'
        self.word_scope_full = ''
        # Abnahme S-d, Punkt 8: setzt ``RelatedFlow`` (Einstellung, Suchbereich, Wörter nach Punkt 2).
        # Abnahme S-d/S-e, Punkt 8: Teil „Schreibweisen …“ der Zeile „Gesucht wird“ (leer = keiner).
        self.spellings_note = lambda text, mode, exact_terms=(): ''
        # At most one notice at a time.
        self.notice = Hint()
        self.notice.setWordWrap(True)
        self.notice.setMaximumHeight(self.fontMetrics().lineSpacing() * 2 + 3)
        self.notice.setTextFormat(Qt.TextFormat.RichText)
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.notice.linkActivated.connect(self.correction_requested.emit)
        self.notice.hide()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(250)
        self.sentence = ""
        self.search_input.textChanged.connect(lambda *_: self.timer.start())
        self.search_input.textChanged.connect(self.update_operator_hint)
        self.search_input.cursorPositionChanged.connect(self.update_operator_hint)
        # Auftrag 44 Nacharbeit (2): Liste der Funktionsnamen beim Tippen eines Wortes in Großbuchstaben.
        self.search_input.textChanged.connect(self.clear_function_names)
        self.search_input.textEdited.connect(self.update_function_names)
        self.search_input.cursorPositionChanged.connect(self.follow_function_names)
        # Auftrag 44 O2 (5, 6): Zeichenpaar am Cursor, alte Operatoren und Platzhalter im Feld.
        self.search_input.textChanged.connect(self.update_field_highlights)
        self.search_input.textChanged.connect(self.drop_submitted_errors)
        self.search_input.inserted_changed.connect(self.update_field_highlights)
        self.search_input.cursorPositionChanged.connect(self.update_field_highlights)
        self.search_input.installEventFilter(self)
        self.details = {}

    def sync_control_sizes(self, *, force=False):
        from .theme import matching_control_sizes
        controls=[self.search_input,self.mode,self.search_button,self.expand_check]
        saved=getattr(self,'saved_button',None)
        if saved is not None:controls.append(saved)
        owner=self.parentWidget()
        width=owner.width() if owner is not None else self.width()
        compact=width<self.fontMetrics().horizontalAdvance('M')*80
        if self.mode.compact != compact:
            self.mode.compact = compact
            self.mode.refresh()
        self.compact = compact
        for control in getattr(self,'compact_hide',()):control.setVisible(not self.compact)
        saved=getattr(self,'saved_button',None)
        host=getattr(self,'compact_host',None)
        if saved is not None and host is not None and getattr(self,'_secondary',None)!=self.compact:
            self._secondary=self.compact
            self.row.removeWidget(saved);host.removeWidget(saved)
            (host if self.compact else self.row).addWidget(saved)
        caption=self.button_caption(bool(self.search_button.property('dirty')))
        geometry = (width, self.width(), compact, self.mode.text(), self.expand_check.text(), saved)
        if not force and getattr(self, '_measured_geometry', None) == geometry:
            if self.search_button.text() != caption:
                self.search_button.setText(caption)
            return
        self._measured_geometry = geometry
        observations.count('suchleiste_neu_gemessen')
        self.search_button.setText(caption)
        matching_control_sizes(controls,compact=self.compact)
        from .theme import SPACE
        from PySide6.QtWidgets import QStyle
        texts=(SearchBarTexts.tr("Search"),SearchBarTexts.tr("Cancel"),SearchBarTexts.tr("Search again")) if self.compact else (SearchBarTexts.tr("Search"),SearchBarTexts.tr("Cancel"),SearchBarTexts.tr("Update search"))
        width=max(self.search_button.fontMetrics().horizontalAdvance(text) for text in texts)
        width+=SPACE*2+self.style().pixelMetric(QStyle.PixelMetric.PM_ButtonMargin)*2
        # Teil P7: Symbol und Abstand zählen mit; je Beschriftung die Breite des Knopfs selbst messen.
        button=self.search_button
        self.search_button.setFixedWidth(max(width,*(self.button_width(button,text) for text in texts)))
        button.setText(caption)

    @staticmethod
    def button_width(button,text):
        current=button.text();button.setText(text)
        try:
            button.setMinimumWidth(0);button.setMaximumWidth(16777215)
            return button.sizeHint().width()
        finally:
            button.setText(current)

    def add_saved_button(self,button,compact_host=None):
        self.saved_button=button;self.compact_host=compact_host;self._secondary=None;self.row.addWidget(button,0,Qt.AlignmentFlag.AlignTop)
        self.sync_control_sizes()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"search_button"):self.sync_control_sizes()

    def changeEvent(self,event):
        super().changeEvent(event)
        from PySide6.QtCore import QEvent
        if event.type() in (QEvent.Type.FontChange,QEvent.Type.StyleChange) and hasattr(self,'search_button'):
            QTimer.singleShot(0, self, lambda: self.sync_control_sizes(force=True))

    @property
    def interpretation(self):
        """Früherer Name der Zeile unter der Suche (jetzt ``word_line``)."""
        return self.word_line

    def eventFilter(self, watched, event):
        event_type = event.type()
        if watched is self.search_input:
            if event_type == QEvent.Type.FocusIn:
                self.update_operator_hint()
                self.update_field_highlights()
            elif event_type == QEvent.Type.FocusOut:
                # Das Kästchen blendet ``kit.SearchField`` ohne Fokus selbst aus (auch beim Schließen).
                self.update_field_highlights()
        return super().eventFilter(watched, event)

    def update_operator_hint(self):
        """Hinweis zur innersten Funktion am Cursor im Kästchen des Feldes, ausgerichtet am Funktionsnamen
        (Entwurf 0500d, Bild 11 und 12)."""
        from .search_operator_hint import operator_hint_at

        field = self.search_input
        hint, anchor = '', None
        if '(' in field.text():
            hint, anchor = operator_hint_at(self.field_expression().tokens, self.field_cursor())
        field.set_hint(hint, anchor)

    def operator_hint_text(self):
        """Angezeigter Hinweis als Klartext (leer, wenn das Kästchen ihn nicht zeigt)."""
        return self.search_input.popup_state()['hinweis']

    def clear_function_names(self, text):
        """Text ohne Tippen geändert (``setText``, Verlauf): keine Liste. Tippen meldet ``textEdited``
        mit demselben Text; die Reihenfolge der beiden Signale spielt so keine Rolle."""
        if text != self._typed_names[0]:
            self._typed_names = (None, None)
            self.search_input.set_completions(())

    def update_function_names(self, _signal_text=None):
        """Runde 2 (2): Text und Cursor aus dem Feld; der Text aus ``textEdited`` kann älter sein, wenn ein
        früher verbundener Empfänger das Wort schon ersetzt hat (0480/2, „rechung “ → „Rechnung “)."""
        from .search_operator_hint import completion_at

        field = self.search_input
        text = field.text()
        names, start, end = completion_at(text, min(self.field_cursor(), len(text)), self.field_expression().tokens)
        self._typed_names = (text, (start, end) if names else None)
        field.set_completions(names, start, end, suffix='(')

    def follow_function_names(self, *_):
        """Verlässt der Cursor das angefangene Wort, schließt die Liste."""
        text, span = self._typed_names
        if span is None:
            return
        cursor = self.field_cursor()
        if text != self.search_input.text() or not span[0] < cursor <= span[1]:
            self._typed_names = (None, None)
            self.search_input.set_completions(())

    def field_expression(self):
        """Parsed search field text, kept until the text changes."""
        from ..search.expression import parse_expression

        text = self.search_input.text()
        if text != self._field_parse[0]:
            self._field_parse = text, parse_expression(text)
        return self._field_parse[1]

    def field_cursor(self):
        """Cursor as a Python character offset (QLineEdit reports UTF-16 offsets)."""
        field = self.search_input
        return len(field.text().encode('utf-16-le')[:field.cursorPosition() * 2].decode('utf-16-le', errors='ignore'))

    def update_field_highlights(self):
        """Auftrag 44 O2 (5, 6): ``pair``, ``operator`` and ``placeholder`` of kit.SearchField."""
        from .search_pairs import legacy_operators, pair_at

        field = self.search_input
        if not hasattr(field, 'set_highlights'):
            return
        expression = self.field_expression()
        field.set_highlights('operator', legacy_operators(expression.tokens))
        searched = self.searched_placeholder_spans()
        inserted = [span for span in self.inserted_placeholders() if span not in searched]
        field.set_highlights('placeholder', [*((span.start, span.end) for span in expression.placeholders), *inserted])
        field.set_highlights('pair', pair_at(expression.tokens, self.field_cursor()) if field.hasFocus() else ())
        # Auftrag 44 Nacharbeit (6): Funktionsnamen (``ODER(``) fett; alte Schreibweisen bleiben ``operator``.
        field.set_highlights('function', [(token.span.start, token.span.end) for token in expression.tokens
                                          if token.kind == 'CALL'])

    @property
    def syntax_marks(self):
        text, ranges = self._syntax_marks
        return ranges if text == self.search_input.text() else ()

    def set_syntax_errors(self, errors):
        blocked = bool(errors)
        if blocked or self.syntax_blocked:
            ranges = tuple((error.start, error.end) for error in errors if error.start < error.end)
            marks = self.search_input.text(), ranges
            if marks != self._syntax_marks:
                self._syntax_marks = marks
                # Auftrag 44 O2 (3): Fehlerbereich als eigene Art; die Wellenlinie bleibt Tippfehlern.
                self.apply_error_marks()
        if blocked != self.syntax_blocked:
            self.syntax_blocked = blocked
            self.syntax_blocked_changed.emit()

    def word_requested(self, key):
        if key.startswith('date:'):
            self.link(key)

    def render_words(self):
        """Zeile „Gesucht wird:“ neu aufbauen (Wörter über ``words_provider``, sonst wie getippt).

        Auftrag 44 Nacharbeit (3, 4): Unfertige Eingabe zeigt „(noch keine Suche)“; erst nach dem Abschicken
        steht die Fehlermeldung als ``error`` statt der Wörter. „Klammer ergänzt“ folgt als ``notice``."""
        from ..search.expression import parse_expression
        from .search_formula import completion_notices, typed_items

        from .search_placeholders import mask

        text = self.word_text
        self.word_formula = None
        notes = []
        searched = self.searched_placeholder_spans()
        if searched and self.search_input.text().strip() == text:
            # Nacharbeit (5, Entwurf 0500d Bild 15): gesucht ohne den Platzhalter; Formel ohne ihn, Meldung rot.
            raw = self.search_input.text()
            lead = len(raw) - len(raw.lstrip())
            notes = [{'text': SearchBarTexts.tr("“%1” is a placeholder and is not searched")
                      .replace('%1', raw[start:end]), 'kind': 'error'} for start, end in searched]
            text = mask(raw, searched)[lead:lead + len(text)]
        expression = parse_expression(text, dates=True)
        blocked = expression.root is None and not expression.dates and any(
            diagnostic.blocking for diagnostic in expression.diagnostics)
        errors = self.shown_errors()
        empty = SearchBarTexts.tr("nothing entered yet")
        if errors:
            items = [{'text': errors[0].meaning, 'kind': 'error', 'tooltip': errors[0].meaning}]
        elif blocked:
            items, empty = [], SearchBarTexts.tr("(no search yet)")
        else:
            if self.words_provider is not None:
                items = self.words_provider(text)  # setzt ``word_formula``
            else:
                items, self.word_formula = typed_items(text)
            if items:
                items = [*items, *completion_notices(expression), *notes]
        self.word_line.set_words(items)
        self.word_line.set_full_text(self.word_formula)
        self.word_line.set_scope(' · '.join(part for part in (self.omitted_note(text), self.word_scope) if part))
        self.word_line.set_tooltip(self.word_scope_full)
        self.word_line.set_empty('' if items else empty)
        if self.words_rendered is not None:
            self.words_rendered(text)

    def omitted_note(self, text):
        omitted_text, count = self.omitted_terms
        if not count or omitted_text != text:
            return ''
        return SearchBarTexts.tr("%n related term(s) left out: search text too long", "", count)

    def link(self, target):
        if target.startswith("fix:"):
            self.correction_requested.emit(target)
            return
        detail = self.details.get(target)
        if detail:
            self.show_notice(html.escape(detail), "info")

    def show_interpretation(self, segments, query=None, directory=None, source_note="", *, shared_omitted=False):
        """ "Gesucht wird: …" for search text and NAS filters (round 2, 3.2).

        One sentence in the real logic: space and AND read "und", groups
        "(A oder B)". Dates link to their explanation.
        """
        from ..search.interpretation import describe, DATE
        from ..search.condition_text import _join, condition_sentence
        from ..search.nas_query import thaw

        self.details = {}
        words = []
        date_links = []
        dates = [s for s in segments if s.kind == DATE]
        # Teil R7: Datumswörter in der Zeile „Gesucht wird:“ (Stelle im getrimmten Text → Schlüssel, Erklärung).
        raw = self.search_input.text()
        lead = len(raw) - len(raw.lstrip())
        self.date_spans = {(segment.start - lead, segment.end - lead): (f'date:{index}', segment.detail)
                           for index, segment in enumerate(dates)}
        operator_words = {
            "and": SearchBarTexts.tr("and"),
            "or": SearchBarTexts.tr("or"),
            "not": SearchBarTexts.tr("without"),
            "required": "",
        }

        def joined_term(term):
            return SearchBarTexts.tr("%1 (as one term)").replace("%1", term)

        for value, role in describe(segments, words=operator_words, joined_term=joined_term):
            if role == "operator":
                words.append("<b>" + html.escape(value) + "</b>")
            elif role == "date":
                index = len(self.details)
                segment = dates[index] if index < len(dates) else None
                key = f"date:{index}"
                if segment:
                    self.details[key] = segment.detail
                date_filter = SearchBarTexts.tr("%1 → date filter").replace("%1", value.split(" → ")[0])
                date_links.append(
                    f'<a href="{key}">{html.escape(date_filter)}</a>'
                )
            elif role == "group":
                words.append(html.escape(value))
            else:
                shown = value if value.startswith('"') else SearchBarTexts.tr("“%1”").replace("%1", value)
                # Teil M2: Zusätze aus der Zeile „Suchwörter“ in Klammern.
                extra = query.word_additions(value) if query is not None and hasattr(query, 'word_additions') else ()
                if extra:
                    shown += SearchBarTexts.tr(" (or %1)").replace("%1", ", ".join(extra))
                words.append(html.escape(shown))
        text = " ".join(words).replace("( ", "(").replace(" )", ")")
        filters = list(date_links)
        kind = "all"
        if query is not None:
            kind = query.kind
            for item in query.summary_items(directory):
                if item.key == "kind":
                    continue
                if item.key == "criterion":
                    part = condition_sentence(
                        thaw(query.extra_criteria[item.index]), directory
                    )
                else:
                    part = item.text
                or_word = operator_words["or"]
                filters.append(html.escape(part).replace(f" {or_word} ", f" <b>{or_word}</b> "))
        self.word_text = self.search_input.text().strip()
        if not text and not filters:
            self.sentence = ""
            self.word_scope = ''
            self.word_scope_full = ''
            self.render_words()
            return
        mode_words = {
            "all": SearchBarTexts.tr("in name or content"),
            "name": SearchBarTexts.tr("in the filename"),
            "content": SearchBarTexts.tr("in the content"),
        }
        kind_words = {
            "all": SearchBarTexts.tr("files and folders"),
            "files": SearchBarTexts.tr("files"),
            "directories": SearchBarTexts.tr("folders"),
        }
        sentence = html.escape(kind_words.get(kind, kind_words["all"]))
        if text:
            mode = query.mode if query is not None else self.mode.currentData()
            sentence += (SearchBarTexts.tr(" with %1 %2")
                         .replace("%2", html.escape(mode_words.get(mode, mode_words["all"]))).replace("%1", text))
            if self.expand_check.isChecked() and self.related_count:
                sentence += SearchBarTexts.tr(" and %1 related terms").replace("%1", str(self.related_count))
        if filters:
            and_word = operator_words["and"]
            joined = _join(filters, and_word).replace(f" {and_word} ", f" <b>{and_word}</b> ")
            sentence += (", " if text else SearchBarTexts.tr(" with ")) + joined
        if source_note:
            sentence += " " + html.escape(source_note)
        prefix = (SearchBarTexts.tr("After “Update search”: %1.")
                  if getattr(self, "draft_query", False) else SearchBarTexts.tr("Searching for: %1."))
        html_text = prefix.replace("%1", sentence)
        self.sentence = QLabelText.plain(html_text)
        # Teil R7: gedämpfter Rest der Zeile – Suchart, Art, Filter, Quellen (Wörter stehen davor).
        mode = query.mode if query is not None else self.mode.currentData()
        mode_words = mode_words.get(mode, mode_words['all'])
        spellings = spellings_off = ''
        # Abnahme S-d und S-e, Punkt 8 (Entwurf 0520, Legende 1): beim Suchbereich die Schreibweisen.
        # Runde 2 (5): nur im Tooltip; in der Zeile „ohne Schreibweisen“, wenn „wie getippt“ (zitiert) sie abschaltet.
        if text:
            typed = self.search_input.text().strip()
            searched = (getattr(query, 'text', '') or typed).strip()
            spellings = self.spellings_note(searched, mode, query.exact_terms if query is not None else ())
            if not spellings and self.spellings_note(typed, mode, ()):
                spellings_off = SearchBarTexts.tr("without spellings")
        rest = [SearchBarTexts.tr("only %1").replace('%1', kind_words.get(kind, ''))] if kind != 'all' else []
        rest.extend(QLabelText.plain(part) for part in filters)
        source = (source_note or '').strip()
        if source.startswith('(') and source.endswith(')'):
            source = source[1:-1]
        full = [mode_words if text else '', spellings, *rest, source]
        self.word_scope_full = ' · '.join(part for part in full if part)
        # Auftrag 44 Nacharbeit (8): Suchart und Quellen nur bei Abweichung von der Voreinstellung, kurz.
        shown_mode = ''
        if text and mode != self.default_mode:
            shown_mode = mode_words if mode == 'all' else SearchBarTexts.tr("only %1").replace('%1', mode_words)
        shown = [shown_mode, spellings_off, *rest, self.source_deviation(query, shared_omitted)]
        self.word_scope = ' · '.join(part for part in shown if part)
        self.render_words()

    @staticmethod
    def source_deviation(query, shared_omitted):
        """Kurzform der Quellen, wenn sie von der Voreinstellung abweichen (sonst leer)."""
        if query is not None and getattr(query, 'labels', ()):
            return SearchBarTexts.tr("only Synology Drive")
        if shared_omitted:
            return SearchBarTexts.tr("“Shared with me” left out")
        return ''

    def show_notice(self, text, level):
        if not text:
            self.notice.hide()
            self.notice.setText("")
            return
        # Runde S-a1 (3): Wort statt „✖“/„⚠“ (Zeichen ohne Glyphe kosten unter Windows rund 400 ms).
        template = {"error": SearchBarTexts.tr("Error: %1"),
                    "warning": SearchBarTexts.tr("Notice: %1"), "info": "%1"}[level]
        self.notice.set_tone({"error":"error", "warning":"warning"}.get(level,"muted"))
        self.notice.setProperty("level", level)
        self.notice.setToolTip("")
        from .theme import rich_text
        rich_text(self.notice, template.replace("%1", text))
        self.notice.show()

    def set_searching(self, searching):
        self.searching=bool(searching)
        self.set_dirty(bool(self.search_button.property("dirty")))

    def search_button_mode(self, dirty=None):
        if dirty is None:
            dirty = self.search_button.property("dirty")
        if getattr(self, "searching", False) and not (dirty and getattr(self, "searchable", True)):
            return "cancel"
        return "update" if dirty else "search"

    def button_caption(self, dirty):
        mode = self.search_button_mode(dirty)
        if mode == "cancel":
            return SearchBarTexts.tr("Cancel")
        if mode == "update":
            return SearchBarTexts.tr("Search again") if getattr(self, "compact", False) else SearchBarTexts.tr("Update search")
        return SearchBarTexts.tr("Search")

    def set_dirty(self, dirty, searchable=None):
        if searchable is not None:
            self.searchable=bool(searchable)
        caption = self.button_caption(dirty)
        self.search_button.setProperty("dirty", dirty)
        self.search_button.set_attention(bool(dirty) and self.search_button_mode(dirty) != "cancel")
        if self.search_button.text() != caption:
            self.search_button.setText(caption)
