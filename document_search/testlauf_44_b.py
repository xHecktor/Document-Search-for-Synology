"""Testlauf-Schritte für Auftrag 44, Teil B (Plan 0610): Fenster „Ähnliche Begriffe verwalten“.

``b_begriffe_gruppen`` (synthetisch): erzeugtes Wörterbuch mit dem Beispiel aus Entwurf 0510b
(„Spülmaschine“, erfundene englische und spanische Wörter), eigener Begriffsspeicher im Testlauf-Ordner.
``b_begriffe_echt``: die Wörterbücher des Anwenders, eigener (leerer) Begriffsspeicher im Testlauf-Ordner, damit
Verschieben keine Spuren in den gemerkten Begriffen hinterlässt.

Beide öffnen das Fenster über denselben Weg wie das Menü (``manage_related_terms``), prüfen die
Gruppenfolge (eigene Begriffe, Wortformen, Bedeutungen, Übersetzungen, Übersetzungen ohne
Bedeutungsangabe), den Filter „Sprache“ und den
Rang (Rechtsklick „Nach oben“/„Nach unten“ nur innerhalb der Gruppe, Planer in derselben Folge) und
stellen Wörterbuch, Begriffsspeicher und Fenster danach wieder her.
"""
from contextlib import contextmanager
from pathlib import Path

from .search.related_terms import Thesaurus, VocabularyWord
from .search.term_groups import KINDS, positions
from .search.wikdict import TranslationSense
from .testlauf_echter_weg import _picture, _wait


class SyntheticPairs:
    """WikDict-Ersatz: Paar Deutsch–Englisch mit erfundenen Wörtern."""

    def __init__(self, root):
        self.root = Path(root)

    def path(self, language):
        return self.root / f'de-{language}.sqlite3'

    def headwords(self, language):
        return ('dishwasher', 'lavavajillas') if language == 'en' else ()

    def meanings(self, word, source, target):
        if source == 'en' and word == 'dishwasher':
            return (TranslationSense(('Spülmaschine', 'Geschirrspüler')),)
        return ()


class SyntheticDictionary(Thesaurus):
    """Thesaurus mit festen Wortdaten (Beispiel aus Entwurf 0510b), ohne Hunspell und ohne Dateien."""

    FREQUENCY = {'Geschirrspüler': 50, 'Geschirrspülmaschine': 40, 'Abwaschmaschine': 30, 'Spüle': 5,
                 'Spülbecken': 4, 'dishwasher': 20, 'dishwashing machine': 1}

    def __init__(self, root):
        super().__init__(Path(root) / 'dict.txt')
        self.lookup = {'spülmaschine': ['Geschirrspüler', 'Abwaschmaschine'], 'spülicht': ['Abwaschwasser']}
        self.wikdict = SyntheticPairs(root)
        self.wikdict_status = {'en': '2026-12-09'}

    def ensure_loaded(self):
        pass

    def word_data(self, word):
        if word.casefold() == 'spülmaschine':
            return VocabularyWord('de', (('Spüle', 'Spülbecken'),
                                         ('Geschirrspüler', 'Abwaschmaschine', 'Geschirrspülmaschine')),
                                  (('en', (TranslationSense(('dishwasher',), 'Haushalt: Gerät'),
                                           TranslationSense(('dishwashing machine',), 'Haushalt: Maschine'))),))
        return VocabularyWord('de' if word.casefold() in self.lookup else '')

    def unverified_translations(self, word, *, data=None):
        # Entscheidung 09.12.: WikDict-Zeilen ohne Bedeutungsangabe („dishwasher“ steht schon zugeordnet).
        return (('en', ('dishwasher', 'washer')),) if word.casefold() == 'spülmaschine' else ()

    def inflections(self, word, *, filename=False, data=None):
        return ('Spülmaschinen',) if word.casefold() == 'spülmaschine' else ()

    def frequency(self, term, language=''):
        return self.FREQUENCY.get(term, 0)

    def status(self):
        return 'Stand 25.11.2026'

    def installed(self):
        return True


