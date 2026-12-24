"""Fortschritt, Reiter, Listen, Textflächen und Auswahlpunkte.

Alle Bausteine sind Unterklassen der Qt-Klassen und behalten deren
Schnittstelle (``setRange``, ``addTab``, ``addItem``, ``setPlainText`` …).
Bestehender Code und Testlauf-Abfragen (``findChildren(QProgressBar)``)
funktionieren deshalb unverändert, wenn ein Fenster umgestellt wird.
"""

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPalette, QPen
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QListView, QListWidget, QListWidgetItem, QPlainTextEdit,
                               QHBoxLayout, QProgressBar, QRadioButton, QSizePolicy, QStackedWidget, QStyle,
                               QStyleOptionButton, QStyleOptionViewItem, QStyledItemDelegate, QTabBar, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from . import tokens
from .style import font, styled
from .table import KitDelegate


class KitTexts(QObject):
    pass


# ---------------------------------------------------------------- Fortschritt

class ProgressBar(QProgressBar):
    """Fortschrittsbalken 6 px, Ecken rund, Füllung in Akzentfarbe.

    Bestimmt mit ``setRange(0, n)``/``setValue``, unbestimmt mit
    ``set_busy(True)`` oder ``setRange(0, 0)`` (wandernder Abschnitt).
    ``text=True`` zeigt ``text()`` (also ``setFormat``, z. B.
    ``'%v / %m Dateien'``) gedämpft rechts neben dem Balken; ohne Text bleibt
    die Zeile so hoch wie der Balken. Gezeichnet wird ohne Stylesheet, damit
    hell und dunkel und die Animation auf allen Stilen gleich aussehen.
    """
    HEIGHT = tokens.PROGRESS_BAR
    STEP_MS = 40

    def __init__(self, parent=None, *, busy=False, text=False):
        super().__init__(parent)
        self.setTextVisible(text)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        font(self, tokens.FONT_SMALL)
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(self.STEP_MS)
        self._timer.timeout.connect(self._advance)
        self._fit_height()
        if busy:
            self.set_busy(True)
        styled(self, 'progress')

    def kit_style(self, p):
        return None

    def set_busy(self, busy):
        """Unbestimmter Fortschritt an oder aus (aus: Bereich 0 bis 100)."""
        if busy:
            self.setRange(0, 0)
        elif self.is_busy():
            self.setRange(0, 100)
        self._sync_timer()

    def is_busy(self):
        return self.minimum() == 0 and self.maximum() == 0

    def setTextVisible(self, visible):
        super().setTextVisible(visible)
        self._fit_height()

    def _fit_height(self):
        line = self.fontMetrics().height() if self.isTextVisible() else 0
        self.setFixedHeight(max(self.HEIGHT, line))

    def _sync_timer(self):
        running = self.is_busy() and self.isVisible()
        if running and not self._timer.isActive():
            self._timer.start()
        elif not running and self._timer.isActive():
            self._timer.stop()

    def _advance(self):
        if not self.is_busy() or not self.isVisible():
            self._timer.stop()
            return
        self._phase = (self._phase + 0.02) % 1.0
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._sync_timer()

    def text_width(self):
        if not self.isTextVisible() or not self.text():
            return 0
        return self.fontMetrics().horizontalAdvance(self.text()) + tokens.SPACE_M

    def bar_rect(self):
        width = max(0, self.width() - self.text_width())
        top = (self.height() - self.HEIGHT) / 2
        return QRectF(0, top, width, self.HEIGHT)

    def chunk_rect(self):
        """Gefüllter Teil (bestimmt) oder wandernder Abschnitt (unbestimmt)."""
        bar = self.bar_rect()
        if self.is_busy():
            length = bar.width() * 0.3
            left = bar.left() - length + (bar.width() + length) * self._phase
            start, end = max(bar.left(), left), min(bar.right(), left + length)
            return QRectF(start, bar.top(), max(0.0, end - start), bar.height())
        span = self.maximum() - self.minimum()
        share = 0.0 if span <= 0 else (self.value() - self.minimum()) / span
        return QRectF(bar.left(), bar.top(), bar.width() * min(1.0, max(0.0, share)), bar.height())

    def paintEvent(self, event):
        self._sync_timer()
        p = tokens.palette(self)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            radius = self.HEIGHT / 2
            painter.setBrush(p.color('divider' if self.isEnabled() else 'background'))
            painter.drawRoundedRect(self.bar_rect(), radius, radius)
            chunk = self.chunk_rect()
            if chunk.width() > 0:
                painter.setBrush(p.color('accent' if self.isEnabled() else 'border'))
                painter.drawRoundedRect(chunk, radius, radius)
            if self.text_width():
                painter.setPen(p.color('muted'))
                painter.setFont(self.font())
                area = self.rect().adjusted(self.width() - self.text_width() + tokens.SPACE_M, 0, 0, 0)
                painter.drawText(area, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.text())

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setHeight(self.height())
        return hint


