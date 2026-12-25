"""Spelling proposals and per-word actions for a search draft or result."""


import threading
from time import perf_counter


class _CancelAll:
    def __init__(self, checks):
        self.checks = checks

    def set(self):
        for task in list(self.checks.tasks.values()):
            task.cancelled.set()

    def is_set(self):
        return bool(self.checks.tasks) and all(task.cancelled.is_set() for task in self.checks.tasks.values())


class WordChecks:
    """Running checks per word, seen from outside as one task (``finished_event``, ``cancelled``)."""

    def __init__(self):
        self.tasks = {}
        self.from_typing = set()
        self.finished_event = threading.Event()
        self.finished_event.set()
        self.cancelled = _CancelAll(self)

    def add(self, key, task):
        self.tasks[key] = task
        self.finished_event.clear()

    def done(self, key):
        self.tasks.pop(key, None)
        self.from_typing.discard(key)
        if not self.tasks:
            self.finished_event.set()


class SpellingFlow:
    def clear_spelling(self):
        """Text changed: reset the display; cancel only checks of words that are no longer in the text."""
        self.spelling_result = None
        self.cancel_stale_words()
        if hasattr(self.controls.search_bar, 'word_line'):
            self.show_spelling()
        elif hasattr(self.controls.panel, 'show_unknown_words'):
            self.controls.panel.show_unknown_words([])

    # Check of each finished word ----------------------------------------------------
    WORD_MEMORY = 256

    def word_checks(self):
        checks = self.__dict__.get('_word_checks')
        if checks is None:
            checks = self._word_checks = WordChecks()
        return checks

    def word_results(self):
        results = self.__dict__.get('_word_results')
        if results is None:
            from collections import OrderedDict
            results = self._word_results = OrderedDict()
        return results

    def word_log(self):
        """Per check: word, trigger, start, duration, result (only in memory, for the test run)."""
        return self.__dict__.setdefault('_word_log', [])

    def document_languages(self):
        from ...search.document_languages import DocumentLanguages

        return DocumentLanguages.of(getattr(self.runtime, 'dictionary', None))

    def spelling_inputs(self):
        """``(dictionary, languages of the documents, Spelling)``: state of the check for the next words."""
        from ...search.document_languages import DocumentLanguages
        from ...search.spelling_correction import Spelling, correction_dictionaries
        from ...search.wordlists import engine_for

        dictionary = self.runtime.dictionary
        languages = DocumentLanguages.of(dictionary)
        engines = getattr(dictionary, 'spelling_engines', {}) or {}
        main = languages.main
        key = (id(dictionary.spelling), languages, main, tuple(sorted(engines.items())))
        cached = self.__dict__.get('_spelling_snapshot')
        if cached is None or cached[0] != key:
            chosen = correction_dictionaries(languages.select(dictionary.spelling), region=languages.region, main=main)
            spelling = Spelling(chosen, {code: engine_for(path, code) for code, path in engines.items()},
                                main=main, region=languages.region, languages=languages)
            cached = self._spelling_snapshot = (key, spelling)
        return dictionary, languages, cached[1]

    def word_key(self, word):
        self.spelling_inputs()
        return word.casefold(), self._spelling_snapshot[0]

    def text_words(self, text):
        """Words that can be checked: from 4 letters on, not in quotation marks, not in the own words."""
        from ...search.expression import Word, parse_expression
        from ...search.spelling_correction import eligible

        own = {word.casefold() for word in (self.runtime.related.own_words if self.runtime.related is not None else ())}
        return [(node.span.start, node.span.end, node.value)
                for node, _ in parse_expression(text, dates=True).terms()
                if isinstance(node, Word) and node.raw == node.value
                and eligible(node.value) and node.value.casefold() not in own]

    def spelling_ready(self, query_text=''):
        dictionary = self.runtime.dictionary
        if dictionary is None or not self.runtime.config.spelling_enabled:
            return False
        if dictionary.background and not dictionary.sources_ready:
            from ... import diagnostics
            from ...search.nas_query import NasQuery

            pending = getattr(self, 'spelling_pending', None)
            if query_text and (pending is None or pending.text != query_text):
                diagnostics.event('spelling_deferred', reason='sources_loading')
            if query_text:
                self.spelling_pending = NasQuery(text=query_text)
            return False
        return True

    def word_finished(self, start, end, word):
        """``SearchField.word_finished``: check this word (space or separator, or a pause of 600 ms)."""
        text = self.controls.search_input.text().strip()
        if not self.spelling_ready(text):
            return
        self.check_words(text, [word], trigger='word_finished')
        self.offer_replacements()
        self.present_words(self.controls.search_input.text().strip())

    def check_words(self, text, words, *, trigger):
        from ...search.spelling_correction import word_check
        from ..deferred import lane, submit

        candidates = {segment_word.casefold() for _, _, segment_word in self.text_words(text)}
        _, _, spelling = self.spelling_inputs()
        own_words = tuple(self.runtime.related.own_words) if self.runtime.related is not None else ()
        checks = self.word_checks()
        results = self.word_results()
        for word in words:
            if word.casefold() not in candidates:
                continue
            key = self.word_key(word)
            if key in results:
                continue
            if trigger == 'word_finished':
                checks.from_typing.add(key)
            if key in checks.tasks:
                continue
            entry = dict(word=word, trigger=trigger, started=perf_counter(), duration_ms=None, reason=None,
                         suggestions=0)
            self.word_log().append(entry)

            def publish(result, key=key, entry=entry):
                checks.done(key)
                entry.update(duration_ms=result['elapsed_ms'], reason=result['reason'],
                             suggestions=len(result['candidates']), ended=perf_counter())
                if result['reason'] == 'canceled' or self.tasks.closing or self.word_key(entry['word']) != key:
                    return
                results[key] = result
                results.move_to_end(key)
                while len(results) > self.WORD_MEMORY:
                    results.popitem(last=False)
                self.offer_replacements()  # unique correction into the field
                self.present_words(self.controls.search_input.text().strip())

            def failed(_error, key=key):
                checks.done(key)

            # All words one after another in a lane of their own (one thread) instead of one pool job per
            # word; concurrent checks blocked the GUI thread through the GIL.
            def run(event, word=word, entry=entry):
                began = perf_counter()
                try:
                    return word_check(word, spelling, event, own_words=own_words)
                finally:
                    entry['run'] = (began, perf_counter())  # measured in the thread (test run: concurrency)

            task = submit(self.controls.panel, 'spelling_word', run, publish, failed,
                          pool=lane(self.controls.panel, 'spelling'))
            checks.add(key, task)
        self.spelling_task = checks

    def cancel_stale_words(self):
        checks = self.__dict__.get('_word_checks')
        if checks is None or not checks.tasks:
            return
        present = {word.casefold() for _, _, word in self.text_words(self.controls.search_input.text().strip())}
        for key, task in list(checks.tasks.items()):
            if key[0] not in present:
                task.cancelled.set()
                checks.done(key)

    def corrections_for(self, text):
        """``((start, end, suggestions), …)`` from the word cache for ``text``."""
        if getattr(self.runtime, 'dictionary', None) is None:
            return ()
        results = self.word_results()
        corrections = []
        for start, end, word in self.text_words(text):
            result = results.get(self.word_key(word))
            if result and result['candidates']:
                candidates = tuple(value for value in result['candidates'] if value.casefold() != word.casefold())
                if candidates:
                    corrections.append((start, end, candidates))
        return tuple(corrections)

    def word_result(self, word):
        return self.word_results().get(self.word_key(word)) if getattr(self.runtime, 'dictionary', None) is not None else None

    def present_words(self, text):
        from ...search.nas_query import NasQuery

        if not text or self.controls.search_input.text().strip() != text:
            return
        self.present_spelling(NasQuery(text=text), self.corrections_for(text), self.search_progress.query_generation)

    def start_spelling(self, query, *, check=True):
        """Search start (or preview): words already checked come from the cache; only words not yet checked
        are checked now and appear if the search is still the same."""
        self.spelling_result = None
        if sum(char.isalpha() for char in query.text) < 4 or not self.spelling_ready(query.text):
            return
        self.spelling_pending = None
        generation = self.search_progress.query_generation
        if getattr(self, 'spelling_ignored_generation', None) != generation:
            self.spelling_ignored_generation = generation
            self.spelling_ignored = set()
        if check:
            self.check_words(query.text, [word for _, _, word in self.text_words(query.text)], trigger='search_start')
        self.spelling_task = self.word_checks()
        self.present_spelling(query, self.corrections_for(query.text), generation)

    def spelling_results(self):
        """Cache of the checks (per word)."""
        return self.word_results()

    def present_spelling(self, query, result, generation):
        """Result into the "Searching for:" line (current search with this text) or into the suggestion list."""
        from time import perf_counter
        from ... import diagnostics

        if self.tasks.closing or self.controls.search_input.text().strip() != query.text:
            return
        started = perf_counter()
        active = self.controls.search_state.active
        if active is not None and active.query.text == query.text:
            if getattr(self, 'spelling_dismissed_generation', None) == generation:
                return
            result = tuple(item for item in result if item[0] not in self.spelling_ignored)
            self.spelling_result = (query.text, result) if result else None
            self.show_spelling()
            if result and self.controls.search_bar.expand_check.isChecked():
                # Load the similar terms for the best suggestion.
                self.preview_words = None
                self.preview_related()
        else:
            # The "Searching for:" line shows corrections even before searching.
            self.spelling_suggestions_ready.emit(query.text, result)
            self.show_spelling()
        diagnostics.event('spelling_foreground', elapsed_ms=round((perf_counter() - started) * 1000, 2))

    def resume_spelling(self):
        """Runs a check that was postponed while the dictionaries were loading."""
        pending = getattr(self, 'spelling_pending', None)
        self.spelling_pending = None
        running = self.spelling_task is not None and not self.spelling_task.finished_event.is_set()
        if pending is None or self.tasks.closing or running:
            return
        if self.controls.search_input.text().strip() != pending.text:
            return
        self.start_spelling(pending)

    def ignore_spelling(self, start, *, word=None):
        if self.spelling_result is None:
            return
        if word is not None:
            self.runtime.related.add_word(word)
        query, corrections = self.spelling_result
        ignored = {left for left, right, _ in corrections
                   if left == start or (word is not None and query[left:right].casefold() == word.casefold())}
        self.spelling_ignored.update(ignored)
        remaining = tuple(correction for correction in corrections if correction[0] not in ignored)
        self.spelling_result = (query, remaining) if remaining else None
        self.show_spelling()

    def dismiss_spelling(self):
        self.spelling_dismissed_generation = self.search_progress.query_generation
        self.spelling_result = None
        self.show_spelling()
