"""Folgeangebot ohne Treffer: „Meinten Sie“ (Teil S-b, Entwurf suchwoerter-0452g G; ersetzt 0452e F und G)
und „Wie getippt nehmen“ (Teil S-c, Entwurf 0452e H, Legende 7).

Mit Treffern gibt es keinen Hinweis: das unklare Wort ist im Feld und in „Gesucht wird“ schon wellig
markiert, die Vorschläge stehen im Menü am Wort (0452g; für S-c 02.12.). Ohne
Treffer bietet der leere Bereich den ersten Vorschlag je unklarem Wort als hervorgehobenen Knopf an
(``EmptyState.set_followup``); ein Klick wählt die Wörter wie im Menü und sucht neu. Ist kein Wort
unklar, aber hat ein von selbst ersetztes Wort das Angebot „Wie getippt nehmen“, steht dessen Satz mit
dem Knopf „Wie getippt nehmen“ dort (immer nur ein Folgeangebot). Liegt es an Trefferfiltern, gilt nur
deren Meldung.
"""
from PySide6.QtCore import QObject

from .kit import Button
from .main.search_typed import offer_action

class MeantNoticeTexts(QObject):
    pass


class MeantNotice:
    """Folgeangebot im leeren Bereich der Trefferliste."""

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
            # Abnahme S-c, Punkt 5: Satz wie im Menü, hervorgehobener Knopf (0452g).
            self.button = Button(offer_action(), primary=True)
            self.button.clicked.connect(lambda _=False, typed=typed: flow.take_as_typed(typed))
            self.empty.set_followup(sentence, self.button, '')
            return
        # Runde S-b3 und S-c (8): Knopf hervorgehoben wie in 0452g G.
        self.button = Button(' '.join(candidates[0] for _, candidates in words), primary=True)
        self.button.clicked.connect(lambda _=False, words=tuple(words): flow.choose_all_from_notice(words))
        self.empty.set_followup(MeantNoticeTexts.tr("Did you mean"), self.button,
                                MeantNoticeTexts.tr("Or choose the words individually in the line."))

    def texts(self):
        """Für Testlauf und Tests: sichtbarer Text im leeren Bereich (Frage, Knopf, Anmerkung)."""
        empty = self.empty
        parts = [empty.question.text() if not empty.question.isHidden() else '',
                 self.button.text() if self.button is not None else '',
                 empty.note.text() if not empty.note.isHidden() else '']
        return dict(ueber_liste='', leer=' '.join(part for part in parts if part))