@contextmanager
def _window(runner, name, dictionary=None):
    """Frisches Fenster über ``manage_related_terms`` mit eigenem Begriffsspeicher; danach alles zurück."""
    from .testlauf_suchwoerter import own_terms

    window = runner.window
    runtime = window.search_flow_part.runtime
    owner = window.search_flow_part.controls.dialog_parent
    earlier = owner.__dict__.get('_terms_dialog')
    saved = runtime.dictionary
    dialog = None
    with own_terms(runner, name) as store:
        try:
            if dictionary is not None:
                runtime.dictionary = dictionary
            owner._terms_dialog = None
            dialog = window.auxiliaryWindows.manage_related_terms()
            yield store, dialog
        finally:
            runtime.dictionary = saved
            if dialog is not None:
                dialog.close()
                dialog.deleteLater()
            owner._terms_dialog = earlier


def _groups(dialog):
    """Gruppen mit Kennung statt Überschrift: Art, bei Bedeutungen der Name, bei Übersetzungen Sprache und Thema."""
    def key(group):
        if group.kind == 'meaning':
            return f'meaning:{group.name}'
        if group.kind in ('translation', 'unverified'):
            return f'{group.kind}:{group.language}:{group.topic}'
        return group.kind

    return [dict(art=group.kind, kennung=key(group), titel=group.title, begriffe=list(group.terms))
            for group in dialog.groups]


def _shown(dialog):
    """Begriffe je Gruppe so, wie die Tabelle sie zeigt (Befund 1, 09.12.: nicht ``dialog.groups``)."""
    from .ui.terms_dialog import KIND_ROLE

    table = dialog.table
    result = []
    for row in range(table.rowCount()):
        term = dialog.term_at(row)[0]
        item = table.item(row, 0)
        if term:
            result[-1][1].append(term)
        elif item is not None:
            result.append((item.text(), []))
    return result


def _layout(dialog, problems):
    """Befunde 2–5 (09.12.): Umschalter ungekürzt, Quellen einzeilig, Spalten füllen, „Zustand“ breit genug."""
    from .testlauf_wait import wait_ms

    wait_ms(100)
    table = dialog.table
    columns = table.column_layout()
    widths = [table.columnWidth(column) for column in range(table.columnCount())]
    values = dict(spalten=widths, sichtbar=table.viewport().width(),
                  zustand_noetig=columns.content_width(2, limit=False),
                  umschalter=[dialog.filter.width(), dialog.filter.sizeHint().width()],
                  quellen_hoehe=dialog.dictionary_note.height(),
                  zeile=dialog.dictionary_note.fontMetrics().lineSpacing())
    if abs(sum(widths) - values['sichtbar']) > 2:
        problems.append(f'Spalten füllen die Tabelle nicht: {widths} in {values["sichtbar"]} px')
    if widths[2] < values['zustand_noetig']:
        problems.append(f'Spalte „Zustand“ zu schmal: {widths[2]} statt {values["zustand_noetig"]} px')
    if dialog.filter.width() < dialog.filter.sizeHint().width():
        problems.append(f'Umschalter gekürzt: {values["umschalter"]}')
    if values['quellen_hoehe'] > values['zeile'] * 1.5:
        problems.append(f'Quellenzeile umbrochen: {values["quellen_hoehe"]} px')
    return values


def _without_word(dialog, problems):
    """Auftrag 44 S, Punkt 3: ohne gewähltes Wort Reiter mit Zahl und Hinweis statt leerer Tabelle."""
    dialog.select('')
    values = dict(reiter=[dialog.filter.itemText(index) for index in range(dialog.filter.count())],
                  hinweis=dialog.no_word.isVisibleTo(dialog) and dialog.no_word.title.text(),
                  tabelle=dialog.table.isVisibleTo(dialog), zuruecksetzen=dialog.reset_word.isVisibleTo(dialog))
    if not all(text.endswith(')') for text in values['reiter'][1:]):
        problems.append(f'Reiter ohne Zahl: {values["reiter"]}')
    from .ui.terms_dialog import TermsDialogTexts

    if values['hinweis'] != TermsDialogTexts.tr('Choose a search word on the left') or values['tabelle'] or values['zuruecksetzen']:
        problems.append(f'Ohne Wort: {values}')
    return values


