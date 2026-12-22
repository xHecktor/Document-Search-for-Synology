"""Zeile „Gesucht wird:“ mit einem Menü je Wort (Teil M2, R7; seit S-b Entwurf suchwoerter-0452e).

Je Wort ein ``ChoiceLink``; das Menü (``search_meant.MeantWords``) hat „Gemeint“ (runde Knöpfe:
bis zu drei Korrekturen und „wie getippt“) und darunter die ähnlichen Begriffe des gewählten
Wortes. Gesucht wird das Wort als ODER aller Haken.

Zustand am ``SearchBar``:
``word_terms = (Text, ((Wort im Feld, (Begriffe …)), …))`` – angehakte Begriffe;
``word_info = (Text, {wort.casefold(): (getippt, Vorschläge)})`` – Herkunft
korrigierter Wörter, damit ihr Menü zurückdrehen kann.
"""
import re

from PySide6.QtCore import QTimer, QObject
from PySide6.QtWidgets import QWidget

from ...search.condition_text import reading_words
from ...search.interpretation import has_operators, word_operator

# Teil R7: Wörter wie kit.SearchField (Phrasen in Anführungszeichen als ein Wort, Klammern trennen).

class SearchWordsTexts(QObject):
    pass


TOKEN = re.compile(r'"[^"]*"|[^\s()]+')
# Auftrag 44 O2: Wörter der Formel kommen aus dem Ausdrucksbaum (``ODER(a;b)``: ``a`` und ``b``).
SPAN = re.compile(r'.+', re.DOTALL)



def _menu_labels(menu, kind):
    from PySide6.QtWidgets import QLabel, QWidgetAction
    return [action.defaultWidget().text() for action in menu.actions()
            if isinstance(action, QWidgetAction) and isinstance(action.defaultWidget(), QLabel)
            and action.defaultWidget().property('kit') == kind]


def menu_captions(menu):
    """Texte der Unterüberschriften (``CheckMenu.add_caption``) in Menüreihenfolge."""
    return _menu_labels(menu, 'menu-caption')


def menu_sections(menu):
    """Texte der Abschnitte (``CheckMenu.addSection``, sichtbare Überschrift) in Menüreihenfolge."""
    return _menu_labels(menu, 'menu-heading')


def menu_section_ids(menu):
    """Stable identifiers of the visible word-menu headings."""
    from PySide6.QtWidgets import QWidgetAction

    return [action.data()[0] if isinstance(action.data(), (tuple, list)) else action.data()
            for action in menu.actions() if isinstance(action, QWidgetAction)
            and action.defaultWidget() is not None
            and action.defaultWidget().property("kit") == "menu-heading"]


def word_links(bar):
    """Teil R7: Wörter der Zeile „Gesucht wird:“ (``kit.WordLine``), je mit Menü (``ChoiceLink``)."""
    line = getattr(bar, 'word_line', None)
    return line.links() if line is not None else []


def eligible(word):
    """Wörter unter vier Buchstaben, mit Ziffern, Operatoren oder in Anführungszeichen bleiben Text."""
    return (not word.startswith('"') and not has_operators(word)
            and not any(char.isdigit() for char in word)
            and not re.search(r'[:<>=\\-]', word)
            and sum(char.isalpha() for char in word) >= 4)


def state_for(bar, text):
    terms_text, terms = getattr(bar, 'word_terms', ('', ()))
    info_text, info = getattr(bar, 'word_info', ('', {}))
    return (dict((word.casefold(), tuple(values)) for word, values in terms) if terms_text == text else {},
            dict(info) if info_text == text else {})


def set_state(bar, text, terms, info):
    bar.word_terms = (text, tuple((word, tuple(values)) for word, values in terms.items()
                                  if values and not (len(values) == 1 and values[0].casefold() == word)))
    bar.word_info = (text, dict(info))


