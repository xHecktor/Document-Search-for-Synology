"""Non-modal search help below the search field (3.2). Inserts, never sends."""

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout

from ..search.expression import OPERATOR_LANGUAGES, interface_operators
from ..search.native_time import EXAMPLES, SUPPORTED


class SearchHelpTexts(QObject):
    pass


def _function_row(operators, operator, arguments, meaning, note=''):
    pattern = operators.call(operator, arguments)
    return pattern, meaning, note, pattern, arguments[-1], False


def rows(operators=None):
    """(pattern shown, meaning, note, insert text, placeholder, slow) in the interface language."""
    if operators is None:
        operators = interface_operators()
    #: Placeholder that the search help inserts for a word to type.
    term = SearchHelpTexts.tr("term")
    #: Placeholder for two words joined with a hyphen; keep the hyphen.
    joined = SearchHelpTexts.tr("term-term")
    #: Placeholder for the beginning of a word before the wildcard *.
    start = SearchHelpTexts.tr("word start")
    #: Placeholder for a word without its last letter before the wildcard ?.
    short = SearchHelpTexts.tr("wor")
    #: Placeholder for an exact phrase in quotation marks.
    phrase = SearchHelpTexts.tr("exact phrase")
    return (
        #: Example of two search words; use typical words of your language.
        (SearchHelpTexts.tr("invoice electricity"), SearchHelpTexts.tr("both words"), SearchHelpTexts.tr("space means “and”"), term, term, False),
        #: Two example words for OR; separate them with a comma.
        _function_row(operators, 'OR', tuple(SearchHelpTexts.tr("invoice, receipt").split(", ")), SearchHelpTexts.tr("one of both")),
        _function_row(operators, 'NOT', (SearchHelpTexts.tr("draft"),), SearchHelpTexts.tr("without this word")),
        #: Two example words for AND; separate them with a comma.
        _function_row(operators, 'AND', tuple(SearchHelpTexts.tr("electricity, gas").split(", ")), SearchHelpTexts.tr("all of them"), SearchHelpTexts.tr("like space")),
        (
            #: Example of an exact phrase; keep the quotation marks.
            SearchHelpTexts.tr('"rental contract"'),
            SearchHelpTexts.tr("words exactly in this order"),
            SearchHelpTexts.tr("a date inside stays text"),
            '"' + phrase + '"',
            phrase,
            False,
        ),
        (
            #: Example of a hyphenated word.
            SearchHelpTexts.tr("e-mail"),
            SearchHelpTexts.tr("hyphen joins"),
            SearchHelpTexts.tr("works like a phrase"),
            joined,
            joined,
            False,
        ),
        #: Example of a word start with the wildcard *.
        (SearchHelpTexts.tr("Invoi*"), SearchHelpTexts.tr("word start"), "", start + "*", start, False),
        #: Example of a word with the wildcard ? for its last letter.
        (SearchHelpTexts.tr("May?"), SearchHelpTexts.tr("one character at the end"), "", short + "?", short, False),
    )


def operator_note():
    """Note under the joining words about the function form and the previous notation."""
    #: %1 is the separator of function arguments, such as a comma.
    return SearchHelpTexts.tr('The opening parenthesis follows the function name directly. Separate arguments with “%1”. The previous notation with OR, AND, NOT, !word and -word is still understood.').replace('%1', interface_operators().separator)


def operator_languages_note():
    names = ' / '.join(', '.join(language.names.values()) for language in OPERATOR_LANGUAGES.values())
    #: %1 lists the accepted operator names in each language.
    return SearchHelpTexts.tr("Function names in both languages work (%1).").replace('%1', names)


def slow_rows():
    slow = SearchHelpTexts.tr("very slow, usually without an answer")
    return (
        #: Example of a wildcard at the start of a word.
        (SearchHelpTexts.tr("?nvoice"), SearchHelpTexts.tr("wildcard at the start of a word"), slow),
        #: Example of a fuzzy search with ~.
        (SearchHelpTexts.tr("invoice~"), SearchHelpTexts.tr("fuzzy search"), slow),
    )


def date_rows():
    """Generated from native_time.SUPPORTED so help and behaviour stay together."""
    return [(EXAMPLES[key][0], EXAMPLES[key][1]()) for key in SUPPORTED]


class SearchHelpPopup(QFrame):
    insert_requested = Signal(str, str)
    filters_requested = Signal()
    keys_requested = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        from .kit import Button, Heading, HelpList, Hint, IconButton
        self.setObjectName("searchHelp");self.setAutoFillBackground(True)
        self.setAccessibleName(SearchHelpTexts.tr("Search help"));self.setMinimumWidth(440)
        outer=QVBoxLayout(self);outer.setContentsMargins(16,16,16,16);outer.setSpacing(12)
        head=QHBoxLayout();head.addWidget(Heading(SearchHelpTexts.tr('Search help')))
        subtitle=Hint(SearchHelpTexts.tr('What you type into the search field'));subtitle.setWordWrap(False);head.addWidget(subtitle);head.addStretch()
        close=IconButton('close',SearchHelpTexts.tr('Close search help (Esc)'));close.clicked.connect(self.hide);head.addWidget(close);outer.addLayout(head)
        intro=Hint(SearchHelpTexts.tr('The search asks the index of the NAS. The result filters on the left then only narrow the loaded results. Clicking + puts the pattern into the search field.'))
        outer.addWidget(intro)
        self.scroll=HelpList();outer.addWidget(self.scroll,1)
        self.insert_buttons=[];self.help_rows=[]
        help_rows=rows()
        for joining,section_rows in ((True,help_rows[:6]),(False,help_rows[6:])):
            self.scroll.add_section(SearchHelpTexts.tr('Joining words') if joining else SearchHelpTexts.tr('Wildcards'))
            for pattern,meaning,note,insert,placeholder,slow in section_rows:
                self.add_row(pattern,meaning,note,insert,placeholder)
            if joining:
                self.operator_note = self.scroll.add_note(operator_note())
                self.operator_languages_note = self.scroll.add_note(operator_languages_note())
                self.operator_languages_note.setObjectName('operatorLanguages')
            else:
                for pattern,meaning,note in slow_rows():self.add_row(pattern,meaning,note,None,None)
        dates=date_rows();self.date_patterns=[example for example,label in dates]
        self.scroll.add_section(SearchHelpTexts.tr('Date (English terms)'))
        for example,label in dates:self.add_row(example,label,'',example,example)
        #: The quoted words are examples that the NAS does not understand; keep “gestern” as an example of a non-English word.
        self.scroll.add_note(SearchHelpTexts.tr('“last week” and non-English words such as “gestern” are not recognized. In quotation marks and in wildcard patterns a date stays search text.'))
        self.scroll.add_section(SearchHelpTexts.tr('Size limits'))
        self.scroll.add_note(SearchHelpTexts.tr('“Preview without loading up to” distinguishes “On this PC (Drive folder)”, “Network share (SMB)” and “Must be loaded first”. “Open without asking up to” applies to files that are only online or only on the NAS. The values are in Settings → Files and downloads.'))
        self._anchor=None
        self.window().installEventFilter(self)
        foot=QHBoxLayout();foot.addWidget(Hint(SearchHelpTexts.tr('Esc closes')));foot.addStretch()
        self.filters_link=Button(SearchHelpTexts.tr('All search filters …'));self.filters_link.clicked.connect(self.filters_requested.emit)
        keys=Button(SearchHelpTexts.tr('Keyboard shortcuts …'));keys.clicked.connect(self.keys_requested.emit)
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
