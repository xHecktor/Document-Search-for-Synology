"""Line that explains the search text word by word."""
from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (QLabel, QSizePolicy, QWidget)
from . import tokens
from .style import font, styled
from .buttons import ChoiceLink
from .menus import menu_mark
from .search_field import _wavy
from .texts import ElidedLabel, Hint


class KitTexts(QObject):
    pass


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
        return {'text': scope.text(), 'visible': visible, 'shown': scope.shown_text() if visible else '',
                'shortened': visible and scope.is_elided(),
                'position': {'x': geometry.x(), 'y': geometry.y(), 'width': geometry.width(), 'height': geometry.height()},
                'right_in_field': geometry.right() < self.width(), 'tooltip': self.tooltip()}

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