class SearchWords:
    """Mixin für ``RelatedFlow``: baut die Zeile und wendet die Menüs an."""

    # Daten -------------------------------------------------------------------
    def word_corrections(self, text):
        """Korrekturen je Wort aus dem Zwischenspeicher der Wortprüfung (Teil R7: live, vor dem Suchen)."""
        result = {}
        if hasattr(self, 'corrections_for'):
            result.update(((start, end), tuple(candidates)) for start, end, candidates in self.corrections_for(text))
        if self.spelling_result is not None and self.spelling_result[0] == text:
            result.update(((start, end), tuple(candidates)) for start, end, candidates in self.spelling_result[1])
        # Teil R7: als richtig gemerkte Wörter (eigene Wörter) werden nicht markiert.
        related = getattr(self.runtime, 'related', None)
        own = {word.casefold() for word in (related.own_words if related is not None else ())}
        return {span: values for span, values in result.items() if text[span[0]:span[1]].casefold() not in own}

    def auto_terms(self, text):
        """Teil S-b (0452e A): ersetzte Wörter suchen das Getippte mit („auch ‚…‘ mitsuchen“, an),
        solange im Menü nichts anderes gewählt ist."""
        if not hasattr(self, 'replaced_map'):
            return {}
        terms, _ = state_for(self.controls.search_bar, text)
        rejected = getattr(self.controls.search_bar, 'auto_rejected', set())
        result = {}
        for (start, end), typed in self.replaced_map().items():
            word = text[start:end]
            key = word.casefold()
            if word and key not in terms and key not in rejected and typed.casefold() != key:
                result[key] = (word, typed)
        return result

    def planned_spelling(self, base):
        """Schreibweise, in der ``base`` geplant wurde (Handprüfung e8358ec, Punkt 2: Wörterbuch)."""
        _, variants = getattr(self, 'word_variants', ('', ()))
        return next((variant.source_word for variant in variants[1:]
                     if variant.source_word and variant.source_word.casefold() == base.casefold()), base)

    def related_groups(self, base):
        """Ähnliche Begriffe zu ``base``: ``[(Überschrift, [Begriffe], Art)]`` oder ``None`` (noch nicht geplant).

        Auftrag 44 B/O3 (4): Gruppen aus ``search/term_groups.py`` wie Fenster und Planer, eigene Begriffe
        zuerst; Übersetzungen ohne Bedeutungsangabe stehen nicht im Menü. Art ist ``synonym``,
        ``translation`` oder ``''`` (eigene und mitgelieferte Begriffe). Wortformen stehen weiter nicht
        unter „Ähnliche Begriffe“ (Handprüfung e8358ec, 4)."""
        from ...search.term_groups import MENU_KINDS, term_groups

        text, variants = getattr(self, 'word_variants', ('', ()))
        if not variants:
            return None
        spelled = self.planned_spelling(base)
        groups = term_groups(spelled, getattr(self.runtime, 'dictionary', None), getattr(self.runtime, 'related', None))
        result = []
        for group in groups:
            if group.kind not in MENU_KINDS or group.kind == 'form':
                continue
            category = {'own': '', 'translation': 'translation'}.get(group.kind, 'synonym' if group.number else '')
            result.append((group.title, list(group.terms), category))
        return result

    # Zeile -------------------------------------------------------------------
    def word_state(self, text, match, corrections, terms, info, auto):
        """Darstellung eines Wortes (Entwurf 0452e): ``(gezeigt, Art, Zusatz, angehakt, Vorschläge, getippt, offen)``.

        Das Feld zeigt, was gemeint ist (ersetzte Wörter gepunktet); wellig (``typo``) bleibt nur ein
        unklares Wort, für das noch nichts entschieden ist (Legende 2)."""
        word = match[0]
        key = word.casefold()
        replaced = self.replaced_map().get((match.start(), match.end())) if hasattr(self, 'replaced_map') else None
        checked = tuple(terms.get(key) or auto.get(key) or (word,))
        extra = len(checked) - 1
        if replaced is not None:
            result = self.word_result(replaced) if hasattr(self, 'word_result') else None
            candidates = tuple((result or {}).get('candidates') or ())
            return word, 'choice', f'+{extra}' if extra else '', checked, candidates, replaced, False
        typed, earlier = info.get(key, (word, ()))
        candidates = tuple(corrections.get((match.start(), match.end())) or earlier or ())
        decided = hasattr(self, 'decided_as_typed') and (self.decided_as_typed(word) or self.remembered_as_typed(word))
        if candidates and checked == (word,) and typed == word and not decided:
            return word, 'typo', '', checked, candidates, typed, True
        return word, 'choice' if extra else 'plain', f'+{extra}' if extra else '', checked, candidates, typed, False

    def line_items(self, text):
        """Einträge der Zeile „Gesucht wird:“ (kit.WordLine) für ``text``.

        Auftrag 44 O2: gültige Ausdrücke als Formel (``search_formula``); ohne Baum (leer oder
        blockierender Fehler) die Wörter wie getippt."""
        from ...search.expression import parse_expression
        from ..search_formula import formula_items, side_by_side, typed_words

        bar = self.controls.search_bar
        context = (self.word_corrections(text), *state_for(bar, text), self.auto_terms(text),
                   getattr(bar, 'date_spans', {}))
        expression = parse_expression(text, dates=True)
        if expression.root is not None or expression.dates:
            items, formula = formula_items(
                expression, lambda node: self.word_item(text, SPAN.match(text, node.span.start, node.span.end),
                                                        *context))
            bar.word_formula = formula
            return items
        bar.word_formula = None
        items = []
        words = reading_words()
        for match in typed_words(TOKEN.finditer(text)):
            operator = word_operator(match[0])
            if operator:
                items.append(dict(text=words[operator.lower()], key=f'op:w:{match.start()}:{match.end()}',
                                  kind='plain', tooltip=match[0]))
                continue
            items.append(self.word_item(text, match, *context))
        return side_by_side(items)

    def word_item(self, text, match, corrections, terms, info, auto, dates):
        """Ein Wort der Zeile mit Schlüssel ``w:Anfang:Ende`` (Stelle im getrimmten Text)."""
        key = f'w:{match.start()}:{match.end()}'
        date = dates.get((match.start(), match.end()))
        if date is not None:
            # Datum: Klick zeigt die Erklärung (wie früher der Verweis „→ Datumsfilter“).
            return dict(text=match[0], key=date[0], kind='plain', tooltip=SearchWordsTexts.tr("%1 → date filter: %2").replace("%2", str(date[1])).replace("%1", str(match[0])))
        if not eligible(match[0]):
            return dict(text=match[0], key=key, kind='plain', tooltip=match[0])
        shown, kind, extra, checked, _, typed, _ = self.word_state(text, match, corrections, terms, info, auto)
        tooltip = SearchWordsTexts.tr(" or ").join(checked)
        offer = self.typed_offer(typed) if kind == 'choice' and hasattr(self, 'typed_offer') else None
        if offer is not None:
            # Teil S-c (4): ersetztes Wort mit Angebot „Wie getippt nehmen“ in Warnfarbe, Wellenlinie,
            # Marke „+n“ bleibt; das Feld bleibt gepunktet (``word_state`` unverändert ``choice``).
            kind, tooltip = 'typo', offer['sentence']
        return dict(text=shown, key=key, kind=kind, extra=extra, tooltip=tooltip)

    def show_spelling(self):
        bar = self.controls.search_bar
        if not hasattr(bar, 'word_line'):  # Suchleiste ohne Zeile (z. B. reduzierte Steuerung)
            return
        bar.words_provider = self.line_items
        bar.words_rendered = self.words_rendered
        bar.auto_terms = self.auto_terms
        text = self.controls.search_input.text().strip()
        bar.word_text = text
        bar.render_words()
        bar.spelling_notice.setVisible(not bar.few_notice.isHidden())
        few_text = getattr(bar, 'few_text', None)
        if few_text is not None:
            few_text.setVisible(not bar.few_notice.isHidden())
        if hasattr(self.controls.panel, 'show_unknown_words'):
            self.controls.panel.show_unknown_words([])
        if hasattr(self, 'update_meant_notice'):
            self.update_meant_notice()

    def words_rendered(self, text):
        """Nach jedem Aufbau der Zeile: Menüs je Wort und Unterstreichung im Feld (Teil R7)."""
        self.bind_word_menus(text)
        self.update_field_marks(text)

    def word_matches(self, text):
        from ...search.expression import parse_expression

        matches = {(match.start(), match.end()): match for match in TOKEN.finditer(text)}
        # Auftrag 44 O2: Wörter in Funktionen (``ODER(a;b)``) stehen im Baum, nicht als ``TOKEN``.
        for node, _ in parse_expression(text, dates=True).terms():
            span = node.span.start, node.span.end
            if span not in matches:
                matches[span] = SPAN.match(text, *span)
        return matches

    def bind_word_menus(self, text):
        """N Punkt 6 (Hänger S-b, Testlauf 0550): je Wort nur Name und Kennzeichen, keine eigene Verbindung.
        Eine Verbindung an ``WordLine.menu_requested(key)`` baut das Menü erst beim Öffnen."""
        bar = self.controls.search_bar
        line = bar.word_line
        if getattr(self, '_word_menu_line', None) is not line:
            line.menu_requested.connect(self.word_menu_requested)
            self._word_menu_line = line
        matches = self.word_matches(text)
        for link in line.links():
            match = None
            if str(link.key).startswith('w:'):
                _, start, end = link.key.split(':')[:3]
                match = matches.get((int(start), int(end)))
            if match is None or not eligible(match[0]):
                # Runde A (7b): ``set_words`` verwendet Wörter wieder; ein früheres Menü gilt nicht mehr.
                if getattr(link, '_word_menu', None) is not None:
                    link._word_menu = None
                    link.setProperty('wordMenu', None)
                    self.drop_word_menu(link)
                continue
            self.attach_word_menu(link, text, match)

    def word_menu_requested(self, key):
        """Wort der Zeile geöffnet: Menü jetzt bauen (vorher kommt ``ChoiceLink.menu_requested``).
        Baut die Zeile beim Klick neu auf (Fokuswechsel des Felds), gilt das angeklickte, noch nicht
        gelöschte Wort mit seinem Text von damals."""
        line = self.controls.search_bar.word_line
        link = line.link(key)
        if getattr(link, '_word_menu', None) is None:
            older = [item for item in line.findChildren(QWidget)
                     if getattr(item, 'key', None) == key and getattr(item, '_word_menu', None) is not None]
            link = older[-1] if older else None
        if link is None:
            return
        text, match = link._word_menu
        self.open_word_menu(link, text, match)

    def attach_word_menu(self, owner, text, match, *, link=True):
        """Menü des Wortes. Für Wörter der Zeile entsteht es erst beim Öffnen (0460e, Punkt 5; N Punkt 6:
        über ``word_menu_requested``, ohne Verbindung je Wort); im Feld beim Rechtsklick. Teil S-b: das
        Menü hängt an der Suchleiste, nicht am Wort, weil eine Wahl unter „Gemeint“ die Zeile bei offenem
        Menü neu aufbaut."""
        if link:
            extra = getattr(owner, '_extra', '')
            owner.setAccessibleName(SearchWordsTexts.tr("%1%2: search term menu").replace("%2", str(" " + extra if extra else "")).replace("%1", str(owner.text_value())))
            owner.setProperty('wordMenu', True)
            owner._word_menu = text, match
            return None
        menu = self.build_meant_menu(owner, text, match)
        menu.aboutToHide.connect(lambda: QTimer.singleShot(0, menu.deleteLater))
        return menu

    @staticmethod
    def drop_word_menu(link):
        """Menü eines Worts ohne Menü mehr freigeben (offen: nach dem Schließen)."""
        from shiboken6 import isValid

        menu, link.menu = link.menu, None
        if menu is None or not isValid(menu):
            return
        if menu.isVisible():
            menu.aboutToHide.connect(lambda: QTimer.singleShot(0, menu.deleteLater))
        else:
            menu.deleteLater()

    def open_word_menu(self, owner, text, match):
        from shiboken6 import isValid

        previous = owner.menu
        if previous is not None and isValid(previous):
            if previous.isVisible():
                return
            previous.deleteLater()
        owner.set_menu(self.build_meant_menu(self.controls.search_bar, text, match))

    def field_word_menu(self, start, end):
        """Rechtsklick im Suchfeld (kit.SearchField.word_menu_provider): Menü des Wortes."""
        field = self.controls.search_input
        raw = field.text()
        lead = len(raw) - len(raw.lstrip())
        text = raw.strip()
        match = self.word_matches(text).get((start - lead, end - lead))
        if match is None or not eligible(match[0]):
            return None
        return self.attach_word_menu(field, text, match, link=False)

    def update_field_marks(self, text):
        """Im Suchfeld wellig unklare Wörter; ersetzte Wörter sind gepunktet
        (``SearchField.set_changed_marks``, Teil S-b)."""
        field = self.controls.search_input
        if not hasattr(field, 'set_marks'):
            return
        field.word_menu_provider = self.field_word_menu
        # Auftrag 44 O2 (3): Syntaxfehler stehen als ``error`` (``SearchBar.set_syntax_errors``); die
        # Wellenlinie hier gilt nur Tippfehlern.
        raw = field.text()
        lead = len(raw) - len(raw.lstrip())
        terms, info = state_for(self.controls.search_bar, text)
        corrections, auto = self.word_corrections(text), self.auto_terms(text)
        marks = []
        for match in self.word_matches(text).values():
            if eligible(match[0]) and self.word_state(text, match, corrections, terms, info, auto)[1] == 'typo':
                marks.append((match.start() + lead, match.end() + lead))
        field.set_marks(marks)

    def add_word_term(self, text, start, end, word, base):
        from ..field_dialog import FieldDialog
        from ..kit import TextField
        from PySide6.QtWidgets import QDialog

        dialog = FieldDialog(self.controls.panel.window(), SearchWordsTexts.tr("Custom term"), SearchWordsTexts.tr("Term for “%1”").replace("%1", str(base)), TextField())
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.value().strip():
            return
        value = dialog.value().strip()
        if self.runtime.related is not None:
            try:
                self.runtime.related.add(base, value)
            except Exception:
                pass
        terms, info = state_for(self.controls.search_bar, text)
        current = terms.get(word.casefold(), (word,))
        terms[word.casefold()] = (*current, value)
        self.commit_words(text, terms, info)

    # Anwenden ----------------------------------------------------------------
    def searched_with(self, text):
        """Runde nach 0460g (3): Läuft oder lief eine Suche mit genau diesem Text?

        Vorher ändern Menü und eindeutige Korrektur nur Zeile und Satz; gesucht wird erst mit Enter
        oder „Suchen“. Danach gilt weiter „beim Schließen neu suchen“.
        """
        active = getattr(self.controls.search_state, 'active', None)
        query = getattr(active, 'query', None)
        return query is not None and (query.text or '').strip() == (text or '').strip()

    def commit_words(self, text, terms, info):
        set_state(self.controls.search_bar, text, terms, info)
        self.show_spelling()
        if self.searched_with(text):
            self.spelling_search_requested.emit()