# ---------------------------------------------------------------- Reiter

class Tabs(QTabWidget):
    """Reiter 32 px: Leiste auf Fensterfläche, gewählter Reiter in Kartenfarbe mit
    3-px-Akzentlinie oben (Vorlage „Meine Suchen“), Seite mit Rahmen.

    Schnittstelle wie ``QTabWidget`` (``addTab``, ``setTabText``,
    ``setTabVisible``, ``currentChanged``). ``frame=False``: Seiten ohne Rahmen
    und ohne Kartenfläche, z. B. wenn die Seite selbst eine Tabelle ist.
    """

    def __init__(self, parent=None, *, frame=True):
        super().__init__(parent)
        self.frame = frame
        self.setDocumentMode(not frame)
        self.tabBar().setDrawBase(False)
        self.tabBar().setExpanding(False)
        self.setUsesScrollButtons(True)
        font(self.tabBar(), tokens.FONT_BODY)
        styled(self, 'tabs')

    def kit_style(self, p):
        tab_height = tokens.HEIGHT_ROW
        pane = (f'QTabWidget::pane{{border:1px solid {p.border};background:{p.card};'
                f'border-radius:0 {tokens.RADIUS}px {tokens.RADIUS}px {tokens.RADIUS}px;top:-1px;}}'
                if self.frame else 'QTabWidget::pane{border:0;background:transparent;}')
        return (pane +
                f'QTabWidget>QTabBar{{background:transparent;}}'
                f'QTabWidget>QTabBar::tab{{background:{p.background};color:{p.muted};'
                f'border:1px solid {p.border};border-top:{tokens.SELECTION_BAR}px solid transparent;'
                f'border-bottom:0;padding:0 {tokens.SPACE_L}px;min-height:{tab_height - tokens.SELECTION_BAR}px;'
                f'margin-right:-1px;font-size:{tokens.FONT_BODY}px;}}'
                f'QTabWidget>QTabBar::tab:selected{{background:{p.card};color:{p.text};'
                f'border-top:{tokens.SELECTION_BAR}px solid {p.accent};font-weight:{tokens.WEIGHT_BOLD};}}'
                f'QTabWidget>QTabBar::tab:hover:!selected{{color:{p.text};}}'
                f'QTabWidget>QTabBar::tab:disabled{{color:{p.border};}}'
                f'QTabWidget>QTabBar::tab:focus{{color:{p.text};}}')


class _StripBar(QTabBar):
    """Reiterleiste, die Platz für den fett gesetzten gewählten Reiter einplant."""

    def tabSizeHint(self, index):
        size = super().tabSizeHint(index)
        text = self.tabText(index)
        bold = QFont(self.font())
        bold.setWeight(QFont.Weight.DemiBold)
        extra = QFontMetrics(bold).horizontalAdvance(text) - self.fontMetrics().horizontalAdvance(text)
        return QSize(size.width() + max(0, extra) + 2, size.height())

    def minimumTabSizeHint(self, index):
        return self.tabSizeHint(index)