def _states(dialog):
    """Zustand je Begriff als Kennung (searched, reserve, excluded), nicht als Anzeigetext."""
    from .ui.terms_dialog import STATE_ID_ROLE

    table = dialog.table
    return {dialog.term_at(row)[0]: table.item(row, 2).data(STATE_ID_ROLE)
            for row in range(table.rowCount()) if dialog.term_at(row)[0]}


def _checked(dialog, term):
    from PySide6.QtCore import Qt

    row = next(row for row in range(dialog.table.rowCount()) if dialog.term_at(row)[0] == term)
    return dialog.table.item(row, 0).checkState() == Qt.CheckState.Checked


def _check_order(dialog, problems):
    kinds = [KINDS.index(group.kind) for group in dialog.groups]
    if kinds != sorted(kinds):
        problems.append(f'Gruppenfolge nicht fest: {[group.kind for group in dialog.groups]}')
    terms = [term.casefold() for group in dialog.groups for term in group.terms]
    if len(terms) != len(set(terms)):
        problems.append('Ein Begriff steht in mehr als einer Gruppe')


def _action(dialog, term, label):
    """Eintrag ``label`` im Rechtsklickmenü der Zeile von ``term`` auslösen (wie von Hand).

    ``label`` ist der englische Quelltext; verglichen wird mit dem Text in der Oberflächensprache.
    """
    from .ui.terms_dialog import TermsDialogTexts

    label = TermsDialogTexts.tr(label)
    row = next(row for row in range(dialog.table.rowCount()) if dialog.term_at(row)[0] == term)
    menu = dialog.term_actions(row)
    try:
        action = next(action for action in menu.actions() if action.text() == label)
        enabled = action.isEnabled()
        if enabled:
            action.trigger()
        return enabled
    finally:
        menu.deleteLater()


def _languages(dialog, problems, sample=50):
    """Filter „Sprache“: je Sprache die Zahl der Zeilen; die ersten ``sample`` Zeilen tragen die Sprache."""
    result = {}
    choice = dialog.language
    dialog.show_all()
    for index in range(1, choice.count()):
        code = choice.itemData(index)
        choice.setCurrentIndex(index)
        rows = dialog.model.rows
        result[code] = len(rows)
        wrong = [word for word in rows[:sample] if code not in dialog.model.word_languages(word)]
        if wrong:
            problems.append(f'{choice.itemText(index)}: Zeilen ohne diese Sprache {wrong[:5]}')
    choice.setCurrentIndex(0)
    return result


def _planner_follows(dialog, problems):
    from .search.expansion import SearchExpansionPlanner
    from .search.nas_query import NasQuery

    planned = SearchExpansionPlanner(store=dialog.store, dictionary=dialog.dictionary, management=True).plan(
        NasQuery(text=dialog.display_word(), expand=True))
    # Befund 1 (09.12.): gegen die Reihenfolge der Tabelle prüfen, nicht gegen das Modell des Fensters.
    shown = [term.casefold() for _, terms in _shown(dialog) for term in terms]
    rank = {term: index for index, term in enumerate(shown)}
    words = [variant.related_word for variant in planned[1:]]
    known = [word for word in words if word.casefold() in rank]
    if known != sorted(known, key=lambda word: rank[word.casefold()]):
        problems.append(f'Planer folgt nicht der Reihenfolge im Fenster: {words}, Fenster {shown[:12]}')
    if positions(dialog.groups) and [term for term in sorted(positions(dialog.groups), key=positions(dialog.groups).get)] != shown:
        problems.append('Fenster zeigt nicht die Gruppen aus term_groups')
    return words


