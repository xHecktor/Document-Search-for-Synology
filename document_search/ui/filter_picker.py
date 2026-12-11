"""Compact grouped field picker, with visible synonym matches and no NAS I/O."""
from .kit import ScrollPane
from .kit import Button, TextField

from .theme import set_margins, set_spacing
from PySide6.QtCore import Qt, Signal, QEvent, QSize, QTimer
from PySide6.QtGui import QPalette, QPainter
from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget, QLabel, QSizePolicy, QStyle, QStyleOptionButton, QMainWindow, QWidgetItem
from ..search.criteria import FIELDS, FIELD_GROUPS
from .geometry import available_geometry
from .flow_layout import FlowLayout

DRIVE_ONLY = 'nur Drive'
NOT_SHARED = 'nicht in ‚Für mich freigegeben‘'


def field_hint(field):
    from ..drive.query import SUPPORTED
    return DRIVE_ONLY if field == 'labels' else NOT_SHARED if field in FIELDS and field not in SUPPORTED else ''


def normalized(text):
    return text.casefold().replace('ä', 'ae').replace('ö', 'oe').replace('ü', 'ue').replace('ß', 'ss')


GROUPS = tuple((('Allgemein' if name == 'Datei' else name),
                 ('kind', *fields) if name == 'Datei' else fields)
               for name, fields in FIELD_GROUPS if name != 'Häufig') + (
                   ('Synology Drive', ('labels',)), ('Synology Photos', ('photos',)),
               )
NAMES = dict({k: v[0] for k, v in FIELDS.items()}, kind='Treffertyp', labels='Kennzeichnung',
             storage='Speicherort', photos='Tags, Orte und Personen')
NAMES['SYNOMDExtension'] = 'Dateiendung'
SYNONYMS = {'kind': ('Ordner', 'Datei'), 'labels': ('Label', 'Tag'),
            'photos': ('Photos', 'Bild', 'Person'),
            'storage': ('Ordner', 'Pfad'), 'SYNOMDExtension': ('Endung', 'Typ', 'Format'),
            'SYNOMDFSSize': ('Größe', 'MB'), 'SYNOMDLastUsedDate': ('Letzter Zugriff',)}


def synonyms(field):
    return SYNONYMS.get(field, ()) + (('Datum',) if field in FIELDS and FIELDS[field][1] == 'date' else ())


class PickerItem(QWidgetItem):
    def sizeHint(self):
        # QWidgetItem suppresses width for Ignored policies. The picker needs
        # the natural width to wrap, while still allowing very long names to shrink.
        return self.widget().sizeHint()


class PickerFlow(FlowLayout):
    def addWidget(self, widget):
        self.addChildWidget(widget)
        self.addItem(PickerItem(widget))


class FieldButton(Button):
    def __init__(self, field, synonym, parent):
        super().__init__(parent=parent)
        self.field, self.synonym = field, synonym
        self.caption = NAMES[field]
        self.suffix = ' · ' + synonym if synonym else ''
        self.setText(self.caption + self.suffix)
        self.setAccessibleName(self.text())
        self.setCheckable(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        tips = [field_hint(field)] if field_hint(field) else []
        if synonyms(field):
            tips.append('Auch unter: ' + ', '.join(synonyms(field)))
        self.setToolTip('\n'.join(tips) or self.caption)

    def sizeHint(self):
        frame = self.style().pixelMetric(QStyle.PixelMetric.PM_DefaultFrameWidth)
        margin = self.fontMetrics().horizontalAdvance(' ')
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 2 * margin + 2 * frame,
                     self.fontMetrics().height() + 2 * frame + 2)

    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ''
        painter = QPainter(self)
        self.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, self)
        rect = self.rect().adjusted(self.fontMetrics().horizontalAdvance(' '), 0, -2, 0)
        caption = self.fontMetrics().elidedText(self.caption, Qt.TextElideMode.ElideRight,
                                               max(1, rect.width() - self.fontMetrics().horizontalAdvance(self.suffix)))
        painter.setPen(self.palette().color(QPalette.ColorRole.ButtonText))
        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, caption)
        rect.setLeft(rect.left() + self.fontMetrics().horizontalAdvance(caption))
        painter.setPen(self.palette().color(QPalette.ColorRole.PlaceholderText))
        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.suffix)