class TabStrip(QWidget):
    """Reiterleiste ohne eigene Seitenfläche, Knöpfe des Reiters rechts daneben.

    Für Ansichten, deren Inhalt an anderer Stelle liegt (z. B. linke Tabelle
    eines Splitters), damit die Leiste keine eigene Zeile braucht und
    Nachbarbereiche auf gleicher Höhe beginnen (Auftrag 39, PDF-Prüfung).

    ``add(titel, seite=None, knöpfe=())`` liefert den Index. Die Knöpfe stehen
    linksbündig neben den Reitern und wechseln mit dem Reiter. ``stack`` ist
    ein ``QStackedWidget`` mit den Seiten; das Fenster setzt ihn dorthin, wo
    der Inhalt stehen soll, oder wertet nur ``currentChanged`` aus.
    ``trailing(widget)`` hängt rechtsbündig ein festes Element an.
    Reitertexte werden nie gekürzt, es gibt keine Pfeile in der Leiste.
    """
    currentChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(tokens.SPACE_L)
        self.bar = _StripBar(self)
        self.bar.setDrawBase(False)
        self.bar.setExpanding(False)
        self.bar.setUsesScrollButtons(False)
        self.bar.setElideMode(Qt.TextElideMode.ElideNone)
        self.bar.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        font(self.bar, tokens.FONT_BODY)
        self._row.addWidget(self.bar, 0, Qt.AlignmentFlag.AlignBottom)
        self._row.addStretch(1)
        self.stack = QStackedWidget()
        self._actions = []
        self.bar.currentChanged.connect(self._changed)
        styled(self, 'tab-strip')

    def kit_style(self, p):
        return (f'QTabBar{{background:transparent;}}'
                f'QTabBar::tab{{background:{p.background};color:{p.muted};'
                f'border:1px solid {p.border};border-top:{tokens.SELECTION_BAR}px solid transparent;'
                f'border-bottom:0;padding:0 {tokens.SPACE_L}px;'
                f'min-height:{tokens.HEIGHT_ROW - tokens.SELECTION_BAR}px;'
                f'margin-right:-1px;font-size:{tokens.FONT_BODY}px;}}'
                f'QTabBar::tab:selected{{background:{p.card};color:{p.text};'
                f'border-top:{tokens.SELECTION_BAR}px solid {p.accent};font-weight:{tokens.WEIGHT_BOLD};}}'
                f'QTabBar::tab:hover:!selected{{color:{p.text};}}'
                f'QTabBar::tab:disabled{{color:{p.border};}}'
                f'QTabBar::tab:focus{{color:{p.text};}}')

    def add(self, title, page=None, buttons=()):
        actions = QWidget(self)
        row = QHBoxLayout(actions)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(tokens.SPACE_M)
        for button in buttons:
            row.addWidget(button)
        self._row.insertWidget(1 + len(self._actions), actions)
        self._actions.append(actions)
        self.stack.addWidget(page if page is not None else QWidget())
        index = self.bar.addTab(title)
        self._changed(self.bar.currentIndex(), notify=False)
        return index

    def trailing(self, widget):
        self._row.addWidget(widget)
        return widget

    def buttons(self, index):
        return self._actions[index]

    def _changed(self, index, notify=True):
        if index < 0 or index >= len(self._actions):
            return
        for position, actions in enumerate(self._actions):
            actions.setVisible(position == index)
        self.stack.setCurrentIndex(index)
        if notify:
            self.currentChanged.emit(index)

    def count(self):
        return self.bar.count()

    def currentIndex(self):
        return self.bar.currentIndex()

    def setCurrentIndex(self, index):
        self.bar.setCurrentIndex(index)

    def setTabText(self, index, text):
        self.bar.setTabText(index, text)
        self.bar.updateGeometry()

    def tabText(self, index):
        return self.bar.tabText(index)

    def setTabEnabled(self, index, enabled):
        self.bar.setTabEnabled(index, enabled)


# ---------------------------------------------------------------- Listen