def groups_step(runner):
    """``b_begriffe_gruppen``: Gruppen, Filter „Sprache“ und Rang mit dem erzeugten Wörterbuch."""
    problems = []
    dictionary = SyntheticDictionary(runner.directory / 'synthetisch-begriffe-b')
    with _window(runner, 'b-gruppen', dictionary) as (store, dialog):
        store.add('Spülmaschine', 'Abwasch')
        dialog.show_word('Spülmaschine')
        _wait(lambda: dialog.current_word.casefold() == 'spülmaschine' and dialog.groups, 5,
              'Das Fenster zeigt „Spülmaschine“ nicht.')
        values = dict(gruppen=_groups(dialog), zustand=_states(dialog), quellen=dialog.dictionary_note.text())
        expected = ['own', 'form', 'meaning:Geschirrspüler, Geschirrspülmaschine, Abwaschmaschine',
                    'meaning:Spüle, Spülbecken', 'translation:en:Haushalt', 'translation:en:']
        if [group['kennung'] for group in values['gruppen']] != expected:
            problems.append(f'Gruppen: {[group["kennung"] for group in values["gruppen"]]}')
        _check_order(dialog, problems)
        if values['zustand'].get('washer') != 'reserve' or _checked(dialog, 'washer'):
            problems.append('„washer“ (ohne Bedeutungsangabe) ist vorab angehakt oder nicht in Reserve')
        values['ohne_wort'] = _without_word(dialog, problems)
        values['sprachen'] = _languages(dialog, problems)
        if values['sprachen'] != {'de': 2, 'en': 2}:
            problems.append(f'Filter „Sprache“: {values["sprachen"]}')
        dialog.show_word('Spülmaschine')
        values['erste_nach_oben'] = _action(dialog, 'Geschirrspüler', 'Move up')
        values['verschoben'] = _action(dialog, 'Abwaschmaschine', 'Move up')
        values['nach_verschieben'] = next(terms for title, terms in _shown(dialog) if title.startswith('Geschirrspüler'))
        if values['erste_nach_oben'] or not values['verschoben'] or values['nach_verschieben'] != [
                'Geschirrspüler', 'Abwaschmaschine', 'Geschirrspülmaschine']:
            problems.append(f'Rang in der Gruppe: {values}')
        values['planer'] = _planner_follows(dialog, problems)
        values['aufbau'] = _layout(dialog, problems)
        _picture(runner, dialog, 'begriffe-gruppen-b')
    if problems:
        raise AssertionError('; '.join(problems) + f' ({values})')
    return {'begriffe_gruppen': values}


# Runde 4 (1): Grenze für Hänger im Schritt ``b_begriffe_echt`` (``haenger_hoechstens_ms``).
STALL_LIMIT_MS = 1000


class _Stalls:
    """Größter Hänger der Oberfläche (ms): längste Lücke zwischen zwei Takten eines 10-ms-Zeitgebers, solange
    der Block läuft (Fenster öffnen, Springen zu einem Wort, Verschieben); ``pause`` nimmt Testlauf-Arbeit aus."""

    def __enter__(self):
        from time import perf_counter
        from PySide6.QtCore import QTimer

        self.clock = perf_counter
        self.largest = 0.0
        self.last = perf_counter()
        self.timer = QTimer()
        self.timer.setInterval(10)
        self.timer.timeout.connect(self.beat)
        self.timer.start()
        return self

    def beat(self):
        now = self.clock()
        self.largest = max(self.largest, (now - self.last) * 1000)
        self.last = now

    @contextmanager
    def pause(self):
        self.beat()
        try:
            yield
        finally:
            self.last = self.clock()

    def __exit__(self, *_):
        self.beat()
        self.timer.stop()

    def value(self):
        return round(self.largest, 1)


