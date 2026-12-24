"""Follow-up offer without results: "Did you mean" and "Use as typed".

With results there is no notice: the unclear word already has a wavy underline in the field and in
"Searching for", and the suggestions are in the menu at the word. Without results the empty area
offers the first suggestion for each unclear word as a highlighted button
(``EmptyState.set_followup``); a click chooses the words as in the menu and searches again. When no
word is unclear but an automatically replaced word has the offer "Use as typed", its sentence appears
there with the "Use as typed" button (always only one follow-up offer). When result filters are the
cause, only their message applies.
"""
from PySide6.QtCore import QObject

from .kit import Button
from .main.search_typed import offer_action

class MeantNoticeTexts(QObject):
    pass


class MeantNotice:
    """Follow-up offer in the empty area of the result list."""

    def __init__(self, empty_state):
        self.empty = empty_state
        self.key = None
        self.button = None

    def present(self, kind, words, flow):
        if kind == 'getippt':
            words = [(typed, sentence) for typed, sentence in words if typed and sentence]
        else:
            words = [(word, tuple(candidates)) for word, candidates in words if candidates]
        key = (kind, tuple(words)) if kind in ('leer', 'getippt') and words else None
        if key == self.key:
            return
        self.key = key
        if key is None:
            self.button = None
            self.empty.set_followup()
            return
        if kind == 'getippt':
            typed, sentence = words[0]
            # Sentence as in the menu, highlighted button.
            self.button = Button(offer_action(), primary=True)
            self.button.clicked.connect(lambda _=False, typed=typed: flow.take_as_typed(typed))
            self.empty.set_followup(sentence, self.button, '')
            return
        # Highlighted button.
        self.button = Button(' '.join(candidates[0] for _, candidates in words), primary=True)
        self.button.clicked.connect(lambda _=False, words=tuple(words): flow.choose_all_from_notice(words))
        self.empty.set_followup(MeantNoticeTexts.tr("Did you mean"), self.button,
                                MeantNoticeTexts.tr("Or choose the words individually in the line."))

    def texts(self):
        """For test runs and tests: visible text in the empty area (question, button, note)."""
        empty = self.empty
        parts = [empty.question.text() if not empty.question.isHidden() else '',
                 self.button.text() if self.button is not None else '',
                 empty.note.text() if not empty.note.isHidden() else '']
        return dict(ueber_liste='', leer=' '.join(part for part in parts if part))