class _ListMixin:
    """Einfache Liste mit Tabellen-Voreinstellung: Zeilen 28 oder 32 px,
    Auswahl wie in Tabellen (Fläche plus Balken links), Text gekürzt statt
    waagerechter Bildlauf. Eigene Delegaten (Navigation, Wörterbuch) bleiben
    möglich: ``setItemDelegate`` wie gewohnt."""

    def _kit_setup(self, row_height, multi, dividers):
        if row_height not in (tokens.HEIGHT_CONTROL, tokens.HEIGHT_ROW):
            raise ValueError('List rows are 28 or 32 px high')
        self.kit_row_height = row_height
        self.kit_dividers = dividers
        self.setUniformItemSizes(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if multi
                              else QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setItemDelegate(KitDelegate(self))
        styled(self, 'list')

    def kit_alignment(self, column):
        return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

    def first_visible_column(self):
        return 0

    def kit_style(self, p):
        return (f'QListView{{background:{p.card};color:{p.text};border:1px solid {p.border};'
                f'border-radius:{tokens.RADIUS}px;outline:0;font-size:{tokens.FONT_BODY}px;'
                f'selection-background-color:{p.selection};selection-color:{p.selection_text};}}')

    def rows_height(self, rows):
        """Höhe für genau ``rows`` Zeilen ohne Bildlauf (Rahmen eingerechnet)."""
        return rows * self.kit_row_height + 2 * self.frameWidth()


class List(_ListMixin, QListView):
    """``QListView`` mit Voreinstellung (``row_height=28|32``, ``multi``,
    ``dividers`` = Trennlinie unter jeder Zeile)."""

    def __init__(self, parent=None, *, row_height=tokens.HEIGHT_CONTROL, multi=False, dividers=False):
        QListView.__init__(self, parent)
        self._kit_setup(row_height, multi, dividers)


class ListWidget(_ListMixin, QListWidget):
    """``QListWidget`` mit Voreinstellung; Einträge über ``addItem`` wie gewohnt,
    Ankreuzfelder über ``item.setCheckState``."""

    def __init__(self, parent=None, *, row_height=tokens.HEIGHT_CONTROL, multi=False, dividers=False):
        QListWidget.__init__(self, parent)
        self._kit_setup(row_height, multi, dividers)


STEP_STATE_ROLE = Qt.ItemDataRole.UserRole + 40
STEP_OPTIONAL_ROLE = Qt.ItemDataRole.UserRole + 41
STEP_TONES = {'fertig': 'ready', 'warnung': 'warning'}


class _StepListDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(tokens.STEP_LIST_WIDTH, tokens.HEIGHT_ROW)

    def paint(self, painter, option, index):
        from . import icons
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text, opt.text = opt.text, ''
        widget = opt.widget
        widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)
        p = tokens.palette(widget)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        enabled = bool(index.flags() & Qt.ItemFlag.ItemIsEnabled)
        state = index.data(STEP_STATE_ROLE) or 'offen'
        tone = STEP_TONES.get(state)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        circle = QRectF(option.rect.left() + 12, option.rect.center().y() - 10, 20, 20)
        painter.setPen(QPen(p.color(tone or ('accent' if selected else 'border')), 1))
        painter.setBrush(p.color(tone or 'card'))
        painter.drawEllipse(circle)
        if tone:
            glyph = 'check' if state == 'fertig' else 'warning'
            painter.drawPixmap(int(circle.x() + 4), int(circle.y() + 4), icons.pixmap(glyph, p.on_accent, size=12))
        else:
            painter.setPen(p.color('accent' if selected else 'muted'))
            painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, str(index.row() + 1))
        label = QFont(option.font)
        label.setPixelSize(tokens.FONT_BODY)
        label.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Normal)
        painter.setFont(label)
        painter.setPen(p.color('text' if enabled else 'muted'))
        right = 8
        if index.data(STEP_OPTIONAL_ROLE):
            small = QFont(option.font)
            small.setPixelSize(tokens.FONT_SMALL)
            right += QFontMetrics(small).horizontalAdvance('optional') + tokens.SPACE_S
        area = option.rect.adjusted(40, 0, -right, 0)
        painter.drawText(area, Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(label).elidedText(text, Qt.TextElideMode.ElideRight, area.width()))
        if index.data(STEP_OPTIONAL_ROLE):
            painter.setFont(small)
            painter.setPen(p.color('muted'))
            painter.drawText(option.rect.adjusted(0, 0, -8, 0),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, 'optional')
        painter.restore()


