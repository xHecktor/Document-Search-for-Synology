"""The "Searching for:" line with one menu per word.

One ``ChoiceLink`` per word; its menu (``search_meant.MeantWords``) has "Did you mean" (radio buttons:
up to three corrections and "as typed") and below it the similar terms of the chosen word. The word
is searched as an OR of all checked terms.

State on ``SearchBar``:
``word_terms = (text, ((word in the field, (terms …)), …))``: checked terms;
``word_info = (text, {word.casefold(): (typed, suggestions)})``: origin of corrected words, so that
their menu can go back.
"""
import re

from PySide6.QtCore import QTimer, QObject
from PySide6.QtWidgets import QWidget

from ...search.condition_text import reading_words
from ...search.interpretation import has_operators, word_operator

# Words as in kit.SearchField (quoted phrases count as one word, parentheses separate).

class SearchWordsTexts(QObject):
    pass


TOKEN = re.compile(r'"[^"]*"|[^\s()]+')
# Words of the formula come from the expression tree (``ODER(a;b)``: ``a`` and ``b``).
SPAN = re.compile(r'.+', re.DOTALL)



def _menu_labels(menu, kind):
    from PySide6.QtWidgets import QLabel, QWidgetAction
    return [action.defaultWidget().text() for action in menu.actions()
            if isinstance(action, QWidgetAction) and isinstance(action.defaultWidget(), QLabel)
            and action.defaultWidget().property('kit') == kind]


def menu_captions(menu):
    """Texts of the captions (``CheckMenu.add_caption``) in menu order."""
    return _menu_labels(menu, 'menu-caption')


def menu_sections(menu):
    """Texts of the sections (``CheckMenu.addSection``, visible heading) in menu order."""
    return _menu_labels(menu, 'menu-heading')


def menu_section_ids(menu):
    """Stable identifiers of the visible word-menu headings."""
    from PySide6.QtWidgets import QWidgetAction

    return [action.data()[0] if isinstance(action.data(), (tuple, list)) else action.data()
            for action in menu.actions() if isinstance(action, QWidgetAction)
            and action.defaultWidget() is not None
            and action.defaultWidget().property("kit") == "menu-heading"]


def word_links(bar):
    """Words of the "Searching for:" line (``kit.WordLine``), each with a menu (``ChoiceLink``)."""
    line = getattr(bar, 'word_line', None)
    return line.links() if line is not None else []


