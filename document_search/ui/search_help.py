"""Non-modal search help below the search field (3.2). Inserts, never sends."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout

from ..search.expression import DEFAULT_LANGUAGE, OPERATOR_LANGUAGES
from ..search.native_time import EXAMPLES, SUPPORTED


OPERATORS = OPERATOR_LANGUAGES[DEFAULT_LANGUAGE]


def _function_row(operator, arguments, meaning, note=''):
    joined = (OPERATORS.separator + ' ').join(arguments)
    pattern = f'{OPERATORS.names[operator]}({joined})'
    return pattern, meaning, note, pattern, arguments[-1], False

# (pattern shown, meaning, note, insert text, placeholder, slow)
ROWS = (
    ("Rechnung Strom", "beide Wörter", "Leerzeichen bedeutet „und“", "Begriff", "Begriff", False),
    _function_row('OR', ('Rechnung', 'Quittung'), 'eines von beiden'),
    _function_row('NOT', ('Entwurf',), 'ohne dieses Wort'),
    _function_row('AND', ('Strom', 'Gas'), 'alle davon', 'wie Leerzeichen'),
    (
        '"Vertrag Miete"',
        "Wörter genau in dieser Reihenfolge",
        "ein Datum darin bleibt Text",
        '"genaue Phrase"',
        "genaue Phrase",
        False,
    ),
    (
        "E-Mail",
        "Bindestrich verbindet",
        "wirkt wie eine Phrase",
        "Begriff-Begriff",
        "Begriff-Begriff",
        False,
    ),
    ("Rechn*", "Wortanfang", "", "Wortanfang*", "Wortanfang", False),
    ("Mai?", "ein Zeichen am Ende", "", "Wor?", "Wor", False),
)
SLOW_ROWS = (
    ("?echnung", "Platzhalter am Wortanfang", "sehr langsam, meist ohne Antwort"),
    ("Rechnung~", "unscharfe Suche", "sehr langsam, meist ohne Antwort"),
)


def date_rows():
    """Generated from native_time.SUPPORTED so help and behaviour stay together."""
    return [(EXAMPLES[key][0], EXAMPLES[key][1]) for key in SUPPORTED]


class SearchHelpPopup(QFrame):
    insert_requested = Signal(str, str)
    filters_requested = Signal()
    keys_requested = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        from .kit import Button, Heading, HelpList, Hint, IconButton
        self.setObjectName("searchHelp");self.setAutoFillBackground(True)
        self.setAccessibleName("Suchhilfe");self.setMinimumWidth(440)
        outer=QVBoxLayout(self);outer.setContentsMargins(16,16,16,16);outer.setSpacing(12)
        head=QHBoxLayout();head.addWidget(Heading('Suchhilfe'))
        subtitle=Hint('Was du ins Suchfeld tippst');subtitle.setWordWrap(False);head.addWidget(subtitle);head.addStretch()
        close=IconButton('close','Suchhilfe schließen (Esc)');close.clicked.connect(self.hide);head.addWidget(close);outer.addLayout(head)
        intro=Hint('Die Suche fragt den Index der NAS. Die Trefferfilter links schränken danach nur die geladenen Treffer ein. Klick auf + setzt das Muster ins Suchfeld.')
        outer.addWidget(intro)
        self.scroll=HelpList();outer.addWidget(self.scroll,1)
        self.insert_buttons=[];self.help_rows=[]
        for title,rows in (('Wörter verbinden',ROWS[:6]),('Platzhalter',ROWS[6:])):
            self.scroll.add_section(title)
            for pattern,meaning,note,insert,placeholder,slow in rows:
                self.add_row(pattern,meaning,note,insert,placeholder)
            if title == 'Wörter verbinden':
                self.operator_note = self.scroll.add_note(
                    f'Die öffnende Klammer folgt direkt auf den Funktionsnamen. Argumente mit „{OPERATORS.separator}“ '
                    'trennen. Die bisherige Schreibweise mit OR, AND, NOT, !Wort und -Wort wird weiter verstanden.'
                )
            else:
                for pattern,meaning,note in SLOW_ROWS:self.add_row(pattern,meaning,note,None,None)
        dates=date_rows();self.date_patterns=[example for example,label in dates]
        self.scroll.add_section('Datum (englische Angaben)')
        for example,label in dates:self.add_row(example,label,'',example,example)
        self.scroll.add_note('„last week“ und „gestern“ werden nicht erkannt. In Anführungszeichen und in Platzhaltermustern bleibt ein Datum Suchtext.')
        self.scroll.add_section('Größengrenzen')
        self.scroll.add_note('„Vorschau ohne Vorschau laden bis“ unterscheidet „Auf diesem PC (Drive-Ordner)“, '
                             '„Netzwerkfreigabe (SMB)“ und „Muss erst geladen werden“. '
                             '„Öffnen ohne Rückfrage bis“ gilt für nur online und nur auf der NAS verfügbare Dateien. '
                             'Die Werte stehen in Einstellungen → Dateien und Downloads.')
        self._anchor=None
        self.window().installEventFilter(self)
        foot=QHBoxLayout();foot.addWidget(Hint('Esc schließt'));foot.addStretch()
        self.filters_link=Button('Alle Suchfilter …');self.filters_link.clicked.connect(self.filters_requested.emit)
        keys=Button('Tastenkürzel …');keys.clicked.connect(self.keys_requested.emit)
        foot.addWidget(self.filters_link);foot.addWidget(keys);outer.addLayout(foot);self.hide()

    def add_row(self,pattern,meaning,note,insert,placeholder):
        action=(lambda:self.insert_requested.emit(insert,placeholder)) if insert is not None else None
        entry=self.scroll.add_row(pattern,meaning,note,action=action,warning=insert is None)
        self.help_rows.append(entry)
        if entry['button'] is not None:self.insert_buttons.append((pattern,entry['button']))

    def place_below(self,anchor):
        from PySide6.QtCore import QPoint
        self._anchor=anchor
        window=self.window()
        point=anchor.mapTo(window,anchor.rect().bottomLeft())+QPoint(0,2)
        width=max(440,min(720,window.width()-40))
        # Work in top-level coordinates, then map the result back to the actual parent.
        self.resize(width,self.height());self.layout().activate()
        margin=self.layout().contentsMargins()
        # Vor dem ersten Zeigen ist der Sichtbereich noch nicht angepasst: für die Zielbreite messen.
        content=self.scroll.height_for_width(width-margin.left()-margin.right()-2*self.scroll.frameWidth())
        chrome=self.chrome_height(width)
        height=max(300,min(content+max(0,chrome),window.height()-point.y()-40))
        point.setX(max(20,min(point.x(),window.width()-width-20)))
        origin=self.parentWidget().mapFrom(window,point)
        self.setGeometry(origin.x(),origin.y(),width,height)

    def content_height(self):
        return self.scroll.height_for_width(self.scroll.viewport().width())

    def chrome_height(self,width):
        layout=self.layout();margin=layout.contentsMargins();available=max(1,width-margin.left()-margin.right())
        height=margin.top()+margin.bottom()+layout.spacing()*(layout.count()-1)
        for index in range(layout.count()):
            item=layout.itemAt(index)
            if item.widget() is self.scroll:continue
            measured=item.heightForWidth(available) if item.hasHeightForWidth() else item.sizeHint().height()
            height+=max(0,measured)
        return height

    def eventFilter(self,watched,event):
        from PySide6.QtCore import QEvent,QTimer
        if watched is self.window() and event.type()==QEvent.Type.Resize and self._anchor is not None and self.isVisible():
            QTimer.singleShot(0,self,lambda:self.place_below(self._anchor))
        return super().eventFilter(watched,event)

    def log_geometry(self):
        from .. import diagnostics
        window=self.window();anchor=self._anchor
        rect=self.geometry();point=self.mapTo(window,self.rect().topLeft())
        diagnostics.event('search_help_geometry',window_geometry=f'0,0,{window.width()},{window.height()}',
            anchor_geometry=f'{anchor.mapTo(window,anchor.rect().topLeft()).x()},{anchor.mapTo(window,anchor.rect().topLeft()).y()},{anchor.width()},{anchor.height()}',
            popup_geometry=f'{point.x()},{point.y()},{rect.width()},{rect.height()}',
            content_height=self.content_height(),scrollbar=self.scroll.verticalScrollBar().maximum()>0)

    def toggle_below(self,anchor):
        from PySide6.QtCore import QTimer
        if self.isVisible():self.hide();return
        self.place_below(anchor);self.show();self.raise_()
        QTimer.singleShot(0,self,lambda:(self.place_below(anchor),self.log_geometry()))

    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Escape:self.hide();event.accept();return
        super().keyPressEvent(event)
