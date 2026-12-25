"""Replacing words in the field, the "Did you mean" choices of the word menu, the Enter rule, the empty-area notice.

A finished word is replaced as soon as its meaning is settled: automatically for a unique correction
(rule in ``search/spelling_correction.py``) or by a choice under "Did you mean" in the word menu. Never the
word at the cursor; the last word is replaced when searching or when the field loses focus. Replacing goes
through ``SearchField.replace_word`` (Ctrl+Z, or Backspace directly afterwards, restores the typed word) and is
marked with dots through ``set_changed_marks``. Never replaced: own words, words from the related-terms store,
words remembered "as typed" earlier and words set to "as typed" in this search. Check results arrive through
``submit`` in the GUI thread.

Submitting the field waits up to ``ENTER_WAIT_MS`` for spelling. After that, the search uses
the current text and any later correction is offered in the word menu.
"""
from time import perf_counter

from PySide6.QtCore import QTimer, QObject

from .search_typed import finds, finds_nothing, offer_action


class SearchMeantTexts(QObject):
    pass


ENTER_WAIT_MS = 400
MEANT = 'meant'
def typed_note():
    return SearchMeantTexts.tr("as typed")

def auto_note():
    return SearchMeantTexts.tr("chosen automatically")

def meant_footer():
    return SearchMeantTexts.tr("Arrows: choose meaning · Space: toggle · Enter: apply and close")

def footer():
    return SearchMeantTexts.tr("Space: toggle selection · Enter: apply and close")

SYNONYM_LIMIT = 4
TRANSLATION_LIMIT = 2
def more_text():
    return SearchMeantTexts.tr("More terms and meanings …")



def store_word_choices(related, context, state):
    """Own word and "Remember selection" from the menu of a word."""
    typed, word = context['typed'], context['word']
    own_key = 'own:' + typed
    if own_key in state:
        own = {value.casefold() for value in related.own_words}
        if state[own_key] and typed.casefold() not in own:
            related.add_word(typed)
        elif not state[own_key] and typed.casefold() in own:
            related.remove_word(typed)
    if not state.get('remember:' + typed):
        return
    for key, value in state.items():
        if key.startswith('term:') and key[5:].casefold() != typed.casefold():
            related.choose(typed, key[5:], value, notify=False)
    if context['candidates']:
        for value in (*context['candidates'], typed):
            related.choose(typed, value, value.casefold() == word.casefold(), notify=False)