def eligible(word):
    """Words under four letters, with digits, operators or in quotation marks stay plain text."""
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
    """Mixin for ``RelatedFlow``: builds the line and applies the menus."""

    # Data --------------------------------------------------------------------
    def word_corrections(self, text):
        """Corrections per word from the cache of the word check (live, before searching)."""
        result = {}
        if hasattr(self, 'corrections_for'):
            result.update(((start, end), tuple(candidates)) for start, end, candidates in self.corrections_for(text))
        if self.spelling_result is not None and self.spelling_result[0] == text:
            result.update(((start, end), tuple(candidates)) for start, end, candidates in self.spelling_result[1])
        # Words remembered as correct (own words) are not marked.
        related = getattr(self.runtime, 'related', None)
        own = {word.casefold() for word in (related.own_words if related is not None else ())}
        return {span: values for span, values in result.items() if text[span[0]:span[1]].casefold() not in own}

    def auto_terms(self, text):
        """Replaced words also search for the typed word ("also search for …" is on) as long as nothing else
        is chosen in the menu."""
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
        """Spelling in which ``base`` was planned (that of the dictionary)."""
        _, variants = getattr(self, 'word_variants', ('', ()))
        return next((variant.source_word for variant in variants[1:]
                     if variant.source_word and variant.source_word.casefold() == base.casefold()), base)

    def related_groups(self, base):
        """Similar terms for ``base``: ``[(heading, [terms], kind)]`` or ``None`` (not planned yet).

        The groups come from ``search/term_groups.py``, as in the window and the planner, own terms first;
        translations without a meaning are not in the menu. The kind is ``synonym``, ``translation`` or
        ``''`` (own and supplied terms). Word forms are not listed under the similar terms."""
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

    # Line --------------------------------------------------------------------
    def word_state(self, text, match, corrections, terms, info, auto):
        """Presentation of a word: ``(shown, kind, extra, checked, suggestions, typed, open)``.

        The field shows what is meant (replaced words are dotted); only an unclear word for which nothing
        has been decided keeps a wavy line (``typo``)."""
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
        """Items of the "Searching for:" line (kit.WordLine) for ``text``.

        Valid expressions are shown as a formula (``search_formula``); without a tree (empty or a blocking
        error) the words are shown as typed."""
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
        """One word of the line with the key ``w:start:end`` (position in the trimmed text)."""
        key = f'w:{match.start()}:{match.end()}'
        date = dates.get((match.start(), match.end()))
        if date is not None:
            # Date: a click shows the explanation (as the link "→ date filter" did before).
            return dict(text=match[0], key=date[0], kind='plain', tooltip=SearchWordsTexts.tr("%1 → date filter: %2").replace("%2", str(date[1])).replace("%1", str(match[0])))
        if not eligible(match[0]):
            return dict(text=match[0], key=key, kind='plain', tooltip=match[0])
        shown, kind, extra, checked, _, typed, _ = self.word_state(text, match, corrections, terms, info, auto)
        tooltip = SearchWordsTexts.tr(" or ").join(checked)
        offer = self.typed_offer(typed) if kind == 'choice' and hasattr(self, 'typed_offer') else None
        if offer is not None:
            # Replaced word with a "Use as typed" offer: warning color and wavy line, the "+n" mark stays;
            # the field stays dotted (``word_state`` still returns ``choice``).
            kind, tooltip = 'typo', offer['sentence']
        return dict(text=shown, key=key, kind=kind, extra=extra, tooltip=tooltip)

    def show_spelling(self):
        bar = self.controls.search_bar
        if not hasattr(bar, 'word_line'):  # search bar without the line (for example reduced controls)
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
        """After each build of the line: a menu per word and the underlines in the field."""
        self.bind_word_menus(text)
        self.update_field_marks(text)

    def word_matches(self, text):
        from ...search.expression import parse_expression

        matches = {(match.start(), match.end()): match for match in TOKEN.finditer(text)}
        # Words in functions (``ODER(a;b)``) are in the tree, not found as ``TOKEN``.
        for node, _ in parse_expression(text, dates=True).terms():
            span = node.span.start, node.span.end
            if span not in matches:
                matches[span] = SPAN.match(text, *span)
        return matches

    def bind_word_menus(self, text):
        """Set only a name and a marker per word, no connection of its own (that caused a stall, test plan 0550).
        One connection to ``WordLine.menu_requested(key)`` builds the menu only when it opens."""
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
                # ``set_words`` reuses words; an earlier menu is no longer valid.
                if getattr(link, '_word_menu', None) is not None:
                    link._word_menu = None
                    link.setProperty('wordMenu', None)
                    self.drop_word_menu(link)
                continue
            self.attach_word_menu(link, text, match)

    def word_menu_requested(self, key):
        """A word of the line was opened: build the menu now (``ChoiceLink.menu_requested`` comes first).
        If the click rebuilds the line (the field changes focus), the clicked word that is not deleted yet
        counts, with its text from that moment."""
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
        """Menu of the word. For words of the line it is created only on opening (through
        ``word_menu_requested``, without a connection per word); in the field on a right-click. The menu
        belongs to the search bar, not to the word, because a choice under "Did you mean" rebuilds the line
        while the menu is open."""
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
        """Release the menu of a word that no longer has one (if open: after it closes)."""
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
        """Right-click in the search field (kit.SearchField.word_menu_provider): menu of the word."""
        field = self.controls.search_input
        raw = field.text()
        lead = len(raw) - len(raw.lstrip())
        text = raw.strip()
        match = self.word_matches(text).get((start - lead, end - lead))
        if match is None or not eligible(match[0]):
            return None
        return self.attach_word_menu(field, text, match, link=False)

    def update_field_marks(self, text):
        """Wavy lines for unclear words in the search field; replaced words are dotted
        (``SearchField.set_changed_marks``)."""
        field = self.controls.search_input
        if not hasattr(field, 'set_marks'):
            return
        field.word_menu_provider = self.field_word_menu
        # Syntax errors are shown as ``error`` (``SearchBar.set_syntax_errors``); the wavy line here is
        # only for typos.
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

    # Applying ----------------------------------------------------------------
    def searched_with(self, text):
        """Is a search with exactly this text running, or has one run?

        Before that, the menu and a unique correction change only line and sentence; the search starts only
        with Enter or "Search". Afterwards, closing the menu searches again.
        """
        active = getattr(self.controls.search_state, 'active', None)
        query = getattr(active, 'query', None)
        return query is not None and (query.text or '').strip() == (text or '').strip()

    def commit_words(self, text, terms, info):
        set_state(self.controls.search_bar, text, terms, info)
        self.show_spelling()
        if self.searched_with(text):
            self.spelling_search_requested.emit()