def real_step(runner, step=None):
    """``b_begriffe_echt``: dieselben Prüfungen mit den Wörterbüchern des Anwenders für ``wort`` (Standard „Rechnung“).
    Runde 4 (1): ``haenger_ms`` ist der größte Hänger im Schritt, über ``haenger_hoechstens_ms`` (Standard
    1000) ein Fehler."""
    word = (step or {}).get('wort', 'Rechnung')
    limit = (step or {}).get('haenger_hoechstens_ms', STALL_LIMIT_MS)
    problems = []
    with _Stalls() as stalls, _window(runner, 'b-echt') as (store, dialog):
        _wait(lambda: dialog.model.rowCount() > 0, 60, 'Die Wortliste des Fensters lädt nicht.')
        dialog.show_word(word)
        _wait(lambda: dialog.current_word.casefold() == word.casefold()
              and any(group.kind != 'form' for group in dialog.groups), 30,
              lambda: f'Keine Bedeutungen oder Übersetzungen zu „{word}“: {_groups(dialog)}')
        values = dict(wort=word, gruppen=[dict(art=group['art'], titel=group['titel'], anzahl=len(group['begriffe']))
                                          for group in _groups(dialog)],
                      quellen=dialog.dictionary_note.text(), woerter=len(dialog.model.words))
        _check_order(dialog, problems)
        # Entscheidung 09.12.: Übersetzungen ohne Bedeutungsangabe als eigene Gruppe, nie vorab angehakt.
        values['ohne_bedeutungsangabe'] = {group.title: list(group.terms[:5]) for group in dialog.groups
                                           if group.kind == 'unverified'}
        checked = [term for group in dialog.groups if group.kind == 'unverified' for term in group.terms
                   if _checked(dialog, term)]
        if checked:
            problems.append(f'Ohne Bedeutungsangabe vorab angehakt: {checked[:5]}')
        wikdict = getattr(dialog.dictionary, 'wikdict', None)
        values['neu_einlesen_offen'] = sorted(code for code in getattr(dialog.dictionary, 'wikdict_status', {}) or {}
                                              if wikdict is not None and wikdict.needs_reimport(code))
        values['sprachen'] = _languages(dialog, problems)
        dialog.show_word(word)
        group = next((group for group in dialog.groups if len(group.terms) >= 2), None)
        if group is not None:
            before = [terms for _, terms in _shown(dialog)]
            first = group.terms[0]
            values['erste_nach_oben'] = _action(dialog, first, 'Move up')
            values['verschoben'] = _action(dialog, first, 'Move down')
            after = [terms for _, terms in _shown(dialog)]
            index = next(i for i, terms in enumerate(after) if first in terms)
            values['gruppe'] = group.title
            values['nach_verschieben'] = after[index][:3]
            if values['erste_nach_oben'] or not values['verschoben'] or after[index][1] != first:
                problems.append(f'Rang in der Gruppe „{group.title}“: vorher {before[index][:3]}, nachher {after[index][:3]}')
            if [terms for i, terms in enumerate(after) if i != index] != [terms for i, terms in enumerate(before) if i != index]:
                problems.append('Verschieben hat andere Gruppen geändert')
        values['planer'] = _planner_follows(dialog, problems)[:8]
        values['aufbau'] = _layout(dialog, problems)
        with stalls.pause():
            _picture(runner, dialog, 'begriffe-echt-b')
    values['haenger_ms'] = stalls.value()
    values['haenger_hoechstens_ms'] = limit
    if values['haenger_ms'] > limit:
        problems.append(f'Hänger {values["haenger_ms"]} ms über {limit} ms')
    if problems:
        raise AssertionError('; '.join(problems) + f' ({values})')
    return {'begriffe_echt': values}


STEPS = {
    'b_begriffe_gruppen': lambda runner, step: groups_step(runner),
    'b_begriffe_echt': real_step,
}


def run_step(runner, action, step=None):
    return STEPS[action](runner, step or {})
