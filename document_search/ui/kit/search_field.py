"""Search field with marked words, suggestions and hints."""
from PySide6.QtCore import QObject, QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (QLabel, QLineEdit,
                               QWidget)
from . import tokens
from .style import font, styled
from .fields import TextField


class KitTexts(QObject):
    pass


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
            rect = {'x': origin.x(), 'y': origin.y(), 'width': popup.width(), 'height': popup.height()}
        hint = QTextDocumentFragment.fromHtml(self._hint).toPlainText() if self._hint else ''
        return {'visible': visible, 'notice': hint if visible and popup.hint_shown() else '',
                'list': list(self._completions) if visible and self._completions else [],
                'chosen': self.current_completion() if visible else None, 'position': rect}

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