class StepList(ListWidget):
    """Schrittleiste links in Assistenten (Einrichtungshilfe, „Konto
    hinzufügen“): Kreis mit Nummer, grüner Haken für ``fertig``, gelbes
    Warnzeichen für ``warnung``; „optional“ rechts; gesperrte Schritte
    gedämpft. ``StepList(('Konto', 'Anmeldung', 'Speicherorte'))``,
    ``set_state(i, 'offen'|'fertig'|'warnung')``, ``set_optional(i, bool)``,
    ``set_step_enabled(i, bool)``, ``select(i)``; Signal ``step_chosen(int)``
    bei Klick auf einen freigegebenen Schritt."""

    step_chosen = Signal(int)

    def __init__(self, steps, parent=None):
        super().__init__(parent, row_height=tokens.HEIGHT_ROW)
        self.setFixedWidth(tokens.STEP_LIST_WIDTH)
        self.setAccessibleName(KitTexts.tr('Steps'))
        self.setItemDelegate(_StepListDelegate(self))
        for name in steps:
            item = QListWidgetItem(name)
            item.setData(STEP_STATE_ROLE, 'offen')
            self.addItem(item)
        self.itemClicked.connect(lambda item: self.step_chosen.emit(self.row(item))
                                 if item.flags() & Qt.ItemFlag.ItemIsEnabled else None)

    def set_state(self, index, state):
        if state not in ('offen', 'fertig', 'warnung'):
            raise ValueError(f'Unknown step state: {state}')
        self.item(index).setData(STEP_STATE_ROLE, state)

    def state(self, index):
        return self.item(index).data(STEP_STATE_ROLE)

    def set_optional(self, index, optional):
        self.item(index).setData(STEP_OPTIONAL_ROLE, bool(optional))

    def set_step_enabled(self, index, enabled):
        flags = Qt.ItemFlag.ItemIsSelectable | (Qt.ItemFlag.ItemIsEnabled if enabled else Qt.ItemFlag.NoItemFlags)
        self.item(index).setFlags(flags)

    def select(self, index):
        self.setCurrentRow(index)


# ---------------------------------------------------------------- Textflächen

MONO = ['Cascadia Mono', 'Consolas', 'DejaVu Sans Mono', 'monospace']


def _text_sheet(selector, p, editable):
    focus = f'{selector}:focus{{border-color:{p.accent_line};}}' if editable else ''
    return (f'{selector}{{background:{p.card};color:{p.text};border:1px solid {p.border};'
            f'border-radius:{tokens.RADIUS}px;padding:{tokens.SPACE_XS}px {tokens.SPACE_S}px;'
            f'font-size:{tokens.FONT_BODY}px;'
            f'selection-background-color:{p.selection};selection-color:{p.selection_text};}}'
            f'{selector}:disabled{{background:{p.background};color:{p.muted};}}' + focus)


def _text_setup(widget, mono, wrap):
    if mono:
        value = QFont(widget.font())
        value.setFamilies(MONO)
        value.setPixelSize(tokens.FONT_SMALL)
        widget.setFont(value)
    else:
        font(widget, tokens.FONT_BODY)
    widget.setProperty('kitMono', bool(mono))
    widget.setLineWrapMode(type(widget).LineWrapMode.WidgetWidth if wrap else type(widget).LineWrapMode.NoWrap)


def _link_palette(widget, p):
    palette = widget.palette()
    for role in (QPalette.ColorRole.Link, QPalette.ColorRole.LinkVisited):
        palette.setColor(role, p.color('info'))
    widget.setPalette(palette)


class TextView(QTextBrowser):
    """Mehrzeiliger Text nur zum Lesen: Rich Text mit Verweisen
    (Änderungshinweise, Paketdetails, Textausschnitt). Externe Verweise
    öffnen im Browser (``links=False`` schaltet das ab). ``mono=True`` für
    Code oder Protokolle. Für große Klartexte (Lizenzen, Protokolle,
    Textvorschau) ``TextArea(read_only=True)`` nehmen.

    ``max_lines=n`` (Entwurf 0550, Fundstelle): so hoch wie der Text, höchstens
    ``n`` Zeilen, darüber Rollbalken; die Höhe folgt Text, Breite und Schrift.
    """

    def __init__(self, text='', parent=None, *, rich=True, mono=False, wrap=True, links=True, max_lines=None):
        super().__init__(parent)
        self._kit_html = None
        self.max_lines = max_lines
        _text_setup(self, mono, wrap)
        self.setOpenExternalLinks(links)
        self.setOpenLinks(links)
        styled(self, 'text-view')
        if max_lines is not None:
            if max_lines < 1:
                raise ValueError('max_lines must be at least 1')
            self.setSizePolicy(self.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Fixed)
            self.document().contentsChanged.connect(self._fit_lines)
        if text:
            self.setHtml(text) if rich else self.setPlainText(text)
        self._fit_lines()

    def _fit_lines(self):
        if self.max_lines is None:
            return
        document = self.document()
        document.setTextWidth(max(1, self.viewport().width()))
        line = QFontMetrics(self.font()).lineSpacing()
        margin = 2 * document.documentMargin()
        limit = self.max_lines * line + margin
        height = min(max(document.size().height(), line + margin), limit)
        self.setFixedHeight(int(height + 0.999) + 2 * self.frameWidth())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.max_lines is not None and event.size().width() != event.oldSize().width():
            self._fit_lines()

    def changeEvent(self, event):
        super().changeEvent(event)
        if self.max_lines is not None and event.type() == QEvent.Type.FontChange:
            self._fit_lines()

    def kit_style(self, p):
        return _text_sheet('QTextBrowser', p, False)

    def setHtml(self, html):
        # Qt legt die Verweisfarbe beim Einlesen fest; für einen späteren
        # Wechsel hell/dunkel wird der Quelltext neu eingelesen.
        self._kit_html = html
        super().setHtml(html)

    def setPlainText(self, text):
        self._kit_html = None
        super().setPlainText(text)

    def kit_refresh(self):
        p = tokens.DARK if tokens.is_dark(self) else tokens.LIGHT
        _link_palette(self, p)
        sheet = f'a{{color:{p.info};}}'
        if self.document().defaultStyleSheet() != sheet:
            self.document().setDefaultStyleSheet(sheet)
            if self._kit_html is not None:
                position = self.verticalScrollBar().value()
                super().setHtml(self._kit_html)
                self.verticalScrollBar().setValue(position)