class FilterPicker(QFrame):
    field_chosen = Signal(str)
    all_requested = Signal()
    storage_requested = Signal()

    def __init__(self, parent=None, *, settings=None, available_specials=None, show_footer=True):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.settings, self.available_specials, self.show_footer = settings, available_specials, show_footer
        self.anchor = None
        self.options, self.headings = [], []
        self.current_index = -1
        self.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(self)
        set_margins(layout, 'row')
        set_spacing(layout, compact=False,compound=True)
        self.search = TextField(parent=self)
        self.search.setPlaceholderText('Filter suchen …')
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.scroll = ScrollPane(parent=self, surface='window')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.scroll.setMinimumHeight(0)
        layout.addWidget(self.scroll, 1)
        self.footer = QWidget(self)
        footer_layout = PickerFlow(self.footer, spacing=4)
        self.all_button = Button('Alle bearbeiten …', self.footer)
        self.all_button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.all_button.clicked.connect(self.choose_all)
        footer_layout.addWidget(self.all_button)
        layout.addWidget(self.footer)
        self.footer.setVisible(show_footer)
        self.search.textChanged.connect(self.narrow)
        self.search.returnPressed.connect(self.accept_current)
        self.search.installEventFilter(self)
        self.recent = list(settings.value('filter_picker/recent', [], type=list))[:5] if settings else []
        self.narrow('')

    def candidates(self):
        allowed = self.available_specials() if self.available_specials else {'kind', 'labels'}
        return [(group, tuple(f for f in fields if f not in {'kind', 'labels', 'photos'} or f in allowed)) for group, fields in GROUPS]

    def narrow(self, text):
        needle = normalized(text.strip())
        for widget in (self.search, self.all_button):
            widget.setFont(self.font())
        old = self.scroll.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()
        self.container = QWidget(self.scroll.viewport())
        self.container.setFont(self.font())
        content = QVBoxLayout(self.container)
        set_margins(content, 'flat')
        set_spacing(content, compact=False,compound=True)
        self.options, self.headings = [], []
        groups = self.candidates()
        valid = {f for _, fields in groups for f in fields}
        recent = tuple(f for f in self.recent if f in valid)
        if recent and not needle:
            groups = [('Zuletzt gewählt', recent)] + groups
        for group, fields in groups:
            matches = []
            for field in fields:
                words = NAMES[field] + ' ' + group + ' ' + ' '.join(synonyms(field))
                if not needle or needle in normalized(words):
                    alias = next((word for word in synonyms(field) if needle and needle in normalized(word)), '')
                    matches.append((field, alias))
            if not matches:
                continue
            box = QWidget(self.container)
            rows = QVBoxLayout(box)
            set_margins(rows, 'flat')
            set_spacing(rows, compact=True)
            heading = QLabel(group, box)
            font = self.font()
            font.setBold(True)
            heading.setFont(font)
            heading.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
            rows.addWidget(heading)
            heading.show()
            self.headings.append(heading)
            flow = QVBoxLayout()
            set_margins(flow, 'flat')
            set_spacing(flow, compact=True)
            rows.addLayout(flow)
            for field, alias in matches:
                button = FieldButton(field, alias, box)
                button.setFont(self.font())
                button.clicked.connect(lambda checked=False, f=field: self.choose(f))
                button.installEventFilter(self)
                button.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
                flow.addWidget(button)
                button.show()
                self.options.append(button)
            content.addWidget(box)
            box.show()
        self.empty = QLabel('Kein Filter gefunden', self.container)
        content.addWidget(self.empty)
        self.empty.setVisible(not self.options)
        self.scroll.setWidget(self.container)
        self.set_current(0 if self.options else -1)
        if self.isVisible() and self.anchor:
            self.fit_popup()

    def set_current(self, index):
        self.current_index = index
        for i, button in enumerate(self.options):
            button.setChecked(i == index)
        if index >= 0:
            self.scroll.ensureWidgetVisible(self.options[index])

    def choose(self, field):
        self.hide()
        if field == 'storage':
            self.storage_requested.emit()
            return
        self.recent = [field] + [f for f in self.recent if f != field][:4]
        if self.settings:
            self.settings.setValue('filter_picker/recent', self.recent)
        self.field_chosen.emit(field)

    def choose_all(self):
        self.hide()
        self.all_requested.emit()

    def accept_current(self):
        if self.current_index >= 0:
            self.choose(self.options[self.current_index].field)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Left):
                step = 1 if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Right) else -1
                if self.options:
                    self.set_current(max(0, min(len(self.options) - 1, self.current_index + step)))
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and watched is not self.search:
                if isinstance(watched, FieldButton):
                    self.choose(watched.field)
                else:
                    self.accept_current()
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)

    def fit_popup(self):
        area = available_geometry(self.anchor)
        host = self.anchor.window()
        ancestor = self.anchor
        while ancestor is not None:
            if isinstance(ancestor, QMainWindow):
                host = ancestor
                break
            ancestor = ancestor.parentWidget()
        margin=self.layout().contentsMargins()
        caption=max((button.sizeHint().width() for button in self.options),default=self.search.sizeHint().width())
        width=min(area.width(),int(host.width()*.6),max(caption+self.fontMetrics().height()*3,self.search.sizeHint().width()))
        inner=max(1,width-margin.left()-margin.right()-2*self.frameWidth())
        footer_height=self.footer.sizeHint().height() if self.show_footer else 0
        overhead=margin.top()+margin.bottom()+2*self.frameWidth()+self.search.sizeHint().height()+footer_height+2*self.layout().spacing()
        content_height=self.container.sizeHint().height()
        self.container.setMinimumHeight(content_height)
        maximum=max(1,area.height()-48)
        self.setMaximumHeight(maximum)
        self.resize(width,min(maximum,overhead+content_height))
        point = self.anchor.mapToGlobal(self.anchor.rect().bottomLeft())
        self.move(max(area.left(), min(point.x(), area.right() - self.width() + 1)),
                  max(area.top(), min(point.y(), area.bottom() - self.height() + 1)))

    def open_at(self, anchor):
        self.anchor = anchor
        self.search.clear()
        self.narrow('')
        self.fit_popup()
        self.show()
        self.search.setFocus(Qt.FocusReason.PopupFocusReason)
        QTimer.singleShot(0,self,lambda:self.scroll.verticalScrollBar().setValue(0))