class MeantWords:
    """Mixin for ``RelatedFlow`` (state per search field, not saved)."""

    # State -------------------------------------------------------------------
    def meant_state(self):
        state = self.__dict__.get('_meant_state')
        if state is None:
            # ``auto``: replaced automatically in this search; only these get the "Use as typed" probes.
            state = self._meant_state = dict(as_typed=set(), replaced=set(), reverted=set(), auto=set(),
                                             replacing=False, log=[], enter=None, candidates={})
        return state

    def setup_meant(self):
        field = self.controls.search_input
        if not hasattr(field, 'replace_word'):
            return
        self._offer_timer = QTimer(self)
        self._offer_timer.setSingleShot(True)
        self._offer_timer.setInterval(0)
        self._offer_timer.timeout.connect(lambda: self.offer_replacements())
        field.cursorPositionChanged.connect(lambda *_: self._offer_timer.start())
        # Focus lost (not when a menu opens: Qt does not emit editingFinished then).
        field.editingFinished.connect(lambda: self.offer_replacements(final=True))
        field.replacement_reverted.connect(self.replacement_reverted)
        field.textChanged.connect(self.prune_meant)

    def field_lead(self):
        raw = self.controls.search_input.text()
        return len(raw) - len(raw.lstrip())

    def replaced_map(self):
        """Replaced words in the field: ``{(start, end) in the trimmed text: typed}``."""
        field = self.controls.search_input
        if not hasattr(field, 'changed_marks'):
            return {}
        lead = self.field_lead()
        return {(start - lead, end - lead): typed for start, end, typed in field.changed_marks()}

    def decided_as_typed(self, word):
        """"As typed" was chosen in the menu during this search.

        A word restored with Backspace or Ctrl+Z is not decided: it keeps its wavy line and its menu
        ("as typed" preselected) and is only not replaced automatically again
        (``reverted_words``, ``protected``)."""
        return word.casefold() in self.meant_state()['as_typed']

    def remembered_as_typed(self, word):
        """Remembered "as typed" earlier ("Remember selection for …"): decided for good, never replaced and
        without a wavy line."""
        related = getattr(self.runtime, 'related', None)
        try:
            return related is not None and related.choice(word, word) is True
        except Exception:
            return False

    def reverted_words(self):
        """Replaced in this search and restored again (Backspace, Ctrl+Z)."""
        state = self.meant_state()
        present = {typed.casefold() for typed in self.replaced_map().values()}
        return state['reverted'] | {key for key in state['replaced'] if key not in present}

    def protected(self, word):
        """Never replaced automatically: own words, the related-terms store, remembered "as typed" earlier,
        "as typed" in this search, or already replaced once."""
        key = word.casefold()
        state = self.meant_state()
        if key in state['as_typed'] or key in state['replaced'] or key in state['reverted']:
            return True
        return self.lastingly_protected(word)

    def lastingly_protected(self, word):
        """Protected for good: own words, entries of the related-terms store, remembered "as typed" earlier
        (without the decisions of this search)."""
        related = getattr(self.runtime, 'related', None)
        if related is None:
            return False
        key = word.casefold()
        if key in {value.casefold() for value in related.own_words} or key in related.entries:
            return True
        return self.remembered_as_typed(word)

    def prune_meant(self, raw):
        state = self.meant_state()
        if state['replacing']:
            return
        timer = self.__dict__.get('_search_wait_timer')
        if timer is not None:
            timer.setProperty('searchEdited', True)
        if not raw.strip():
            state['as_typed'].clear()
            state['replaced'].clear()
            state['reverted'].clear()
            state['auto'].clear()
            field = self.controls.search_input
            if hasattr(field, 'set_changed_marks'):
                # New input: do not revive old replacements when the same word is typed again.
                field.set_changed_marks([])
            bar = self.controls.search_bar
            if hasattr(bar, 'auto_rejected'):
                bar.auto_rejected.clear()
            return
        from .search_words import TOKEN
        present = {match[0].casefold() for match in TOKEN.finditer(raw)}
        present |= {typed.casefold() for typed in self.replaced_map().values()}
        state['as_typed'] &= present
        state['replaced'] &= present
        state['reverted'] &= present
        state['auto'] &= present

    # Replacing ---------------------------------------------------------------
    def replace_in_field(self, start, end, text, typed):
        """Replace the word at ``start:end`` (raw text of the field) with ``text`` and move the markings along."""
        field = self.controls.search_input
        state = self.meant_state()
        marks = field.changed_marks()
        state['replacing'] = True
        try:
            new_start, new_end = field.replace_word(start, end, text, typed=typed)
        finally:
            state['replacing'] = False
        delta = (new_end - new_start) - (end - start)
        moved = [(a + delta, b + delta, t) if a >= end else (a, b, t) for a, b, t in marks if (a, b) != (start, end)]
        if text != typed:
            moved.append((new_start, new_end, typed))
            state['replaced'].add(typed.casefold())
        field.set_changed_marks(moved)
        state['log'].append(dict(typed=typed, replacement=text, at=perf_counter()))
        self.prune_meant(field.text())
        self.show_spelling()
        return new_start, new_end

    def offer_replacements(self, *, final=False):
        """Apply unique corrections of finished words to the field. ``final``: when searching or when the
        field loses focus, the word at the cursor too."""
        from .search_words import eligible

        field = self.controls.search_input
        state = self.meant_state()
        if (state['replacing'] or getattr(self.tasks, 'closing', False) or not hasattr(field, 'replace_word')
                or getattr(self.runtime, 'dictionary', None) is None or not self.runtime.config.spelling_enabled):
            return 0
        raw = field.text()
        text = raw.strip()
        # After a search has started with this text, only offer; the field changes again only after new input.
        if not text or self.searched_with(text):
            return 0
        cursor = field.cursorPosition()
        marked = {(start, end) for start, end, _ in field.changed_marks()}
        todo = []
        for start, end in field.words():
            word = raw[start:end]
            if (start, end) in marked or not eligible(word) or self.protected(word):
                continue
            result = self.word_result(word)
            if not result or not result.get('unique') or not result.get('candidates'):
                continue
            if not final and start <= cursor <= end:
                continue  # never the word at the cursor
            todo.append((start, end, word, result['candidates'][0]))
            state['candidates'][word.casefold()] = tuple(result['candidates'])[:3]
        for start, end, word, fix in reversed(todo):
            self.replace_in_field(start, end, fix, word)
            state['auto'].add(word.casefold())
        return len(todo)

    def replacement_reverted(self, start, end, typed):
        """Backspace directly after replacing: the typed word keeps its wavy line and is not replaced again."""
        self.meant_state()['reverted'].add(typed.casefold())
        self.show_spelling()

    def enter_waiting_for(self, *, include_unchecked=True):
        """Words of the field whose check is still running or has not started yet (empty: done)."""
        checks = self.word_checks()
        waiting = [key[0] for key in checks.tasks if include_unchecked or key in checks.from_typing]
        if not include_unchecked or not self.spelling_ready():
            return waiting
        text = self.controls.search_input.text().strip()
        known = {key[0] for key in checks.tasks}
        for _, _, word in self.text_words(text):
            if self.word_result(word) is None and word.casefold() not in known:
                waiting.append(word.casefold())
        return waiting

    def cancel_pending_search(self):
        timer = self.__dict__.pop('_search_wait_timer', None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()

    def enter_search(self, start, *, finish_words=True):
        """Wait up to ``ENTER_WAIT_MS`` for spelling before dispatching a field search.

        Enter finishes the draft. The search button waits for checks started by typing.

        ``meant_state()['enter']``: ``waited_ms`` (time waited), ``done`` (all words checked) and
        ``started`` (``perf_counter`` at the real start of the search; reference time for the test run)."""
        field = self.controls.search_input
        self.cancel_pending_search()
        if finish_words and hasattr(field, 'finish_all'):
            field.finish_all()
        state = self.meant_state()
        state['enter'] = None
        began = perf_counter()

        def waiting():
            return self.enter_waiting_for(include_unchecked=finish_words)

        def go(waited, done):
            if self.tasks.closing:
                return
            state['enter'] = dict(waited_ms=round(waited, 1), done=done, started=perf_counter(),
                                  open=waiting() if not done else [])
            start()

        if not self.runtime.config.spelling_enabled or not waiting():
            go(0.0, True)
            return
        timer = self._search_wait_timer = QTimer(self)
        timer.setInterval(10)

        def poll():
            waited = (perf_counter() - began) * 1000
            done = not waiting()
            # Typing keeps the submission and uses the current text at its deadline.
            if waited < ENTER_WAIT_MS and (not done or timer.property('searchEdited')):
                return
            self.cancel_pending_search()
            go(waited, done)

        timer.timeout.connect(poll)
        timer.start()

    # Menu --------------------------------------------------------------------
    def typed_result(self, typed):
        return self.word_result(typed) if hasattr(self, 'word_result') else None

    def meant_context(self, text, match):
        """Context of a word for the menu: typed, meant (word in the field), suggestions, state."""
        from .search_words import state_for

        word = match[0]
        typed = self.replaced_map().get((match.start(), match.end()), word)
        result = self.typed_result(typed) or {}
        candidates = tuple(value for value in (result.get('candidates') or ()) if value.casefold() != typed.casefold())
        offer = self.typed_offer(typed) if typed != word and hasattr(self, 'typed_offer') else None
        if offer is not None and offer['fix'].casefold() not in {value.casefold() for value in candidates}:
            candidates = (offer['fix'], *candidates)
        if not candidates:
            candidates = tuple(self.word_corrections(text).get((match.start(), match.end()), ()))
        if not candidates:
            candidates = self.meant_state()['candidates'].get(typed.casefold(), ())
        if candidates:
            self.meant_state()['candidates'][typed.casefold()] = candidates
        terms, _ = state_for(self.controls.search_bar, text)
        return dict(text=text, start=match.start(), end=match.end(), word=word, typed=typed,
                    candidates=candidates[:3], replaced=typed != word, way=result.get('way', ''),
                    auto=bool(result.get('unique')) and typed != word and word.casefold() == (candidates[:1] or ('',))[0].casefold(),
                    decided=typed != word or self.decided_as_typed(typed) or not candidates,
                    searched=self.searched_with(text), checked=terms.get(word.casefold()), offer=offer)

    def build_meant_menu(self, parent, text, match):
        from ..kit import CheckMenu

        menu = CheckMenu(parent)
        context = self.meant_context(text, match)
        menu.setProperty('meantContext', True)
        menu._meant = context
        self.fill_meant_menu(menu, context)
        menu.choice_changed.connect(lambda group, key, m=menu: self.meant_chosen(m, group, key))
        menu.choice_confirmed.connect(lambda group, key, m=menu: self.meant_confirmed(m, group, key))
        menu.committed.connect(lambda state, m=menu: self.apply_meant_menu(m, state))
        self._open_meant_menu = menu
        menu.aboutToHide.connect(lambda m=menu: self.meant_menu_closed(m))
        return menu

    def meant_menu_closed(self, menu):
        if getattr(self, '_open_meant_menu', None) is menu:
            self._open_meant_menu = None

    def provisional_hint(self):
        dictionary = getattr(self.runtime, 'dictionary', None)
        states = getattr(dictionary, 'wordlist_states', {}) or {}
        counted = [state for state in states.values() if state.get('state') != 'no_list']
        done = sum(state.get('state') == 'ready' for state in counted)
        progress = (SearchMeantTexts.tr(" (%1 of %n language(s))", "", len(counted)).replace("%1", str(done)) if counted else "")
        return (SearchMeantTexts.tr("Preliminary suggestions: spelling is being set up%1. Until then, nothing is replaced automatically.").replace("%1", str(progress)))

    def fill_meant_menu(self, menu, context):
        menu.clear()
        menu._checks.clear()
        typed, word, candidates = context['typed'], context['word'], context['candidates']
        if context['way'] == 'preliminary':
            menu.add_caption(self.provisional_hint()).setData("spelling_setup")
        anchor = menu.addSection(SearchMeantTexts.tr("Search for “%1”").replace("%1", typed))
        anchor.setData("word_search")
        offer = context.get('offer')
        if offer is not None:
            menu.add_caption(offer['sentence'])  # the reason comes first
        if candidates:
            menu.add_caption(SearchMeantTexts.tr("Did you mean")).setData("did_you_mean")
            meant = word if context['replaced'] else typed
            for value in candidates:
                note = auto_note() if context['auto'] and value.casefold() == word.casefold() else ''
                if offer is not None and value.casefold() == offer['fix'].casefold():
                    note = finds_nothing()
                menu.add_choice(value, 'meant:' + value, MEANT, checked=value.casefold() == meant.casefold(), note=note)
            anchor = menu.add_choice(typed, 'meant:' + typed, MEANT, checked=meant.casefold() == typed.casefold(),
                                     note=finds() if offer is not None else typed_note())
            if offer is not None:
                # Directly below "Did you mean": remembers the typed word as correct and searches again.
                anchor = menu.addAction(offer_action(), lambda typed=typed: self.take_as_typed(typed))
                anchor.setData("use_as_typed")
        menu._meant_anchor = anchor
        self.fill_meant_tail(menu, context)

    def meant_base(self, context):
        """Word that the similar terms refer to (the chosen one), or ``None`` (still unclear)."""
        if context['candidates'] and not context['decided'] and context['word'] == context['typed']:
            return None
        return context['word']

    def fill_meant_tail(self, menu, context):
        """Part below "Did you mean"; rebuilt through ``set_tail`` when the choice changes."""
        typed, word = context['typed'], context['word']
        checked = {value.casefold() for value in (context.get('checked') or ())}
        replaced = word.casefold() != typed.casefold()
        if context['candidates'] and replaced:
            # "also search for …" is on until it is unchecked.
            rejected = word.casefold() in getattr(self.controls.search_bar, 'auto_rejected', set())
            on = typed.casefold() in checked if context.get('checked') else not rejected
            menu.add_check(SearchMeantTexts.tr("also search for “%1”").replace("%1", typed), 'term:' + typed, checked=on)
        expand = self.controls.search_bar.expand_check.isChecked()
        base = self.meant_base(context)
        if expand:
            if base is None:
                menu.addSection(SearchMeantTexts.tr("Related terms")).setData("word_related")
                menu.add_caption(SearchMeantTexts.tr("First select the intended meaning above.")).setData("choose_meaning")
            else:
                self.fill_related_part(menu, context, base, checked)
        menu.addSeparator()
        own = {value.casefold() for value in (self.runtime.related.own_words if self.runtime.related is not None else ())}
        if context['candidates'] and not replaced or typed.casefold() in own:
            menu.add_check(SearchMeantTexts.tr("Stop marking “%1” as an error").replace("%1", str(typed)), 'own:' + typed,
                           checked=typed.casefold() in own)
        if expand and base is not None:
            menu.add_check(SearchMeantTexts.tr("Remember selection for “%1”").replace("%1", str(typed)), 'remember:' + typed)
        footer_action = menu.addAction(meant_footer() if context["candidates"] else footer())
        footer_action.setEnabled(False)

    def first_meaning(self, base):
        """Only the first meaning: at most four dictionary terms of the first group and two translations of the
        first meaning, plus own terms. ``None`` until it is planned."""
        groups = self.related_groups(base)
        if groups is None:
            return None
        synonyms = [(title, terms) for title, terms, category in groups if category == 'synonym']
        translations = [(title, terms) for title, terms, category in groups if category == 'translation']
        own = [(title, terms) for title, terms, category in groups if category not in ('synonym', 'translation')]
        shown = [(title, terms, "own") for title, terms in own]  # own terms first
        if synonyms:
            title, terms = synonyms[0]
            terms = terms[:SYNONYM_LIMIT]
            shown.append((', '.join(terms[:3]), terms, 'synonym'))
        if translations:
            shown.append((SearchMeantTexts.tr("Translation"), translations[0][1][:TRANSLATION_LIMIT], "translation"))
        hidden = sum(len(terms) for _, terms in synonyms) + sum(len(terms) for _, terms in translations) - sum(
            len(terms) for _, terms, kind in shown if kind != "own")
        return shown, hidden

    def fill_related_part(self, menu, context, base, checked):
        spelled = self.planned_spelling(base)
        menu.addSection(SearchMeantTexts.tr("Related terms for “%1”").replace("%1", spelled)).setData(("word_related", spelled))
        planned = self.first_meaning(base)
        if planned is None:
            menu.add_caption(SearchMeantTexts.tr("Loading related terms …"))
            self.preview_words = None
            self.preview_related()
            return
        shown, _hidden = planned
        if not any(terms for _, terms, _ in shown):
            menu.add_caption(SearchMeantTexts.tr("No related terms."))
        for title, terms, kind in shown:
            if not terms:
                continue
            menu.add_caption(title).setData(kind)
            for term in terms:
                menu.add_check(term, 'term:' + term, checked=term.casefold() in checked)
        menu.addAction(more_text(), lambda base=spelled: self.open_terms_window(base)).setData("more_terms")
        menu.addAction(SearchMeantTexts.tr("+ custom term …"), lambda: self.add_meant_term(menu, base)).setData("custom_term")

    def open_terms_window(self, base):
        """"More terms and meanings …" opens the existing window (no submenu)."""
        window = self.controls.panel.window()
        opener = getattr(window, 'manage_related_terms', None)
        if opener is None:
            return None
        dialog = opener()
        if dialog is not None and hasattr(dialog, 'show_word'):
            dialog.show_word(base)  # select on the left, set the filter to "All" if needed; refreshing keeps it
        elif dialog is not None and hasattr(dialog, 'select'):
            dialog.select(base)
        return dialog

    def add_meant_term(self, menu, base):
        context = menu._meant
        match = self.context_match(context)
        if match is not None:
            self.add_word_term(context['text'], match.start(), match.end(), match[0], base)

    def context_match(self, context):
        text = self.controls.search_input.text().strip()
        return self.word_matches(text).get((context['start'], context['end']))

    def refresh_open_menu(self):
        """After new planning: add similar terms to the open menu (``set_tail``)."""
        from shiboken6 import isValid

        menu = getattr(self, '_open_meant_menu', None)
        if menu is None or not isValid(menu) or not menu.isVisible():
            return
        context = menu._meant
        if self.meant_base(context) is None:
            return
        menu.set_tail(menu._meant_anchor, lambda target: self.fill_meant_tail(target, context))

    def meant_chosen(self, menu, group, key):
        """Choice under "Did you mean": updates field, line and list at once."""
        if group != MEANT or not str(key).startswith('meant:'):
            return
        context = menu._meant
        value = key[len('meant:'):]
        self.choose_meant(context, value)
        menu.set_tail(menu._meant_anchor, lambda target: self.fill_meant_tail(target, context))

    def meant_confirmed(self, menu, group, key):
        """Click, Space or Enter on the choice under "Did you mean" that is already selected
        (``CheckMenu.choice_confirmed``). For the preselected "as typed" of an unclear word this is the
        decision (``decided_as_typed``, wavy line removed), just like a choice; a correction that is already
        selected stays as it is."""
        if group != MEANT or not str(key).startswith('meant:'):
            return
        context = menu._meant
        value = key[len('meant:'):]
        if value.casefold() != context['typed'].casefold() and value == context['word']:
            return
        self.meant_chosen(menu, group, key)

    def choose_meant(self, context, value):
        """Set the word in the field to ``value`` (correction or "as typed") and update the context."""
        field = self.controls.search_input
        lead = self.field_lead()
        typed = context['typed']
        span = field.locate(context['start'] + lead, context['word'])
        if span is None:
            return False
        state = self.meant_state()
        if value.casefold() == typed.casefold():
            state['as_typed'].add(typed.casefold())
            new = self.replace_in_field(*span, typed, typed) if context['word'] != typed else span
        else:
            state['as_typed'].discard(typed.casefold())
            new = self.replace_in_field(*span, value, typed)
        state['auto'].discard(typed.casefold())  # chosen by the user: no probes
        lead = self.field_lead()
        context.update(word=field.text()[new[0]:new[1]], start=new[0] - lead, end=new[1] - lead,
                       text=field.text().strip(), replaced=value.casefold() != typed.casefold(), decided=True,
                       auto=False, checked=None)
        self.show_spelling()
        if self.meant_base(context) is not None and self.related_groups(context['word']) is None:
            self.preview_words = None
            self.preview_related()
        return True

    def apply_meant_menu(self, menu, state):
        """On closing: checkmarks (similar terms, "also search for"), own words, "Remember selection"."""
        from .search_words import set_state, state_for

        context = menu._meant
        text = self.controls.search_input.text().strip()
        if text != context['text']:
            return
        typed, word = context['typed'], context['word']
        if self.runtime.related is not None:
            store_word_choices(self.runtime.related, context, state)
        chosen = [key[5:] for key, value in state.items() if value and key.startswith('term:')]
        terms, info = state_for(self.controls.search_bar, text)
        bar = self.controls.search_bar
        if context['replaced'] and ('term:' + typed) in state:
            # "also search for …" unchecked: applies to this word until it is checked again.
            rejected = set(getattr(bar, 'auto_rejected', set()))
            (rejected.discard if state['term:' + typed] else rejected.add)(word.casefold())
            bar.auto_rejected = rejected
        # Order: meant, the typed word (also searched), then similar terms.
        chosen.sort(key=lambda value: value.casefold() != typed.casefold())
        terms[word.casefold()] = tuple(dict.fromkeys([word, *chosen]))
        set_state(self.controls.search_bar, text, terms, info)
        self.show_spelling()
        if context['searched'] or self.searched_with(text):
            self.spelling_search_requested.emit()

    # "Did you mean" in the empty area ---------------------------------------
    def unclear_words(self, text, *, notice=False):
        """Words with suggestions that are not decided yet (wavy line): ``[(word, suggestions)]``.

        For the empty area (``notice``) also a word set to "as typed" in the word menu during this search
        (``decided_as_typed``), unless it is protected for good (``lastingly_protected``). The line still
        shows it without a wavy line."""
        from .search_words import TOKEN, eligible, state_for

        bar = self.controls.search_bar
        corrections = self.word_corrections(text)
        terms, info = state_for(bar, text)
        auto = self.auto_terms(text)
        result = []
        for match in TOKEN.finditer(text):
            if eligible(match[0]):
                state = self.word_state(text, match, corrections, terms, info, auto)
                # A word with a "Use as typed" offer is not unclear; otherwise "Did you mean" would offer
                # the correction that finds nothing.
                if state[1] == 'typo' and not (hasattr(self, 'typed_offer') and self.typed_offer(state[5])):
                    result.append((match[0], tuple(state[4][:3])))
                elif (notice and state[4] and state[5] == match[0] and self.decided_as_typed(match[0])
                      and not self.lastingly_protected(match[0])):
                    result.append((match[0], tuple(state[4][:3])))
        return result

    def meant_notice_state(self):
        """What the empty area offers: ``('', [])``, ``('meant', words)`` ("Did you mean") or
        ``('typed', [(typed, sentence)])`` ("Use as typed").

        With results there is no notice (the word already has a wavy line); with result filters or an
        interrupted connection only their message applies (never both). If both "Did you mean" and
        "Use as typed" are due, only "Did you mean" is shown; the other follows after that search if it
        still applies."""
        active = getattr(self.controls.search_state, 'active', None)
        text = self.controls.search_input.text().strip()
        if active is None or (active.query.text or '').strip() != text:
            return '', []
        if getattr(self.controls.model, 'rows', ()):
            return '', []
        if self.spellings_pending():  # the search for spellings in filenames or content is still running
            return '', []
        notice = getattr(self.controls.panel.window(), 'connection_notice', None)
        if notice is not None and getattr(notice, 'blocked', False):
            return '', []
        words = self.unclear_words(text, notice=True)
        if words:
            return 'meant', words
        offers = self.typed_offers() if hasattr(self, 'typed_offers') else []
        return ('typed', offers[:1]) if offers else ('', [])

    def choose_from_notice(self, word, value):
        """Click in "Did you mean" of the empty area: chooses like the word menu and searches again."""
        from .search_words import TOKEN

        text = self.controls.search_input.text().strip()
        for match in TOKEN.finditer(text):
            if match[0] == word:
                context = self.meant_context(text, match)
                if self.choose_meant(context, value):
                    self.spelling_search_requested.emit()
                return True
        return False

    def choose_all_from_notice(self, words):
        changed = False
        for word, candidates in reversed(words):
            if candidates:
                changed = self.choose_from_notice_quiet(word, candidates[0]) or changed
        if changed:
            self.spelling_search_requested.emit()

    def choose_from_notice_quiet(self, word, value):
        from .search_words import TOKEN

        text = self.controls.search_input.text().strip()
        for match in TOKEN.finditer(text):
            if match[0] == word:
                return self.choose_meant(self.meant_context(text, match), value)
        return False

    def update_meant_notice(self):
        window = self.controls.panel.window()
        notice = getattr(window, 'meant_notice', None)
        if notice is None:
            return
        kind, words = self.meant_notice_state()
        notice.present(kind, words, self)