class TextArea(QPlainTextEdit):
    """Mehrzeiliger Klartext: Eingabe (Standard) oder mit ``read_only=True``
    Anzeige großer Texte (Lizenz, Protokoll, Vorschau). ``lines`` legt die
    Mindesthöhe in Zeilen fest; ``mono=True`` Festbreitenschrift;
    ``wrap=False`` waagerechter Bildlauf statt Umbruch."""

    def __init__(self, text='', parent=None, *, placeholder='', read_only=False, mono=False, wrap=True, lines=4):
        super().__init__(parent)
        _text_setup(self, mono, wrap)
        self.setPlaceholderText(placeholder)
        self.setReadOnly(read_only)
        self.setTabChangesFocus(not read_only)
        if text:
            self.setPlainText(text)
        self.lines = lines
        self.setMinimumHeight(self.height_for_lines(lines))
        styled(self, 'text-area')

    def height_for_lines(self, lines):
        margins = self.contentsMargins()
        return (self.fontMetrics().lineSpacing() * lines + 2 * int(self.document().documentMargin())
                + margins.top() + margins.bottom() + 2 * tokens.SPACE_XS + 2)

    def kit_style(self, p):
        return _text_sheet('QPlainTextEdit', p, not self.isReadOnly())

    def setReadOnly(self, read_only):
        super().setReadOnly(read_only)
        if getattr(self, '_kit_dark', None) is not None:
            from .style import refresh
            refresh(self)


# ---------------------------------------------------------------- Auswahlpunkte

class RadioButton(QRadioButton):
    """Auswahlpunkt mit Textfarbe aus den Tokens; Punkt 14 px, gewählt mit
    Akzentrand und Akzentpunkt. Für mehrere Möglichkeiten ``RadioGroup``."""

    def __init__(self, text='', parent=None, *, checked=False):
        super().__init__(text, parent)
        self.setChecked(checked)
        styled(self, 'radio-button')

    def kit_style(self, p):
        return (f'QRadioButton{{color:{p.text};background:transparent;font-size:{tokens.FONT_BODY}px;spacing:{tokens.SPACE_M}px;}}'
                f'QRadioButton:disabled{{color:{p.muted};}}'
                f'QRadioButton::indicator{{width:14px;height:14px;border:1px solid {p.muted};border-radius:7px;background:{p.card};}}'
                f'QRadioButton::indicator:checked{{border-color:{p.accent};}}'
                f'QRadioButton::indicator:disabled{{border-color:{p.border};background:{p.background};}}'
                f'QRadioButton::indicator:focus{{border-color:{p.accent_line};}}')

    def indicator_rect(self):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        return self.style().subElementRect(QStyle.SubElement.SE_RadioButtonIndicator, option, self)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            p = tokens.palette(self)
            box = QRectF(self.indicator_rect())
            dot = 6
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(p.color('accent' if self.isEnabled() else 'muted'))
                painter.drawEllipse(box.center(), dot / 2, dot / 2)


class RadioGroup(QWidget):
    """Senkrechte Gruppe von Auswahlpunkten, genau einer gewählt.

    ``options``: Texte oder ``(Text, Wert)``. ``value()``/``set_value(wert)``,
    Signal ``changed(wert)`` nur bei Nutzer- oder ``set_value``-Wechsel.
    ``add_detail(wert, widget)`` hängt eingerückte Felder unter eine
    Möglichkeit (z. B. Ordnername bei „Unterordner“); ``details_follow=True``
    sperrt die Felder nicht gewählter Möglichkeiten.
    """
    changed = Signal(object)
    INDENT = 14 + tokens.SPACE_M

    def __init__(self, options=(), parent=None, *, details_follow=True):
        super().__init__(parent)
        self.details_follow = details_follow
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(tokens.SPACE_S)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        self.details = {}
        self._values = []
        for option in options:
            text, value = option if isinstance(option, tuple) else (option, option)
            self.add_option(text, value)
        self.group.buttonToggled.connect(self._toggled)
        styled(self, 'radio-group')

    def kit_style(self, p):
        return None

    def add_option(self, text, value):
        if value in self.buttons:
            raise ValueError(f'Duplicate value: {value!r}')
        button = RadioButton(text, self)
        self.group.addButton(button, len(self._values))
        self.buttons[value] = button
        self._values.append(value)
        self._layout.addWidget(button)
        if len(self._values) == 1:
            button.setChecked(True)
        return button

    def add_detail(self, value, widget):
        host = QWidget(self)
        column = QVBoxLayout(host)
        column.setContentsMargins(self.INDENT, 0, 0, 0)
        column.setSpacing(tokens.SPACE_S)
        column.addWidget(widget)
        self._layout.insertWidget(self._layout.indexOf(self.buttons[value]) + 1, host)
        self.details.setdefault(value, []).append(host)
        self._sync_details()
        return host

    def value(self):
        index = self.group.checkedId()
        return self._values[index] if 0 <= index < len(self._values) else None

    def set_value(self, value):
        if value not in self.buttons:
            raise ValueError(f'Unknown value: {value!r}')
        self.buttons[value].setChecked(True)

    def button(self, value):
        return self.buttons[value]

    def _toggled(self, button, checked):
        if not checked:
            return
        self._sync_details()
        self.changed.emit(self.value())

    def _sync_details(self):
        if not self.details_follow:
            return
        current = self.value()
        for value, hosts in self.details.items():
            for host in hosts:
                host.setEnabled(value == current)


# ---------------------------------------------------------------- Startbild

class StartScreen(QWidget):
    """Startbild mit fließendem Fortschritt und Hängeanzeige (Entwurf 0453).

    Eigenes Fenster ohne Rahmen, aber mit Eintrag in der Taskleiste. Schritte
    mit ``set_step(index, text, expected_s)``; der Balken wandert innerhalb
    eines Schritts gleichmäßig auf dessen Ziel zu und wird kurz davor
    langsamer, erreicht es aber erst mit dem nächsten Schritt oder
    ``finish()``. Die Zeit läuft sichtbar mit.

    ``beat()`` meldet Lebenszeichen der Anwendung. Bleiben sie länger als
    ``stall_after`` Sekunden aus, zeigt das Bild „Keine Rückmeldung seit … s“
    in Warnfarbe; beim nächsten ``beat()`` verschwindet der Hinweis. Damit
    das Bild weiterläuft, während die Anwendung arbeitet, gehört es in einen
    eigenen Prozess oder Thread mit eigener Ereignisschleife (siehe Auftrag).
    """
    WIDTH, HEIGHT = 460, 250
    TICK_MS = 50

    def __init__(self, name, version, *, icon=None, steps=3, stall_after=15.0, hint='', parent=None):
        from PySide6.QtWidgets import QLabel
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setWindowTitle(KitTexts.tr('Starting %1').replace('%1', name))
        if icon is not None:
            self.setWindowIcon(icon)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.steps, self.stall_after = steps, stall_after
        self._index, self._target, self._shown = 0, 0.0, 0.0
        self._step_started = self._last_beat = 0.0
        self._started = None
        self._expected = 3.0
        column = QVBoxLayout(self)
        column.setContentsMargins(28, 26, 28, 20)
        column.setSpacing(tokens.SPACE_S)
        head = QHBoxLayout()
        head.setSpacing(14)
        self.logo = QLabel(self)
        if icon is not None:
            self.logo.setPixmap(icon.pixmap(44, 44))
        self.title = QLabel(name, self)
        font(self.title, tokens.FONT_TITLE, bold=True)
        self.version = QLabel(version, self)
        font(self.version, tokens.FONT_SMALL)
        self.version.setProperty('muted', True)
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addWidget(self.title)
        names.addWidget(self.version)
        head.addWidget(self.logo)
        head.addLayout(names, 1)
        column.addLayout(head)
        column.addSpacing(30)
        self.bar = ProgressBar(self)
        self.bar.setRange(0, 1000)
        column.addWidget(self.bar)
        line = QHBoxLayout()
        self.status = QLabel('', self)
        self.counter = QLabel('', self)
        font(self.counter, tokens.FONT_SMALL)
        self.counter.setProperty('muted', True)
        # Q-c: Platz für den längsten Zähler reservieren; der Text wächst jede
        # Sekunde und darf weder abgeschnitten werden noch das Layout verschieben.
        self.counter.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.counter.setMinimumWidth(self.counter.fontMetrics().horizontalAdvance(self._counter_text(9, 9, 999)) + 2)
        line.addWidget(self.status, 1)
        line.addWidget(self.counter)
        column.addLayout(line)
        self.stall = QLabel('', self)
        self.stall.setProperty('warn', True)
        self.stall.setWordWrap(True)
        font(self.stall, tokens.FONT_SMALL)
        self.stall.setVisible(False)
        column.addWidget(self.stall)
        column.addStretch(1)
        self.hint = QLabel(hint, self)
        self.hint.setWordWrap(True)
        font(self.hint, tokens.FONT_SMALL)
        self.hint.setProperty('muted', True)
        column.addWidget(self.hint)
        self._timer = QTimer(self)
        self._timer.setInterval(self.TICK_MS)
        self._timer.timeout.connect(self._tick)
        styled(self, 'start-screen')

    def kit_style(self, p):
        return (f'StartScreen{{background:{p.card};border:1px solid {p.border};border-radius:8px;}}'
                f'QLabel{{background:transparent;color:{p.text};}}'
                f'QLabel[muted="true"]{{color:{p.muted};}}'
                f'QLabel[warn="true"]{{color:{p.warning};}}')

    def _now(self):
        import time
        return time.monotonic()

    def start(self):
        self._started = self._step_started = self._last_beat = self._now()
        self.show()
        self._timer.start()

    def set_version(self, text):
        self.version.setText(text)

    def set_hint(self, text):
        self.hint.setText(text)

    def set_step(self, index, text, expected_s=3.0):
        """Schritt ``index`` (1 bis ``steps``) beginnt; ``expected_s`` aus früheren Starts."""
        self._index = max(1, min(int(index), self.steps))
        self._expected = max(0.5, float(expected_s))
        self._shown = max(self._shown, (self._index - 1) / self.steps)
        self._target = self._index / self.steps
        self._step_started = self._now()
        self.status.setText(text)
        self.beat()
        self._paint_progress()

    def beat(self):
        self._last_beat = self._now()
        if self.stall.isVisible():
            self.stall.setVisible(False)

    def stalled_for(self):
        return self._now() - self._last_beat

    def finish(self):
        self._shown = 1.0
        self._paint_progress()
        self._timer.stop()
        self.close()

    def _tick(self):
        now = self._now()
        start = (self._index - 1) / self.steps if self._index else 0.0
        span = self._target - start
        # Annäherung: nach der erwarteten Dauer 90 % des Schritts, danach immer langsamer.
        import math
        share = 1.0 - math.exp(-2.3 * (now - self._step_started) / self._expected)
        self._shown = max(self._shown, start + span * min(share, 0.97))
        self._paint_progress()
        silent = now - self._last_beat
        if silent >= self.stall_after:
            self.stall.setText(KitTexts.tr('No response for %1 s; the program may have stopped responding.')
                               .replace('%1', str(int(silent))))
            self.stall.setVisible(True)

    def _paint_progress(self):
        self.bar.setValue(int(round(self._shown * 1000)))
        elapsed = int(self._now() - self._started) if self._started is not None else 0
        self.counter.setText(self._counter_text(self._index, self.steps, elapsed))

    @staticmethod
    def _counter_text(index, steps, elapsed):
        if not index:
            return KitTexts.tr('%1 s').replace('%1', str(elapsed))
        return (KitTexts.tr('Step %1 of %2 · %3 s').replace('%1', str(index)).replace('%2', str(steps))
                .replace('%3', str(elapsed)))
